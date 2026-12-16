"""Live MVP orchestration: wire frozen components into one controlled flow.

The orchestrator performs a single API-Tennis fixture fetch, persists the
canonical slate, runs the frozen full-slate runner + Manager, and — only when at
least one Manager consensus match exists — performs exactly one pinnapi board
fetch followed by raw-first ingestion, consensus-only reconciliation, canonical
orientation, and SHARP/PINNACLE normalization.

Every external effect is injectable so the control flow can be tested with
deterministic mocks without live network access.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg

from sports_edge_tennis.agents.agent1_surface_elo import DEFAULT_CONFIG as A1_CONFIG
from sports_edge_tennis.agents.agent2_hierarchical_markov import (
    DEFAULT_CONFIG as A2_CONFIG,
)
from sports_edge_tennis.agents.agent3_intransitivity import DEFAULT_CONFIG as A3_CONFIG
from sports_edge_tennis.data.sources.api_tennis_live import (
    ApiTennisIngestOutcome,
    ingest_api_tennis_source_a_fixtures,
)
from sports_edge_tennis.live.summary import (
    build_live_summary,
    write_summary,
)
from sports_edge_tennis.live.transport import (
    PINNAPI_FAILURE_CATEGORIES,
    TransportError,
    fetch_api_tennis_fixtures,
    fetch_pinnapi_board,
)
from sports_edge_tennis.manager.persistence import select_manager_policy_version
from sports_edge_tennis.odds.contracts import ProviderObservation
from sports_edge_tennis.odds.persistence import select_bookmaker_mapping
from sports_edge_tennis.odds.providers.pinnapi import (
    PINNAPI_ADAPTER_VERSION,
    PINNAPI_BOOKMAKER_KEY,
    PINNAPI_PROVIDER_CODE,
    PinnapiBoardEvent,
    PinnapiBoardParseResult,
    build_pinnapi_market,
    new_pinnapi_board_observation_id,
    parse_pinnapi_board,
    pinnapi_event_observation_key,
    to_pinnapi_event_evidence,
    to_pinnapi_raw_observation,
)
from sports_edge_tennis.odds.reconciliation import (
    reconcile_pinnapi_event,
)
from sports_edge_tennis.odds.service import ingest_provider_observation
from sports_edge_tennis.runner.contracts import (
    AGENT_1,
    AGENT_2,
    AGENT_3,
    AgentConfigRefV1,
    FullSlateRunOutcomeV1,
    FullSlateRunRequestV1,
    RunnerRequestError,
)
from sports_edge_tennis.runner.full_slate import run_full_slate
from sports_edge_tennis.validation.fixture_lifecycle import select_prematch_targets


class LiveMvpError(RuntimeError):
    result_code = "IMPLEMENTATION_FAILED"


class BlockedNoLiveMvpDatabase(LiveMvpError):
    result_code = "BLOCKED_NO_LIVE_MVP_DATABASE"


class BlockedMissingPinnapiKey(LiveMvpError):
    result_code = "BLOCKED_MISSING_PINNAPI_KEY"


class BlockedPinnapiBookmakerMapping(LiveMvpError):
    result_code = "BLOCKED_PINNAPI_BOOKMAKER_MAPPING"


class LivePilotApiTennisFailed(LiveMvpError):
    result_code = "LIVE_PILOT_API_TENNIS_FAILED"

    def __init__(self, message: str, *, failure_kind: str | None = None):
        super().__init__(message)
        self.failure_kind = failure_kind


class LivePilotSportradarFailed(LiveMvpError):
    result_code = "LIVE_PILOT_SPORTRADAR_FAILED"

    def __init__(self, message: str, *, failure_kind: str | None = None):
        super().__init__(message)
        self.failure_kind = failure_kind


class LivePilotPinnapiFailed(LiveMvpError):
    result_code = "LIVE_PILOT_PINNAPI_FAILED"


class LivePilotPredictionRunFailed(LiveMvpError):
    """The full-slate runner returned a failed/unfinished run, not a publishable slate."""

    result_code = "LIVE_PILOT_PREDICTION_RUN_FAILED"


# Injectable step signatures.
FetchFixtures = Callable[[str, date], tuple[datetime, list[dict[str, Any]]]]
FetchBoard = Callable[[str], tuple[datetime, dict[str, Any]]]
IngestFixtures = Callable[[psycopg.Connection, list[dict[str, Any]], datetime], ApiTennisIngestOutcome]
RunSlate = Callable[[psycopg.Connection, tuple[int, ...], datetime], FullSlateRunOutcomeV1]
LoadConsensus = Callable[[psycopg.Connection, int], list[int]]
ParseBoard = Callable[[dict[str, Any], datetime, str], PinnapiBoardParseResult]
ProcessEvent = Callable[
    [psycopg.Connection, PinnapiBoardEvent, str, datetime, tuple[int, ...], datetime], dict[str, Any]
]

_REQUIRED_TABLES = (
    "matches",
    "players",
    "match_versions",
    "predictions",
    "manager_consensus_results",
    "raw_odds_observations",
    "odds_snapshots",
    "provider_bookmaker_mappings",
)


@dataclass(frozen=True)
class LiveMvpResult:
    status: str
    run_id: str
    slate_date: str
    prediction_as_of: datetime | None
    prediction_run_id: int | None
    fixture_count: int
    fixture_rows_seen: int
    fixture_rows_ingested: int
    fixture_rows_rejected: int
    fixture_rejection_reasons: tuple[tuple[str, int], ...]
    target_count: int
    manager_consensus_count: int
    pinnapi_requests: int
    matches: tuple[dict[str, Any], ...]
    summary_path: str | None
    notes: tuple[str, ...] = ()
    fixture_unsupported_statuses: tuple[tuple[str, int], ...] = ()
    fixture_identity_holds: tuple[dict[str, Any], ...] = ()


def _utc_now() -> datetime:
    return datetime.now(UTC)


def ensure_agent_config_versions_v1(conn: psycopg.Connection) -> None:
    configs = {
        AGENT_1: A1_CONFIG,
        AGENT_2: A2_CONFIG,
        AGENT_3: A3_CONFIG,
    }
    for agent_code, cfg in configs.items():
        conn.execute(
            """
            INSERT INTO agent_config_versions (
                agent_code, config_version, model_version, feature_version,
                calibration_version, parameter_schema_version, config_payload
            )
            VALUES (%s, %s, %s, %s, NULL, %s, %s::jsonb)
            ON CONFLICT (agent_code, config_version) DO NOTHING
            """,
            (
                agent_code,
                cfg.config_version,
                cfg.model_version,
                cfg.feature_version,
                cfg.parameter_schema_version,
                json.dumps(cfg.to_payload(), sort_keys=True),
            ),
        )


def _preflight_database(conn: psycopg.Connection) -> None:
    for table in _REQUIRED_TABLES:
        present = conn.execute(
            "SELECT to_regclass(%s)", (f"public.{table}",)
        ).fetchone()[0]
        if present is None:
            raise BlockedNoLiveMvpDatabase(f"missing table public.{table}")
    match_count = conn.execute("SELECT count(*) FROM matches").fetchone()[0]
    result_count = conn.execute("SELECT count(*) FROM match_result_observations").fetchone()[0]
    stat_count = conn.execute("SELECT count(*) FROM match_stat_observations").fetchone()[0]
    if match_count == 0 or result_count == 0 or stat_count == 0:
        raise BlockedNoLiveMvpDatabase(
            "existing Tennis database lacks historical feature corpus "
            "(matches/match_result_observations/match_stat_observations)"
        )


def _ingest_fixtures(
    conn: psycopg.Connection,
    fixtures: list[dict[str, Any]],
    received_at: datetime,
) -> ApiTennisIngestOutcome:
    return ingest_api_tennis_source_a_fixtures(conn, fixtures, received_at=received_at)


def _existing_prematch_targets(
    conn: psycopg.Connection,
    *,
    as_of: datetime,
    horizon: timedelta = timedelta(days=2),
) -> list[SimpleNamespace]:
    """Load already-persisted in-scope fixtures for degraded continuity.

    Used only when a fresh ingest fails or yields no usable fixture. It reads the
    latest point-in-time version that was visible at ``as_of`` for scheduled
    ATP/Challenger fixtures, so a stale acquisition cannot invent a new fixture,
    revive a started/terminal one, or widen the eligible scope.
    """
    if conn is None:  # unit harnesses inject collaborators without a database
        return []
    rows = conn.execute(
        """
        WITH latest AS (
            SELECT DISTINCT ON (mv.match_id)
                   mv.match_id, mv.match_status::text AS match_status,
                   mv.match_start_at, mv.tour_scope
            FROM match_versions mv
            WHERE mv.as_of <= %s AND mv.source_observed_at <= %s
            ORDER BY mv.match_id, mv.as_of DESC, mv.source_observed_at DESC,
                     mv.match_version_id DESC
        )
        SELECT latest.match_id, latest.match_status, latest.match_start_at
        FROM latest
        WHERE latest.match_status = 'SCHEDULED'
          AND latest.match_start_at >= %s
          AND latest.match_start_at < %s
          AND latest.tour_scope IN ('ATP_MAIN', 'CHALLENGER')
          AND EXISTS (
              SELECT 1 FROM match_source_ids msi
              WHERE msi.match_id = latest.match_id
                AND msi.source_system = 'API_TENNIS'
          )
        ORDER BY latest.match_id
        """,
        (as_of, as_of, as_of, as_of + horizon),
    ).fetchall()
    return [
        SimpleNamespace(
            match_id=int(row[0]),
            match_status=row[1],
            match_start_at=row[2],
        )
        for row in rows
    ]


def fixture_reconciliation_summary(outcome: ApiTennisIngestOutcome) -> dict[str, Any]:
    """Summarize Source A fixture reconciliation without raw provider payloads."""
    if outcome.rows_seen != outcome.rows_ingested + outcome.rows_rejected:
        raise LiveMvpError(
            "fixture ingest reconciliation invariant failed: "
            "rows_seen must equal rows_ingested + rows_rejected"
        )

    reason_counts: dict[str, int] = {}
    for row in outcome.rejected_rows:
        reason = row.get("reason")
        key = str(reason) if reason is not None else "UNKNOWN"
        reason_counts[key] = reason_counts.get(key, 0) + 1

    return {
        "fixture_rows_seen": outcome.rows_seen,
        "fixture_rows_ingested": outcome.rows_ingested,
        "fixture_rows_rejected": outcome.rows_rejected,
        "fixture_rejection_reasons": dict(sorted(reason_counts.items())),
    }


def _unique_forecast_versions(matches):
    """Collapse exact accepted aliases. Quarantine competing canonical versions."""
    unique = {}
    conflicts = set()
    for match in matches:
        prior = unique.get(match.match_id)
        if prior is None:
            unique[match.match_id] = match
        elif getattr(match, "match_version_id", None) is None or getattr(prior, "match_version_id", None) != match.match_version_id:
            conflicts.add(match.match_id)
    return [m for m in unique.values() if m.match_id not in conflicts], sorted(conflicts)


def unsupported_event_status_counts(
    outcome: ApiTennisIngestOutcome | None,
) -> tuple[tuple[str, int], ...]:
    """Count the raw provider tokens behind ``unsupported_event_status`` rejections."""
    if outcome is None:
        return ()
    counts: dict[str, int] = {}
    for row in outcome.rejected_rows:
        if row.get("reason") != "unsupported_event_status":
            continue
        raw = row.get("raw_event_status")
        key = str(raw) if raw is not None else "UNKNOWN"
        counts[key] = counts.get(key, 0) + 1
    return tuple(sorted(counts.items()))


def _parse_board(
    payload: dict[str, Any],
    received_at: datetime,
    board_observation_id: str,
) -> PinnapiBoardParseResult:
    return parse_pinnapi_board(
        payload,
        received_at=received_at,
        board_observation_id=board_observation_id,
    )


def _reference_activation(conn: psycopg.Connection) -> tuple[str, str | None, str | None]:
    """Resolve the opt-in reference-generation and evidence-retention controls.

    The production default remains the existing content guard with no recovery
    epoch, so a deployment that has not applied ``0027``-``0029`` is unchanged.
    Activation is explicit and fail-closed:

    * ``TENNIS_REFERENCE_GUARD=revision`` requires a non-empty
      ``TENNIS_REFERENCE_RECOVERY_EPOCH`` and migration ``0029``;
    * ``TENNIS_AGENT2_EVIDENCE_CAPTURE=1`` requires the same epoch, a full
      40-character ``TENNIS_AGENT2_EVIDENCE_REVISION`` and migration ``0027``;
    * a partial configuration is rejected rather than silently downgraded.
    """
    guard = (os.environ.get("TENNIS_REFERENCE_GUARD") or "content").strip().lower()
    if guard not in ("content", "revision"):
        raise RunnerRequestError("TENNIS_REFERENCE_GUARD must be 'content' or 'revision'")
    epoch = (os.environ.get("TENNIS_REFERENCE_RECOVERY_EPOCH") or "").strip() or None
    capture = (os.environ.get("TENNIS_AGENT2_EVIDENCE_CAPTURE") or "0").strip() == "1"
    revision = (os.environ.get("TENNIS_AGENT2_EVIDENCE_REVISION") or "").strip() or None

    if guard == "revision" and epoch is None:
        raise RunnerRequestError(
            "TENNIS_REFERENCE_GUARD=revision requires TENNIS_REFERENCE_RECOVERY_EPOCH"
        )
    if guard == "revision":
        if conn.execute("SELECT to_regclass('public.input_generation_revisions')").fetchone()[0] is None:
            raise RunnerRequestError(
                "TENNIS_REFERENCE_GUARD=revision requires migration 0029"
            )
    if capture:
        if epoch is None:
            raise RunnerRequestError(
                "TENNIS_AGENT2_EVIDENCE_CAPTURE=1 requires TENNIS_REFERENCE_RECOVERY_EPOCH"
            )
        if revision is None or re.fullmatch(r"[0-9a-f]{40}", revision) is None:
            raise RunnerRequestError(
                "TENNIS_AGENT2_EVIDENCE_CAPTURE=1 requires a full 40-character "
                "TENNIS_AGENT2_EVIDENCE_REVISION"
            )
        if conn.execute(
            "SELECT to_regclass('public.private_agent2_input_evidence')"
        ).fetchone()[0] is None:
            raise RunnerRequestError(
                "TENNIS_AGENT2_EVIDENCE_CAPTURE=1 requires migration 0027"
            )
    elif revision is not None:
        raise RunnerRequestError(
            "TENNIS_AGENT2_EVIDENCE_REVISION is set but "
            "TENNIS_AGENT2_EVIDENCE_CAPTURE is not 1"
        )
    return guard, epoch, revision if capture else None


def _run_slate(
    conn: psycopg.Connection,
    match_ids: tuple[int, ...],
    as_of: datetime,
) -> FullSlateRunOutcomeV1:
    ensure_agent_config_versions_v1(conn)
    policy = select_manager_policy_version(
        conn,
        policy_version=os.environ.get("TENNIS_MANAGER_POLICY_VERSION", "v1"),
    )
    request = FullSlateRunRequestV1(
        match_ids=tuple(match_ids),
        as_of=as_of,
        agent_config_refs=(
            AgentConfigRefV1(AGENT_1, A1_CONFIG.config_version),
            AgentConfigRefV1(AGENT_2, A2_CONFIG.config_version),
            AgentConfigRefV1(AGENT_3, A3_CONFIG.config_version),
        ),
        manager_policy_version_id=policy.manager_policy_version_id,
    )
    guard, epoch, evidence_revision = _reference_activation(conn)
    return run_full_slate(
        conn,
        request,
        reference_recovery_epoch=epoch,
        agent2_evidence_revision=evidence_revision,
        reference_guard=guard,
    )


def _load_consensus(conn: psycopg.Connection, prediction_run_id: int) -> list[int]:
    rows = conn.execute(
        """
        SELECT match_id
        FROM manager_consensus_results
        WHERE prediction_run_id = %s AND manager_status = 'CONSENSUS'
        ORDER BY match_id
        """,
        (prediction_run_id,),
    ).fetchall()
    return [row[0] for row in rows]


def _normalize_observation(
    event: PinnapiBoardEvent,
    market,
    board_identity: str,
    received_at: datetime,
) -> ProviderObservation:
    return ProviderObservation(
        provider_code=PINNAPI_PROVIDER_CODE,
        provider_event_id=event.provider_event_id,
        provider_observation_key=pinnapi_event_observation_key(
            board_identity=board_identity,
            provider_event_id=event.provider_event_id,
        ),
        received_at=received_at,
        payload=event.raw_payload,
        adapter_version=PINNAPI_ADAPTER_VERSION,
        markets=(market,),
        provider_observed_at=None,
        provider_response_id=board_identity,
    )


def _process_event(
    conn: psycopg.Connection,
    event: PinnapiBoardEvent,
    board_identity: str,
    received_at: datetime,
    consensus_match_ids: tuple[int, ...],
    as_of: datetime,
) -> dict[str, Any]:
    """Raw-first ingest, consensus-only reconciliation, canonical normalization."""
    # 1. raw evidence first.
    raw_obs = to_pinnapi_raw_observation(event, board_identity=board_identity, received_at=received_at)
    ingest_provider_observation(conn, raw_obs)

    # 2. reconcile only against consensus candidates.
    evidence = to_pinnapi_event_evidence(event)
    result = reconcile_pinnapi_event(
        conn,
        evidence=evidence,
        candidate_match_ids=list(consensus_match_ids),
        as_of=as_of,
    )

    if result.status != "RESOLVED" or result.match is None:
        return {
            "event_id": event.provider_event_id,
            "reconciliation_status": result.status,
            "reconciliation_reason": result.reason,
            "candidate_match_ids": result.candidate_match_ids,
            "match_id": None,
            "normalized": False,
        }

    orientation = result.match

    # 3. normalize via post-reconciliation canonical market.
    market = build_pinnapi_market(event, orientation)
    normalize_obs = _normalize_observation(event, market, board_identity, received_at)
    ingest_provider_observation(conn, normalize_obs)

    return {
        "event_id": event.provider_event_id,
        "reconciliation_status": "RESOLVED",
        "reconciliation_reason": result.reason,
        "candidate_match_ids": result.candidate_match_ids,
        "match_id": orientation.match_id,
        "normalized": True,
    }


def _ensure_bookmaker_mapping(conn: psycopg.Connection, observation_time: datetime) -> None:
    mapping = select_bookmaker_mapping(
        conn,
        provider_code=PINNAPI_PROVIDER_CODE,
        provider_bookmaker_key=PINNAPI_BOOKMAKER_KEY,
        observation_time=observation_time,
    )
    if mapping is None:
        raise BlockedPinnapiBookmakerMapping(
            "missing provider_bookmaker_mappings row for PINNAPI/pinnacle"
        )
    if mapping.normalization_class != "SHARP" or mapping.bookmaker_code != "PINNACLE":
        raise BlockedPinnapiBookmakerMapping(
            "PINNAPI/pinnacle mapping must normalize to SHARP/PINNACLE"
        )


def _final_status(
    target_match_ids: tuple[int, ...],
    consensus_match_ids: tuple[int, ...],
) -> str:
    if not target_match_ids:
        return "LIVE_MVP_SUCCESS_EMPTY_SLATE"
    if consensus_match_ids:
        return "LIVE_MVP_SUCCESS"
    return "LIVE_MVP_SUCCESS_NO_CONSENSUS"


def run_live_mvp(
    conn: psycopg.Connection,
    *,
    slate_date: date,
    api_tennis_key: str,
    pinnapi_key: str | None = None,
    preflight: Callable[[psycopg.Connection], None] = _preflight_database,
    fetch_fixtures: FetchFixtures = fetch_api_tennis_fixtures,
    fetch_board: FetchBoard = fetch_pinnapi_board,
    ingest_fixtures: IngestFixtures = _ingest_fixtures,
    run_slate: RunSlate = _run_slate,
    load_consensus: LoadConsensus = _load_consensus,
    parse_board: ParseBoard = _parse_board,
    process_event: ProcessEvent = _process_event,
    ensure_bookmaker_mapping: Callable[[psycopg.Connection, datetime], None] = _ensure_bookmaker_mapping,
    build_match_entries: Callable | None = None,
    write_summary: Callable = write_summary,
    board_observation_id_factory: Callable[[], str] = new_pinnapi_board_observation_id,
    clock: Callable[[], datetime] = _utc_now,
    artifacts_dir: Path = Path("artifacts/live_mvp"),
    fixture_provider_code: str = "API_TENNIS",
    provider_lineage: str | None = None,
    preissue_collect: Callable[[psycopg.Connection, tuple[int, ...], datetime], None] | None = None,
) -> LiveMvpResult:
    preflight(conn)

    run_id = f"{slate_date.isoformat()}-{uuid.uuid4().hex[:12]}"

    # 1. fetch + persist the canonical fixture slate.
    try:
        fixtures_received_at, fixtures = fetch_fixtures(api_tennis_key, slate_date)
    except TransportError as exc:
        if fixture_provider_code == "SPORTRADAR_V3":
            raise LivePilotSportradarFailed(
                exc.message, failure_kind=exc.kind
            ) from exc
        raise LivePilotApiTennisFailed(
            exc.message, failure_kind=exc.kind
        ) from exc

    degraded_ingest = False
    ingest_failure: str | None = None
    try:
        ingest_outcome = ingest_fixtures(conn, fixtures, fixtures_received_at)
        fixture_reconciliation = fixture_reconciliation_summary(ingest_outcome)
        forecast_matches, conflicting_version_ids = _unique_forecast_versions(
            ingest_outcome.matches
        )
    except Exception as exc:  # noqa: BLE001 - a provider/batch failure must not abort the cycle
        # Isolate one failed acquisition batch from the rest of the cycle. The
        # fallback below can only use fixtures already visible before this cycle;
        # it never invents or revives a fixture, and publication still fails
        # closed on stale or absent price evidence.
        ingest_outcome = None
        ingest_failure = type(exc).__name__
        fixture_reconciliation = {
            "fixture_rows_seen": 0,
            "fixture_rows_ingested": 0,
            "fixture_rows_rejected": 0,
            "fixture_rejection_reasons": {},
        }
        forecast_matches, conflicting_version_ids = (), ()
        print(f"LIVE_INGEST_FAILED_ISOLATED kind={ingest_failure}", flush=True)

    # Durable source identity conflicts do not become canonical fixture revisions.
    # Retain exact exclusion evidence while keeping source/forecast truth unchanged.
    from sports_edge_tennis.data.fixture_identity_hold import (
        load_fixture_identity_holds, log_fixture_identity_holds,
    )
    identity_hold_evidence = {}
    def unheld_ids(ids, cutoff, boundary):
        # Existing collaborator-only unit harnesses pass conn=None.
        holds = (load_fixture_identity_holds(conn, match_ids=ids, as_of=cutoff)
                 if conn is not None else ())
        log_fixture_identity_holds(holds, boundary=boundary)
        for row in holds:
            identity_hold_evidence[(row["match_id"], row["ingest_run_id"],
                                    row["source_match_id"], row["reason"])] = row
        blocked = {row["match_id"] for row in holds}
        return tuple(match_id for match_id in ids if match_id not in blocked)

    # Explicit opt-in boundary, not an activation flag. The caller must bind
    # an authorized, bounded collector under the existing production lock.
    # The collector is independent of model output and Manager consensus.
    # It must recheck official main-draw scope, prior issues and durable
    # identity evidence. A failure must not be reported as acquisition success.
    preissue_note = None
    if preissue_collect is not None:
        collection_cutoff = clock()
        collection_ids, _ = select_prematch_targets(
            forecast_matches, as_of=collection_cutoff
        )
        collection_ids = unheld_ids(collection_ids, collection_cutoff, "LIVE_PREISSUE")
        if collection_ids:
            try:
                preissue_collect(conn, tuple(collection_ids), collection_cutoff)
                preissue_note = "PREISSUE_CALLBACK_RETURNED_NOT_QUALIFICATION_PROOF"
            except Exception:
                # Do not leak provider exception bodies or mark odds qualified.
                # Preserve the existing forecasting policy.
                preissue_note = "PREISSUE_CALLBACK_FAILED"
        else:
            preissue_note = "PREISSUE_NO_TARGETABLE_FIXTURES"
        print(preissue_note, flush=True)

    # Take a NEW forecast cutoff after collection and re-evaluate deadlines.
    prediction_as_of = clock()
    if not forecast_matches:
        fallback_matches = _existing_prematch_targets(conn, as_of=prediction_as_of)
        if fallback_matches:
            forecast_matches = fallback_matches
            degraded_ingest = True
            print(
                "LIVE_DEGRADED_CONTINUITY "
                f"candidates={len(fallback_matches)} "
                f"reason={ingest_failure or 'EMPTY_INGEST'} "
                f"cutoff={prediction_as_of.isoformat()}",
                flush=True,
            )
    eligible_target_ids, excluded_targets = select_prematch_targets(
        forecast_matches, as_of=prediction_as_of
    )
    target_match_ids = unheld_ids(eligible_target_ids, prediction_as_of, "LIVE_TARGET")
    eligible_target_id_set = set(target_match_ids)
    target_matches = [
        match
        for match in forecast_matches
        if match.match_id in eligible_target_id_set
    ]
    for exclusion in excluded_targets:
        # A retrospective backfill must never become a new pre-match target.
        # Log every exclusion so silence cannot be mistaken for full coverage.
        print(
            "LIVE_TARGET_EXCLUDED "
            f"match_id={exclusion['match_id']} reason={exclusion['reason']} "
            f"cutoff={prediction_as_of.isoformat()}",
            flush=True,
        )

    # 2. run the frozen full-slate runner + Manager.
    if target_match_ids:
        outcome = run_slate(conn, target_match_ids, prediction_as_of)
        # The runner returns an outcome (including a run ID) even when an agent
        # or Manager failed. Only a completed outcome is safe to send to
        # consensus, odds qualification, or the downstream Market evaluator.
        # Do not turn a failed prediction into a healthy zero-consensus slate.
        if outcome.runner_status != "COMPLETED":
            raise LivePilotPredictionRunFailed(
                f"prediction_run_id={outcome.prediction_run_id} "
                f"runner_status={outcome.runner_status} "
                f"failure_stage={outcome.failure_stage or '-'} "
                f"failure_reason={outcome.failure_reason or '-'}"
            )
        prediction_run_id = outcome.prediction_run_id
    else:
        outcome = None
        prediction_run_id = None

    consensus_match_ids = (
        tuple(load_consensus(conn, prediction_run_id)) if prediction_run_id is not None else ()
    )

    # 3. pinnapi sharp retrieval only when consensus exists.
    pinnapi_requests = 0
    sharp_by_match: dict[int, dict[str, Any]] = {}
    notes: list[str] = [provider_lineage] if provider_lineage else []
    if preissue_note is not None:
        notes.append(preissue_note)

    if consensus_match_ids:
        if pinnapi_key is None:
            notes.append("consensus exists but PINNAPI_KEY is unavailable")
        else:
            ensure_bookmaker_mapping(conn, prediction_as_of)
            try:
                board_received_at, board_payload = fetch_board(pinnapi_key)
            except TransportError as exc:
                # Surface the stable transport kind for operator diagnosis,
                # never the response body, credential or credential-bearing URL.
                safe_kind = (
                    exc.kind
                    if exc.kind in {"NETWORK", "TIMEOUT", "PARSE", "PROVIDER_ERROR"}
                    or (
                        exc.kind.startswith("HTTP_")
                        and len(exc.kind) == 8
                        and exc.kind[5:].isascii()
                        and exc.kind[5:].isdigit()
                    )
                    else "UNCLASSIFIED"
                )
                safe_category = (
                    exc.category
                    if getattr(exc, "category", None) in PINNAPI_FAILURE_CATEGORIES
                    else None
                )
                raise LivePilotPinnapiFailed(
                    f"pinnapi transport failed kind={safe_kind}"
                    + (f" category={safe_category}" if safe_category else "")
                ) from exc
            pinnapi_requests = 1
            board_observation_id = board_observation_id_factory()
            parse_result = parse_board(board_payload, board_received_at, board_observation_id)
            board_identity = parse_result.board_identity
            for event in parse_result.events:
                event_result = process_event(
                    conn,
                    event,
                    board_identity,
                    board_received_at,
                    consensus_match_ids,
                    prediction_as_of,
                )
                if event_result["match_id"] is not None:
                    sharp_by_match[event_result["match_id"]] = {
                        "requested": True,
                        "reconciliation_status": event_result["reconciliation_status"],
                        "pinnacle_event_id": event_result["event_id"],
                        "player_1_price": str(event.home_decimal_price),
                        "player_2_price": str(event.away_decimal_price),
                    }

    # 4. assemble summary truth.
    if build_match_entries is None:
        build_match_entries = _build_match_entries
    matches = build_match_entries(
        conn,
        target_matches,
        prediction_run_id,
        consensus_match_ids,
        sharp_by_match,
    )

    summary = build_live_summary(
        run_id=run_id,
        slate_date=slate_date.isoformat(),
        prediction_as_of=prediction_as_of,
        fixture_count=len(fixtures),
        fixture_reconciliation=fixture_reconciliation,
        target_count=len(target_match_ids),
        manager_consensus_count=len(consensus_match_ids),
        pinnapi_requests=pinnapi_requests,
        provider_lineage=provider_lineage,
        matches=matches,
    )
    summary["fixture_identity_holds"] = list(identity_hold_evidence.values())
    summary_path = write_summary(summary, artifacts_dir=artifacts_dir, run_id=run_id)

    status = _final_status(target_match_ids, consensus_match_ids)
    # A rejected eligible or unresolved fixture is not proof of an empty slate.
    # Scope exclusions alone are expected; all other rejections retain an
    # incomplete-coverage status. Never guess the provider's numeric state.
    # An exact duplicate already has its representative in this receipt.
    # Conflicting rows or missing statuses remain unresolved.
    expected_exclusions = sum(
        fixture_reconciliation["fixture_rejection_reasons"].get(reason, 0)
        for reason in ("out_of_scope_event_type", "duplicate_fixture_in_receipt")
    )
    unresolved_rejections = fixture_reconciliation["fixture_rows_rejected"] - expected_exclusions
    if conflicting_version_ids:
        notes.append(f"conflicting_canonical_fixture_versions={conflicting_version_ids}")
    if unresolved_rejections or conflicting_version_ids:
        status = ("LIVE_MVP_PARTIAL_FIXTURE_INGEST" if target_match_ids
                  else "LIVE_MVP_INCOMPLETE_EMPTY_SLATE")
        notes.append(f"unresolved_fixture_rejections={unresolved_rejections}")
    if degraded_ingest or ingest_failure is not None:
        status = (
            "LIVE_MVP_DEGRADED_INGEST_CONTINUITY"
            if target_match_ids
            else "LIVE_MVP_INGEST_FAILED_NO_TARGETS"
        )
        notes.append(f"degraded_ingest_continuity={ingest_failure or 'EMPTY_INGEST'}")
    if identity_hold_evidence:
        status = ("LIVE_MVP_PARTIAL_FIXTURE_INGEST" if target_match_ids
                  else "LIVE_MVP_INCOMPLETE_EMPTY_SLATE")
        held_fixture_ids = {row["match_id"] for row in identity_hold_evidence.values()}
        notes.append(f"fixture_identity_held={len(held_fixture_ids)}")
    return LiveMvpResult(
        status=status,
        run_id=run_id,
        slate_date=slate_date.isoformat(),
        prediction_as_of=prediction_as_of,
        prediction_run_id=prediction_run_id,
        fixture_count=len(fixtures),
        fixture_rows_seen=fixture_reconciliation["fixture_rows_seen"],
        fixture_rows_ingested=fixture_reconciliation["fixture_rows_ingested"],
        fixture_rows_rejected=fixture_reconciliation["fixture_rows_rejected"],
        fixture_rejection_reasons=tuple(
            fixture_reconciliation["fixture_rejection_reasons"].items()
        ),
        target_count=len(target_match_ids),
        manager_consensus_count=len(consensus_match_ids),
        pinnapi_requests=pinnapi_requests,
        matches=tuple(matches),
        summary_path=str(summary_path),
        notes=tuple(notes),
        fixture_unsupported_statuses=unsupported_event_status_counts(ingest_outcome),
        fixture_identity_holds=tuple(identity_hold_evidence.values()),
    )


def _build_match_entries(
    conn: psycopg.Connection,
    target_matches,
    prediction_run_id: int | None,
    consensus_match_ids: tuple[int, ...],
    sharp_by_match: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    if not target_matches:
        return []

    match_ids = [m.match_id for m in target_matches]
    base = _load_match_base(conn, match_ids)
    predictions = _load_predictions(conn, prediction_run_id)
    manager = _load_manager(conn, prediction_run_id)

    consensus_set = set(consensus_match_ids)
    entries: list[dict[str, Any]] = []
    for tm in target_matches:
        mid = tm.match_id
        info = base.get(mid, {})
        preds = predictions.get(mid, {})
        mgr = manager.get(mid, {})

        agent = {}
        for agent_code, display in (
            ("AGENT_1_SURFACE_ELO", "agent_1"),
            ("AGENT_2_HIERARCHICAL_MARKOV", "agent_2"),
            ("AGENT_3_INTRANSITIVITY", "agent_3"),
        ):
            p = preds.get(agent_code)
            if p is None:
                agent[display] = {"probability": None, "selection": None, "abstained": True}
            else:
                agent[display] = {
                    "probability": str(p["win_probability"]) if p["win_probability"] is not None else None,
                    "selection": p["selection_side"],
                    "abstained": p["prediction_status"] == "ABSTAINED",
                }

        sharp = sharp_by_match.get(mid, {"requested": mid in consensus_set})
        client_state = _client_state(mgr, sharp, mid in consensus_set)

        entries.append(
            {
                "match_id": mid,
                "event_key": info.get("event_key"),
                "tournament": info.get("tournament"),
                "competition_tier": info.get("competition_tier"),
                "scheduled_start": info.get("scheduled_start"),
                "player_1": info.get("player_1"),
                "player_2": info.get("player_2"),
                **agent,
                "manager": mgr,
                "sharp": sharp,
                "client_state": client_state,
            }
        )
    return entries


def _client_state(manager: dict[str, Any], sharp: dict[str, Any], is_consensus: bool) -> str:
    if manager.get("result") != "CONSENSUS":
        return "NO_BET_MODEL"
    if sharp.get("reconciliation_status") == "IDENTITY_CONFLICT":
        return "RECONCILIATION_FAILED"
    if sharp.get("reconciliation_status") == "RESOLVED":
        return "AWAITING_OFFERED_PRICE"
    return "SHARP_UNAVAILABLE"


def _load_match_base(conn: psycopg.Connection, match_ids: list[int]) -> dict[int, dict[str, Any]]:
    if not match_ids:
        return {}
    rows = conn.execute(
        """
        SELECT
            m.match_id,
            msi.source_match_id,
            t.canonical_name,
            mv.competition_tier,
            mv.match_start_at,
            p1.canonical_name,
            p2.canonical_name
        FROM matches m
        JOIN tournament_editions te ON te.tournament_edition_id = m.tournament_edition_id
        JOIN tournaments t ON t.tournament_id = te.tournament_id
        JOIN LATERAL (
            SELECT player_1_id, player_2_id, competition_tier, match_start_at
            FROM match_versions
            WHERE match_id = m.match_id
            ORDER BY as_of DESC, source_observed_at DESC, match_version_id DESC
            LIMIT 1
        ) mv ON TRUE
        JOIN players p1 ON p1.player_id = mv.player_1_id
        JOIN players p2 ON p2.player_id = mv.player_2_id
        LEFT JOIN LATERAL (
            SELECT source_match_id FROM match_source_ids
            WHERE match_id = m.match_id AND source_system = 'API_TENNIS'
            ORDER BY match_source_id LIMIT 1
        ) msi ON TRUE
        WHERE m.match_id = ANY(%s)
        """,
        (match_ids,),
    ).fetchall()
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        out[row[0]] = {
            "event_key": row[1],
            "tournament": row[2],
            "competition_tier": row[3],
            "scheduled_start": row[4].isoformat() if row[4] is not None else None,
            "player_1": row[5],
            "player_2": row[6],
        }
    return out


def _load_predictions(conn: psycopg.Connection, prediction_run_id: int | None) -> dict[int, dict[str, dict]]:
    if prediction_run_id is None:
        return {}
    rows = conn.execute(
        """
        SELECT match_id, agent_code::text, prediction_status::text, selection_side, win_probability
        FROM predictions
        WHERE prediction_run_id = %s
        """,
        (prediction_run_id,),
    ).fetchall()
    out: dict[int, dict[str, dict]] = {}
    for row in rows:
        match_id, agent_code, status, side, prob = row
        out.setdefault(match_id, {})[agent_code] = {
            "prediction_status": status,
            "selection_side": side,
            "win_probability": prob,
        }
    return out


def _load_manager(conn: psycopg.Connection, prediction_run_id: int | None) -> dict[int, dict[str, Any]]:
    if prediction_run_id is None:
        return {}
    rows = conn.execute(
        """
        SELECT match_id, manager_status::text, selected_side, consensus_probability, reason_code::text
        FROM manager_consensus_results
        WHERE prediction_run_id = %s
        """,
        (prediction_run_id,),
    ).fetchall()
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        match_id, status, side, prob, reason = row
        out[match_id] = {
            "result": status,
            "selected_side": side,
            "consensus_probability": str(prob) if prob is not None else None,
            "reason": reason,
        }
    return out
