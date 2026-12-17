"""Scheduled multi-day Live MVP runner for Railway cron.

Runs a bounded UTC slate horizon with no retries or polling. API-Tennis fixtures
are fetched once per slate date. PINNAPI is fetched at most once for the entire
batch. Type A remains Manager/model dependent; Type B price dispersion scans the
whole canonical in-scope scheduled fixture slate independently of model targets.
API-Tennis pre-match odds are fetched at most once per batch. Prospective CLV
finalization reuses already-persisted odds snapshots and makes no provider calls.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from contextlib import nullcontext
from typing import Any, Callable
from uuid import uuid4

import psycopg

from sports_edge_tennis.clv import activation_from_env, finalize_closing_evidence
from sports_edge_tennis.live import production_lock, provider_circuit, provider_failures
from sports_edge_tennis.live.api_tennis_fixture_compat import (
    ingest_api_tennis_source_a_fixtures_with_upcoming_status,
)
from sports_edge_tennis.live.bootstrap import ensure_pinnapi_bookmaker_mapping
from sports_edge_tennis.live.credentials import MissingCredentialError, load_secret
from sports_edge_tennis.live.oddspapi import (
    ODDSPAPI_PLAN_BOOKMAKERS,
    ODDSPAPI_SHARP_BOOKMAKER,
    fetch_oddspapi_tennis_fixtures,
    fetch_oddspapi_tennis_odds_for_books,
    merge_oddspapi_odds_books,
    parse_oddspapi_tennis_fixture,
)
from sports_edge_tennis.live.oddspapi_budget import (
    OddspapiBudgetError,
    OddspapiBudgetPolicy,
    bounded_qualification_plan,
    enforce_oddspapi_budget,
)
from sports_edge_tennis.live.oddspapi_ledger import (
    OddspapiAttemptCap,
    OddspapiBudgetExceeded,
    OddspapiLedgerBinding,
    OddspapiLedgerConfig,
)
from sports_edge_tennis.live.oddspapi_identity_cache import (
    OddspapiCachedIdentity,
    partition_cached_identities,
    upsert_cached_identity,
)
from sports_edge_tennis.live.oddspapi_odds import (
    ingest_oddspapi_tennis_odds,
    warm_fixture_omission_holds,
)
from sports_edge_tennis.live.pending_acquisition_review import ReviewPendingAcquisition
from sports_edge_tennis.odds.providers.oddspapi_tennis import new_oddspapi_response_id
from sports_edge_tennis.live.prospective_manager_capture import (
    capture_heartbeat,
    observe_first_issued_runs,
)
from sports_edge_tennis.live.oddspapi_reconciliation import (
    OddspapiReconciliationError,
    reconcile_oddspapi_event,
)
from sports_edge_tennis.live.offered import ingest_api_tennis_offered_odds
from sports_edge_tennis.live.orchestrator import (
    LiveMvpError,
    LivePilotApiTennisFailed,
    LivePilotSportradarFailed,
    run_live_mvp,
)
from sports_edge_tennis.live.price_slate import load_price_scanner_candidate_match_ids
from sports_edge_tennis.live.provider_failures import classify_provider_failure
from sports_edge_tennis.live.provider_authority import (
    LEGACY_DATA_MODE,
    LEGACY_ODDS_MODE,
    TARGET_DATA_MODE,
    TARGET_ODDS_MODE,
    assert_cutover_ready,
    load_provider_authority,
)
from sports_edge_tennis.live.sharp_slate import normalize_pinnapi_board_for_matches
from sports_edge_tennis.live.target_fixtures import (
    fetch_sportradar_fixture_rows,
    ingest_sportradar_fixture_rows,
)
from sports_edge_tennis.live.transport import (
    TransportError,
    fetch_api_tennis_odds,
    fetch_pinnapi_board,
)
from sports_edge_tennis.publication import PublicationHalted
from sports_edge_tennis.market import (
    SharpReferenceSpec,
    ensure_market_policy_version_v2,
    evaluate_and_persist_market_slate,
)
from sports_edge_tennis.market.type_b import scan_type_b_value_signals
from sports_edge_tennis.market.type_b_persistence import (
    consecutive_zero_signal_days,
    persist_type_b_scan,
)
from sports_edge_tennis.odds.providers.pinnapi import new_pinnapi_board_observation_id


_SHARP = SharpReferenceSpec(source_system="SHARP", bookmaker_code="PINNACLE")


def _db_dsn() -> str | None:
    return os.environ.get("TENNIS_DATABASE_URL") or os.environ.get("DATABASE_URL")


def _today_utc() -> date:
    return datetime.now(timezone.utc).date()


def _log(message: str) -> None:
    print(message, flush=True)


def _new_acquisition_correlation_id(start_date: date, prediction_run_ids: list[int]) -> str:
    """A unique acquisition invocation, not a reusable calendar-day label."""
    run_scope = ",".join(str(i) for i in sorted(set(prediction_run_ids))) or "none"
    return f"live:{start_date.isoformat()}:{run_scope}:{uuid4().hex}"


def _load_manager_reason_counts(
    conn: psycopg.Connection,
    prediction_run_id: int,
) -> tuple[tuple[str, str, int], ...]:
    """Return compact persisted Manager outcome counts for production diagnostics."""
    rows = conn.execute(
        """
        SELECT manager_status::text, reason_code::text, count(*)
        FROM manager_consensus_results
        WHERE prediction_run_id = %s
        GROUP BY manager_status, reason_code
        ORDER BY manager_status, reason_code
        """,
        (prediction_run_id,),
    ).fetchall()
    return tuple((row[0], row[1], int(row[2])) for row in rows)


def _load_market_reason_counts(
    conn: psycopg.Connection,
    prediction_run_id: int,
) -> tuple[tuple[str, str, str, int], ...]:
    """Return compact persisted Type A Market outcome counts for diagnostics."""
    rows = conn.execute(
        """
        SELECT signal_type::text, decision_status::text, reason_code::text, count(*)
        FROM decisions
        WHERE prediction_run_id = %s
          AND market_policy_version_id IS NOT NULL
        GROUP BY signal_type, decision_status, reason_code
        ORDER BY signal_type, decision_status, reason_code
        """,
        (prediction_run_id,),
    ).fetchall()
    return tuple((row[0], row[1], row[2], int(row[3])) for row in rows)


def _load_missing_market_diagnostics(
    conn: psycopg.Connection,
    prediction_run_id: int,
    *,
    decision_as_of: datetime,
    odds_ttl_minutes: int,
    odds_result: dict[str, Any] | None,
) -> tuple[tuple[int, int, str | None, bool, int, int, datetime | None], ...]:
    """Explain only persisted MISSING_MARKET consensuses without changing decisions."""
    cutoff = decision_as_of - timedelta(minutes=odds_ttl_minutes)
    rows = conn.execute(
        """
        SELECT
            d.match_id,
            mcr.selected_side,
            src.source_match_id,
            count(os.odds_snapshot_id) FILTER (
                WHERE os.source_system = 'OFFERED'
            ) AS offered_rows,
            count(os.odds_snapshot_id) FILTER (
                WHERE os.source_system = 'OFFERED'
                  AND os.selection_type = CASE
                      WHEN mcr.selected_side = 1 THEN 'PLAYER_1'::market_selection_type
                      ELSE 'PLAYER_2'::market_selection_type
                  END
                  AND os.market_status = 'OPEN'
                  AND os.decimal_price > 1
                  AND os.source_observed_at >= %s
                  AND os.source_observed_at <= %s
            ) AS fresh_selected_rows,
            max(os.source_observed_at) FILTER (
                WHERE os.source_system = 'OFFERED'
            ) AS latest_offered_at
        FROM decisions d
        JOIN manager_consensus_results mcr
          ON mcr.manager_consensus_result_id = d.manager_consensus_result_id
        LEFT JOIN LATERAL (
            SELECT source_match_id
            FROM match_source_ids
            WHERE match_id = d.match_id
              AND source_system = 'API_TENNIS'
            ORDER BY match_source_id DESC
            LIMIT 1
        ) src ON TRUE
        LEFT JOIN odds_snapshots os
          ON os.match_id = d.match_id
        WHERE d.prediction_run_id = %s
          AND d.market_policy_version_id IS NOT NULL
          AND d.reason_code = 'MISSING_MARKET'
          AND mcr.manager_status = 'CONSENSUS'
        GROUP BY d.match_id, mcr.selected_side, src.source_match_id
        ORDER BY d.match_id
        """,
        (cutoff, decision_as_of, prediction_run_id),
    ).fetchall()

    payload = odds_result or {}
    return tuple(
        (
            int(row[0]),
            int(row[1]),
            str(row[2]) if row[2] is not None else None,
            str(row[2]) in payload if row[2] is not None else False,
            int(row[3]),
            int(row[4]),
            row[5],
        )
        for row in rows
    )


def _format_fixture_rejection_reasons(reasons: tuple[tuple[str, int], ...]) -> str:
    if not reasons:
        return "none"
    return ",".join(f"{reason}={count}" for reason, count in reasons)


def _oddspapi_budget_policy_from_env() -> OddspapiBudgetPolicy:
    def _int(name: str, default: int) -> int:
        raw = os.environ.get(name)
        if raw in (None, ""):
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    return OddspapiBudgetPolicy(
        monthly_limit=_int("ODDSPAPI_MONTHLY_LIMIT", 5000),
        reserve=_int("ODDSPAPI_MONTHLY_RESERVE", 500),
        per_cycle_limit=_int("ODDSPAPI_PER_CYCLE_LIMIT", 5),
    )


def _oddspapi_ledger_config_from_env() -> OddspapiLedgerConfig:
    policy = _oddspapi_budget_policy_from_env()
    return OddspapiLedgerConfig(
        monthly_limit=policy.monthly_limit,
        reserve=policy.reserve,
    )


def _load_manager_consensus_match_ids(
    conn: psycopg.Connection,
    prediction_run_ids: list[int],
) -> list[int]:
    if not prediction_run_ids:
        return []
    rows = conn.execute(
        """
        SELECT DISTINCT match_id
        FROM manager_consensus_results
        WHERE prediction_run_id = ANY(%s)
          AND manager_status = 'CONSENSUS'
        """,
        (list(prediction_run_ids),),
    ).fetchall()
    return [int(row[0]) for row in rows]


def _manager_consensus_betradar_ids(
    conn: psycopg.Connection,
    match_ids: list[int],
) -> set[str]:
    if not match_ids:
        return set()
    rows = conn.execute(
        """
        SELECT source_match_id
        FROM match_source_ids
        WHERE source_system = 'SPORTRADAR'
          AND match_id = ANY(%s)
        """,
        (list(match_ids),),
    ).fetchall()
    keys: set[str] = set()
    for row in rows:
        text = str(row[0])
        keys.add(
            text[len("sr:sport_event:") :] if text.startswith("sr:sport_event:") else text
        )
    return keys


def _load_manager_consensus_context(
    conn: psycopg.Connection,
    prediction_run_ids: list[int],
) -> list[dict[str, object]]:
    if not prediction_run_ids:
        return []
    rows = conn.execute(
        """
        SELECT DISTINCT
            mcr.match_id,
            src.source_match_id,
            mv.match_start_at
        FROM manager_consensus_results mcr
        LEFT JOIN LATERAL (
            SELECT match_start_at
            FROM match_versions
            WHERE match_id = mcr.match_id
            ORDER BY as_of DESC, source_observed_at DESC, match_version_id DESC
            LIMIT 1
        ) mv ON TRUE
        LEFT JOIN LATERAL (
            SELECT source_match_id
            FROM match_source_ids
            WHERE match_id = mcr.match_id
              AND source_system = 'SPORTRADAR'
            ORDER BY match_source_id DESC
            LIMIT 1
        ) src ON TRUE
        WHERE mcr.prediction_run_id = ANY(%s)
          AND mcr.manager_status = 'CONSENSUS'
        """,
        (list(prediction_run_ids),),
    ).fetchall()
    context: list[dict[str, object]] = []
    for row in rows:
        raw_event = str(row[1]) if row[1] is not None else None
        betradar_id = None
        if raw_event:
            betradar_id = (
                raw_event[len("sr:sport_event:") :]
                if raw_event.startswith("sr:sport_event:")
                else raw_event
            )
        context.append(
            {
                "match_id": int(row[0]),
                "sportradar_event_id": raw_event,
                "betradar_id": betradar_id,
                "scheduled_start": row[2],
            }
        )
    return context


# Discovery-time identity for API-Tennis fixtures has no Betradar bridge, so a
# tighter start-time window than the reconciler default is used to admit a link.
ODDSPAPI_DISCOVERY_MAX_START_DELTA_MINUTES = 60


def _resolve_cold_oddspapi_identities(
    conn: psycopg.Connection,
    *,
    discovery_rows: list[dict[str, Any]],
    cold_context: list[dict[str, object]],
    now: datetime,
) -> tuple[list[int], int, int]:
    """Link discovered OddsPapi fixtures to cold consensus matches, read-only.

    Uses the shared reconciler without persisting: an existing ODDSPAPI mapping,
    else a Betradar bridge when the canonical match has one (Sportradar data),
    else deterministic participant names in exactly one orientation plus start
    time (API-Tennis data). Only EXACT/EXISTING links inside the cold scope are
    cached, with the reconciler's orientation. A match claimed by two fixtures,
    or a fixture whose identity is inconsistent, is left uncached (fail closed).
    Durable ``match_source_ids`` links are only written later by ingestion.

    Returns ``(tournament_ids, cached, rejected)``.
    """
    by_match = {int(item["match_id"]): item for item in cold_context}
    scope = tuple(sorted(by_match))
    if not scope:
        return [], 0, 0
    links: dict[int, list[tuple[Any, Any]]] = {}
    rejected = 0
    for payload in discovery_rows:
        try:
            envelope = parse_oddspapi_tennis_fixture(payload)
        except ValueError:
            continue
        try:
            resolution = reconcile_oddspapi_event(
                conn,
                envelope=envelope,
                candidate_match_ids=scope,
                as_of=now,
                max_start_delta_minutes=ODDSPAPI_DISCOVERY_MAX_START_DELTA_MINUTES,
                persist=False,
            )
        except OddspapiReconciliationError:
            rejected += 1
            continue
        if resolution.status in ("AMBIGUOUS", "CONFLICT"):
            rejected += 1
            continue
        if (
            resolution.status not in ("EXACT", "EXISTING")
            or resolution.match_id not in by_match
            or resolution.candidate is None
        ):
            continue
        links.setdefault(int(resolution.match_id), []).append(
            (envelope, resolution.candidate)
        )

    tournament_ids: list[int] = []
    cached = 0
    for match_id, found in sorted(links.items()):
        fixture_ids = {envelope.fixture_id for envelope, _ in found}
        if len(fixture_ids) != 1:
            rejected += 1
            continue
        envelope, candidate = found[0]
        item = by_match[match_id]
        tournament_ids.append(envelope.tournament_id)
        upsert_cached_identity(
            conn,
            OddspapiCachedIdentity(
                canonical_match_id=match_id,
                sportradar_event_id=item.get("sportradar_event_id"),
                oddspapi_event_id=envelope.fixture_id,
                betradar_id=envelope.betradar_id,
                oddspapi_tournament_id=envelope.tournament_id,
                player_orientation=candidate.provider_orientation,
                resolution_status="EXACT",
                scheduled_start=item["scheduled_start"],
                resolved_at=now,
                last_verified_at=now,
            ),
        )
        cached += 1
    return tournament_ids, cached, rejected


def main(
    argv: list[str] | None = None,
    *,
    summary_sink: Callable[[dict[str, int | tuple[int, ...]]], None] | None = None,
    provider_decision: provider_circuit.CircuitDecision | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="Sports Edge Tennis scheduled live horizon")
    parser.add_argument("--start-date", type=date.fromisoformat, default=_today_utc())
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--dsn", default=_db_dsn())
    parser.add_argument("--artifacts-dir", default="artifacts/live_mvp")
    parser.add_argument("--preissue-manifest", type=Path)
    parser.add_argument("--preissue-evidence-dir", type=Path)
    args = parser.parse_args(argv)

    if bool(args.preissue_manifest) != bool(args.preissue_evidence_dir):
        _log("BLOCKED_PREISSUE_REQUIRES_MANIFEST_AND_PRIVATE_DIRECTORY")
        return 2
    if args.days < 1 or args.days > 7:
        _log("BLOCKED_INVALID_HORIZON: --days must be between 1 and 7")
        return 2
    if not args.dsn:
        _log("BLOCKED_NO_LIVE_MVP_DATABASE: no DSN configured")
        return 2

    # Exactly one production batch per environment. Acquire the authoritative
    # ownership lock before schema work, provider calls, or run creation. A
    # refused invocation exits immediately without touching providers.
    try:
        lock_info = production_lock.acquire_production_batch_lock(args.dsn)
    except psycopg.Error as exc:
        _log(f"PRODUCTION_LOCK_UNAVAILABLE error_type={type(exc).__name__}")
        return 2
    if lock_info is None:
        _log(
            "LIVE_BATCH_SKIPPED "
            f"status={production_lock.SKIPPED_ALREADY_RUNNING} "
            f"environment={production_lock.default_environment()} "
            f"owner={production_lock.default_owner()}"
        )
        if summary_sink is not None:
            summary_sink({"skipped_already_running": 1})
        return 0
    _log(
        "PRODUCTION_LOCK_ACQUIRED "
        f"environment={lock_info.environment} owner={lock_info.owner} "
        f"reentrant={int(lock_info.reentrant)}"
    )
    try:
        return _run_batch(args, summary_sink, provider_decision=provider_decision)
    finally:
        production_lock.release_production_batch_lock(lock_info)
        _log(
            "PRODUCTION_LOCK_RELEASED "
            f"environment={lock_info.environment} owner={lock_info.owner}"
        )


def _resolve_provider_circuit(
    dsn: str,
    configured_authority,
) -> provider_circuit.CircuitDecision:
    """Resolve the single provider pair for this batch, fail-safe to configured.

    The circuit only engages when the configured authority is the primary pair
    (SPORTRADAR_V3 + ODDSPAPI_TENNIS). Any durable-state problem degrades to the
    configured pair, preserving the previous fail-closed behavior.
    """
    if not provider_circuit.circuit_is_active(configured_authority):
        return provider_circuit.disabled_decision(configured_authority)
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            store = provider_circuit.PostgresCircuitStateStore(conn)
            return provider_circuit.resolve_provider_pair(
                store=store,
                configured=configured_authority,
                env=os.environ,
                now=datetime.now(timezone.utc),
                probe=provider_circuit.sportradar_health_probe(os.environ),
            )
    except (provider_circuit.CircuitStoreUnavailable, psycopg.Error, OSError) as exc:
        _log(f"PROVIDER_CIRCUIT_UNAVAILABLE error_type={type(exc).__name__}")
        return provider_circuit.disabled_decision(configured_authority)


def _record_provider_circuit_outcome(
    dsn: str,
    configured_authority,
    *,
    success: bool,
    failure_kind: str | None,
) -> None:
    """Persist the primary provider's outcome for the finished cycle."""
    if not provider_circuit.circuit_is_active(configured_authority):
        return
    try:
        with psycopg.connect(dsn, autocommit=True) as conn:
            store = provider_circuit.PostgresCircuitStateStore(conn)
            provider_circuit.record_primary_outcome(
                store=store,
                configured=configured_authority,
                now=datetime.now(timezone.utc),
                success=success,
                failure_kind=failure_kind,
                env=os.environ,
            )
    except (provider_circuit.CircuitStoreUnavailable, psycopg.Error, OSError) as exc:
        _log(f"PROVIDER_CIRCUIT_STATE_WRITE_FAILED error_type={type(exc).__name__}")


def _primary_rate_limit_kind(kinds: list[str | None]) -> str | None:
    for kind in kinds:
        if not kind:
            continue
        classified = provider_failures.classify_provider_failure(kind)
        if (
            classified.failure_class
            is provider_failures.ProviderFailureClass.RATE_LIMIT
        ):
            return kind
    return None


def _apply_primary_circuit_policy(
    dsn: str,
    configured_authority,
    *,
    totals: dict[str, int],
    failure_kinds: list[str | None],
) -> None:
    """Record the primary provider outcome and open the circuit by class.

    * RATE_LIMIT (HTTP 429) is a confirmed availability signal: ANY primary
      slate receiving it opens the circuit for the NEXT atomic cycle, even when
      other slates succeeded. The current batch still finishes on the primary
      pair; there is no mid-cycle switch.
    * TIMEOUT/NETWORK/SERVER_ERROR are conservative: the circuit opens only when
      the whole primary batch failed (no successful slate).
    * AUTH/CONTRACT/unknown remain fail-closed and never open the circuit.
    """
    rate_limit_kind = _primary_rate_limit_kind(failure_kinds)
    if rate_limit_kind is not None:
        _record_provider_circuit_outcome(
            dsn, configured_authority, success=False, failure_kind=rate_limit_kind
        )
        return

    if totals["slates"] == 0 and totals["failed_slates"]:
        eligible_kind = next(
            (
                kind
                for kind in failure_kinds
                if kind and provider_failures.is_failover_eligible(kind)
            ),
            None,
        )
        _record_provider_circuit_outcome(
            dsn,
            configured_authority,
            success=False,
            failure_kind=eligible_kind
            or (failure_kinds[0] if failure_kinds else None),
        )
        return

    # A healthy primary cycle completes a HALF_OPEN recovery.
    _record_provider_circuit_outcome(
        dsn, configured_authority, success=True, failure_kind=None
    )


def _run_batch(
    args,
    summary_sink: Callable[[dict[str, int | tuple[int, ...]]], None] | None,
    *,
    provider_decision: provider_circuit.CircuitDecision | None = None,
    pending_review_before_attempt: Callable[[], None] | None = None,
    pending_review_owner: ReviewPendingAcquisition | None = None,
) -> int:
    if pending_review_before_attempt is not None:
        # A callback alone cannot prove the eventual writer owns the same
        # generation. Reject old review invocation rather than bypass ownership.
        _log("BLOCKED_PENDING_REVIEW_OWNER_REQUIRED")
        return 2
    if pending_review_owner is not None:
        if os.environ.get("RAILWAY_PROJECT_ID") or os.getenv("RAILWAY_ENVIRONMENT_NAME","").lower()=="production":
            _log("BLOCKED_PENDING_REVIEW_PRODUCTION")
            return 2
        if (not isinstance(pending_review_owner, ReviewPendingAcquisition)
                or pending_review_owner.books != ODDSPAPI_PLAN_BOOKMAKERS):
            _log("BLOCKED_PENDING_REVIEW_SCOPE")
            return 2
        pending_review_before_attempt = pending_review_owner.before_attempt
    # Explicit isolated review dependency only. No CLI or environment activation.
    # Until publication/delivery share this barrier, never evaluate commercial
    # decisions in this review mode. The normal runner remains unchanged.
    try:
        configured_authority = load_provider_authority(os.environ)
    except ValueError as exc:
        _log(f"BLOCKED_PROVIDER_AUTHORITY: {exc}")
        return 2

    _log(
        "LIVE_BATCH_START "
        f"start_date={args.start_date.isoformat()} days={args.days} "
        f"data_provider={configured_authority.data_mode} "
        f"odds_provider={configured_authority.odds_mode} "
        f"pinnapi_configured={bool(load_secret('PINNAPI_KEY'))}"
    )

    # One atomic provider-pair decision for the entire batch. production_batch
    # resolves and validates it once and passes the same object here; direct
    # `python -m ...batch` invocation resolves it here. Downstream code never
    # re-reads the provider mode environment variables.
    if provider_decision is None:
        circuit_decision = _resolve_provider_circuit(args.dsn, configured_authority)
    else:
        circuit_decision = provider_decision
    provider_authority = circuit_decision.authority
    if pending_review_before_attempt is not None and provider_authority.odds_mode != TARGET_ODDS_MODE:
        _log("BLOCKED_PENDING_REVIEW_UNSUPPORTED_ODDS_AUTHORITY")
        return 2
    provider_env = circuit_decision.apply_env(os.environ)
    # API_TENNIS + ODDSPAPI_TENNIS is admitted only by load_provider_authority's
    # explicit authorization gate; readiness is asserted below like every pair.
    _log(
        "LIVE_PROVIDER_AUTHORITY "
        f"data_provider={provider_authority.data_mode} "
        f"odds_provider={provider_authority.odds_mode} "
        f"circuit={circuit_decision.state} "
        f"reason={circuit_decision.reason}"
    )

    if provider_authority.data_mode == LEGACY_DATA_MODE:
        fixture_provider_key = load_secret("API_TENNIS_API_KEY")
        if not fixture_provider_key:
            _log("BLOCKED_MISSING_API_TENNIS_KEY")
            return 2
    elif provider_authority.data_mode == TARGET_DATA_MODE:
        fixture_provider_key = load_secret("SPORTRADAR_TENNIS_API_KEY")
        if not fixture_provider_key:
            _log("BLOCKED_MISSING_SPORTRADAR_TENNIS_API_KEY")
            return 2
    else:  # defensive, load_provider_authority already validates this.
        _log("BLOCKED_UNSUPPORTED_DATA_PROVIDER")
        return 2

    pinnapi_key = (
        load_secret("PINNAPI_KEY")
        if provider_authority.odds_mode == LEGACY_ODDS_MODE
        else None
    )
    oddspapi_key = (
        load_secret("ODDSPAPI_API_KEY")
        if provider_authority.odds_mode == TARGET_ODDS_MODE
        else None
    )
    if provider_authority.odds_mode == TARGET_ODDS_MODE and not oddspapi_key:
        _log("BLOCKED_MISSING_ODDSPAPI_API_KEY")
        return 2
    # The offered-odds leg of the legacy odds authority is served by API-Tennis,
    # independently of which provider supplies fixtures. Load its key
    # separately so a data-only failover never sends the Sportradar key to the
    # legacy odds endpoint.
    legacy_odds_key = (
        load_secret("API_TENNIS_API_KEY")
        if provider_authority.odds_mode == LEGACY_ODDS_MODE
        else None
    )
    totals = {
        "slates": 0,
        "failed_slates": 0,
        "fixtures": 0,
        "targets": 0,
        "consensus": 0,
        "price_candidates": 0,
        "pinnapi_requests": 0,
        "offered_requests": 0,
        "offered_quotes": 0,
        "oddspapi_events": 0,
        "oddspapi_exact": 0,
        "oddspapi_ambiguous": 0,
        "oddspapi_conflict": 0,
        "bets": 0,
        "type_b_value_signals": 0,
        "close_finalized": 0,
        "clv_calculated": 0,
    }
    prediction_run_ids: list[int] = []
    shadow_capture_enabled = os.environ.get("TENNIS_FORWARD_MANAGER_SHADOW_CAPTURE") == "1"
    shadow_capture_attempted = 0
    shadow_capture_successful = 0
    shadow_capture_failed = 0
    shadow_capture_records = 0
    primary_failure_kinds: list[str | None] = []
    offered_odds_result: dict[str, Any] | None = None

    board_observation_id = new_pinnapi_board_observation_id()
    board_cache: dict[str, Any] = {}

    def fetch_board_once(key: str) -> tuple[datetime, dict[str, Any]]:
        if not board_cache:
            received_at, payload = fetch_pinnapi_board(key)
            board_cache["received_at"] = received_at
            board_cache["payload"] = payload
        return board_cache["received_at"], board_cache["payload"]

    try:
        _log("LIVE_BATCH_DB_CONNECT")
        with psycopg.connect(args.dsn, autocommit=True) as conn:
            _log("LIVE_BATCH_DB_CONNECTED")
            # Enforce the same cutover gate even when live.batch is invoked
            # directly instead of through production_batch. The gate always
            # reflects the resolved pair, never the raw environment.
            assert_cutover_ready(conn, env=provider_env)
            if pinnapi_key:
                ensure_pinnapi_bookmaker_mapping(conn)
                _log("LIVE_BATCH_PINNAPI_MAPPING_READY")

            # Allocate one shared cap for the entire batch, including any explicitly
            # approved pre-forecast pilot. Default cron has no manifest or callback.
            cycle_attempt_cap = None
            preissue_callback = None
            if getattr(args, "preissue_manifest", None):
                if provider_authority.odds_mode != TARGET_ODDS_MODE or provider_authority.data_mode != LEGACY_DATA_MODE:
                    _log("BLOCKED_PREISSUE_REQUIRES_APPROVED_API_TENNIS_ODDSPAPI_PAIR")
                    return 2
                from sports_edge_tennis.live.preissue_manifest import load_manifest, bind_collector
                try:
                    now = datetime.now(timezone.utc)
                    manifest = load_manifest(args.preissue_manifest, now=now)
                    cycle_attempt_cap = OddspapiAttemptCap(int(_oddspapi_budget_policy_from_env().per_cycle_limit))
                    preissue_callback = bind_collector(
                        manifest, directory=args.preissue_evidence_dir,
                        api_key=oddspapi_key, ledger_config=_oddspapi_ledger_config_from_env(),
                        attempt_cap=cycle_attempt_cap, clock=lambda: datetime.now(timezone.utc),
                    )
                except Exception:
                    _log("BLOCKED_PREISSUE_MANIFEST_OR_PRIVATE_REPORT")
                    return 2
            for offset in range(args.days):
                slate_date = args.start_date + timedelta(days=offset)
                slate_pinnapi_key = (
                    pinnapi_key if totals["pinnapi_requests"] == 0 else None
                )
                _log(
                    "SLATE_START "
                    f"date={slate_date.isoformat()} "
                    f"pinnapi_allowed={bool(slate_pinnapi_key)}"
                )
                try:
                    live_kwargs: dict[str, Any] = {
                        "conn": conn,
                        "slate_date": slate_date,
                        # run_live_mvp keeps this legacy parameter name, but the
                        # injected fetch_fixtures contract is provider-neutral.
                        "api_tennis_key": fixture_provider_key,
                        "pinnapi_key": slate_pinnapi_key,
                        "fetch_board": fetch_board_once,
                        "board_observation_id_factory": lambda: board_observation_id,
                        "artifacts_dir": Path(args.artifacts_dir),
                        "provider_lineage": circuit_decision.lineage(),
                    }
                    if provider_authority.data_mode == TARGET_DATA_MODE:
                        live_kwargs["fetch_fixtures"] = fetch_sportradar_fixture_rows
                        live_kwargs["ingest_fixtures"] = ingest_sportradar_fixture_rows
                        live_kwargs["fixture_provider_code"] = "SPORTRADAR_V3"
                    else:
                        live_kwargs["ingest_fixtures"] = (
                            ingest_api_tennis_source_a_fixtures_with_upcoming_status
                        )
                    if preissue_callback is not None:
                        live_kwargs["preissue_collect"] = preissue_callback
                    result = run_live_mvp(**live_kwargs)
                except (LivePilotApiTennisFailed, LivePilotSportradarFailed) as exc:
                    totals["failed_slates"] += 1
                    if isinstance(exc, LivePilotSportradarFailed):
                        primary_failure_kinds.append(getattr(exc, "failure_kind", None))
                    _log(
                        "SLATE_UNAVAILABLE "
                        f"date={slate_date.isoformat()} "
                        f"result_code={exc.result_code} error={exc}"
                    )
                    continue

                incomplete_empty = result.status == "LIVE_MVP_INCOMPLETE_EMPTY_SLATE"
                if incomplete_empty:
                    totals["failed_slates"] += 1
                else:
                    totals["slates"] += 1
                if result.status == "LIVE_MVP_PARTIAL_FIXTURE_INGEST":
                    totals["partial_fixture_slates"] = totals.get("partial_fixture_slates", 0) + 1
                totals["fixtures"] += result.fixture_count
                totals["targets"] += result.target_count
                totals["consensus"] += result.manager_consensus_count
                totals["pinnapi_requests"] += result.pinnapi_requests
                _log(
                    "FIXTURE_RECONCILIATION "
                    f"date={result.slate_date} "
                    f"seen={result.fixture_rows_seen} "
                    f"ingested={result.fixture_rows_ingested} "
                    f"rejected={result.fixture_rows_rejected} "
                    "reasons="
                    f"{_format_fixture_rejection_reasons(result.fixture_rejection_reasons)}"
                )
                unsupported_statuses = getattr(result, "fixture_unsupported_statuses", ())
                if unsupported_statuses:
                    _log(
                        "FIXTURE_UNSUPPORTED_STATUS "
                        f"date={result.slate_date} "
                        "values="
                        + ",".join(
                            f"{json.dumps(value)}={count}"
                            for value, count in unsupported_statuses
                        )
                    )
                if result.prediction_run_id is not None:
                    prediction_run_ids.append(result.prediction_run_id)
                    # Research-only contemporaneous capture. This is deliberately
                    # separate from Manager consensus and offered-odds spending;
                    # errors cannot suppress a live pick or result settlement.
                    if shadow_capture_enabled:
                        shadow_capture_attempted += 1
                        try:
                            shadow_report = observe_first_issued_runs(
                                dsn=args.dsn,
                                run_ids=(result.prediction_run_id,),
                                enabled=True,
                                log=_log,
                            )
                            if shadow_report is None:
                                raise ValueError("observer returned no report")
                            shadow_capture_records += int(
                                shadow_report["first_issued_future_targets"]
                            )
                            if shadow_report.get("target_reconciliation", {}).get("status") != "RECONCILED":
                                raise ValueError("observer target evidence incomplete")
                            shadow_capture_successful += 1
                        except Exception as exc:
                            shadow_capture_failed += 1
                            _log(
                                "TENNIS_FROZEN_SHADOW_CAPTURE_UNAVAILABLE "
                                f"reason={type(exc).__name__}"
                            )
                    reason_counts = _load_manager_reason_counts(
                        conn, result.prediction_run_id
                    )
                    if reason_counts:
                        _log(
                            "MANAGER_REASONS "
                            f"prediction_run_id={result.prediction_run_id} "
                            + " ".join(
                                f"{status}:{reason}={count}"
                                for status, reason, count in reason_counts
                            )
                        )
                _log(
                    "SLATE "
                    f"date={result.slate_date} status={result.status} "
                    f"fixtures={result.fixture_count} targets={result.target_count} "
                    f"consensus={result.manager_consensus_count} "
                    f"pinnapi_requests={result.pinnapi_requests}"
                )

            if provider_authority.data_mode == TARGET_DATA_MODE:
                _apply_primary_circuit_policy(
                    args.dsn,
                    configured_authority,
                    totals=totals,
                    failure_kinds=primary_failure_kinds,
                )

            if totals["slates"] == 0 and totals["failed_slates"]:
                if summary_sink is not None:
                    summary_sink({**totals, "prediction_run_ids": tuple(prediction_run_ids)})
                _log("LIVE_BATCH_FAILED_NO_SUCCESSFUL_SLATES")
                return 2

            market_as_of = datetime.now(timezone.utc)
            candidate_match_ids = load_price_scanner_candidate_match_ids(
                conn,
                horizon_start=args.start_date,
                horizon_days=args.days,
                as_of=market_as_of,
                source_systems=(
                    ("SPORTRADAR",)
                    if provider_authority.data_mode == TARGET_DATA_MODE
                    else ("API_TENNIS",)
                ),
            )
            totals["price_candidates"] = len(candidate_match_ids)
            _log(
                "PRICE_SLATE "
                f"candidates={len(candidate_match_ids)} "
                f"model_targets={totals['targets']}"
            )

            if (
                candidate_match_ids
                and pinnapi_key
                and provider_authority.odds_mode == LEGACY_ODDS_MODE
            ):
                if not board_cache:
                    try:
                        fetch_board_once(pinnapi_key)
                        totals["pinnapi_requests"] = 1
                    except TransportError as exc:
                        _log(f"SHARP_SLATE_UNAVAILABLE kind={exc.kind}")
                if board_cache:
                    board_received_at = board_cache["received_at"]
                    sharp = normalize_pinnapi_board_for_matches(
                        conn,
                        board_payload=board_cache["payload"],
                        received_at=board_received_at,
                        board_observation_id=board_observation_id,
                        candidate_match_ids=candidate_match_ids,
                        as_of=board_received_at,
                        log=_log,
                    )
                    market_as_of = max(market_as_of, board_received_at)
                    _log(
                        "SHARP_SLATE "
                        f"candidates={sharp.candidate_matches} "
                        f"board_events={sharp.board_events} "
                        f"resolved={sharp.resolved_events} "
                        f"normalized={sharp.normalized_events} "
                        f"rejected={sharp.rejected_events}"
                    )

            if candidate_match_ids:
                if provider_authority.odds_mode == LEGACY_ODDS_MODE:
                    if not legacy_odds_key:
                        _log("OFFERED_ODDS_UNAVAILABLE kind=MISSING_LEGACY_ODDS_KEY")
                    else:
                        try:
                            odds_received_at, odds_result = fetch_api_tennis_odds(
                                legacy_odds_key,
                                args.start_date,
                                args.start_date + timedelta(days=args.days - 1),
                            )
                            totals["offered_requests"] = 1
                            offered_odds_result = dict(odds_result)
                            offered = ingest_api_tennis_offered_odds(
                                conn,
                                odds_result=odds_result,
                                received_at=odds_received_at,
                                candidate_match_ids=candidate_match_ids,
                            )
                            totals["offered_quotes"] = offered.normalized_quotes
                            market_as_of = max(market_as_of, odds_received_at)
                            _log(
                                "OFFERED_ODDS "
                                f"provider=API_TENNIS "
                                f"candidates={offered.candidate_matches} "
                                f"events={offered.events_with_odds} "
                                f"quotes={offered.normalized_quotes} "
                                f"missing={offered.missing_events} "
                                f"bookmakers={offered.bookmaker_count}"
                            )
                        except TransportError as exc:
                            _log(f"OFFERED_ODDS_UNAVAILABLE kind={exc.kind}")
                elif provider_authority.odds_mode == TARGET_ODDS_MODE:
                    budget_policy = _oddspapi_budget_policy_from_env()
                    consensus_context = _load_manager_consensus_context(
                        conn, prediction_run_ids
                    )
                    if not consensus_context:
                        # Rule A: no Manager consensus means no qualification
                        # odds spend.
                        _log(
                            "ODDSPAPI_QUALIFICATION_SKIPPED "
                            "reason=ZERO_CONSENSUS requests=0"
                        )
                    else:
                        ledger_config = _oddspapi_ledger_config_from_env()
                        correlation_id = _new_acquisition_correlation_id(
                            args.start_date, prediction_run_ids)
                        _log("ODDSPAPI_ACQUISITION_BEGIN " + json.dumps({
                            "correlation_id": correlation_id,
                            "prediction_run_ids": sorted(set(prediction_run_ids)),
                            "consensus_match_ids": sorted({int(x["match_id"]) for x in consensus_context}),
                            "books": list(ODDSPAPI_PLAN_BOOKMAKERS),
                        }, separators=(",", ":"), sort_keys=True))
                        # Every billable attempt (retries included) in this cycle
                        # draws from one hard cap, so 429/5xx retries can never
                        # push a cycle past per_cycle_limit.
                        if cycle_attempt_cap is None:
                            cycle_attempt_cap = OddspapiAttemptCap(int(budget_policy.per_cycle_limit))
                        review_kwargs = (
                            {"before_attempt": pending_review_before_attempt}
                            if pending_review_before_attempt is not None else {}
                        )
                        def trace_attempt(fields):
                            _log("ODDSPAPI_ATTEMPT_EVIDENCE " + json.dumps(
                                fields, separators=(",", ":"), sort_keys=True))
                        discovery_ledger = OddspapiLedgerBinding(
                            conn=conn,
                            config=ledger_config,
                            request_purpose="DISCOVERY",
                            classification="PRODUCTION",
                            correlation_id=correlation_id,
                            attempt_cap=cycle_attempt_cap,
                            trace_sink=trace_attempt,
                            **review_kwargs,
                        )
                        qualification_ledger = OddspapiLedgerBinding(
                            conn=conn,
                            config=ledger_config,
                            request_purpose="QUALIFICATION",
                            classification="PRODUCTION",
                            correlation_id=correlation_id,
                            attempt_cap=cycle_attempt_cap,
                            trace_sink=trace_attempt,
                            **review_kwargs,
                        )
                        try:
                            now = market_as_of
                            discovery_received_at = now
                            discovery_rows: list[dict[str, Any]] = []
                            warm, cold = partition_cached_identities(
                                conn,
                                candidates=[
                                    (
                                        item["match_id"],
                                        item["sportradar_event_id"],
                                        item["scheduled_start"],
                                    )
                                    for item in consensus_context
                                ],
                                now=now,
                            )
                            tournament_ids: list[int] = [
                                ident.oddspapi_tournament_id for ident in warm.values()
                            ]
                            # Warm identities are trusted, so qualified board odds
                            # must still be usable even when discovery is skipped.
                            trusted_fixture_ids: list[str] = [
                                ident.oddspapi_event_id
                                for ident in warm.values()
                                if getattr(ident, "oddspapi_event_id", None)
                            ]
                            cold_context = [
                                item
                                for item in consensus_context
                                if item["match_id"] in cold
                            ]
                            discovery_performed = False
                            cold_cached = cold_rejected = 0
                            if cold_context:
                                window_start = datetime.combine(
                                    args.start_date,
                                    datetime.min.time(),
                                    tzinfo=timezone.utc,
                                )
                                window_end = window_start + timedelta(days=args.days)
                                discovery_received_at, discovery_rows = (
                                    fetch_oddspapi_tennis_fixtures(
                                        oddspapi_key,
                                        from_at=window_start,
                                        to_at=window_end,
                                        # Discover identity even when no sharp price exists.
                                        # Same single request; Manager qualification and caps unchanged.
                                        bookmakers=None,
                                        ledger=discovery_ledger,
                                    )
                                )
                                discovery_performed = True
                                totals["offered_requests"] += 1
                                identity_writer = (
                                    nullcontext(conn) if pending_review_owner is None
                                    else pending_review_owner.locked_writer()
                                )
                                with identity_writer as identity_conn:
                                    (
                                        discovered_tournaments,
                                        cold_cached,
                                        cold_rejected,
                                    ) = _resolve_cold_oddspapi_identities(
                                        identity_conn,
                                        discovery_rows=discovery_rows,
                                        cold_context=cold_context,
                                        # Identity cannot be known before the
                                        # discovery response arrives.
                                        now=discovery_received_at,
                                    )
                                tournament_ids.extend(discovered_tournaments)
                            _log(
                                "ODDSPAPI_IDENTITY_CACHE "
                                f"warm={len(warm)} cold={len(cold)} "
                                f"cold_discovered={cold_cached} "
                                f"cold_rejected={cold_rejected}"
                            )

                            plan, deferred_tournaments = bounded_qualification_plan(
                                tournament_ids=tournament_ids,
                                books=ODDSPAPI_PLAN_BOOKMAKERS,
                                discovery_book=ODDSPAPI_SHARP_BOOKMAKER,
                                policy=budget_policy,
                                discovery_performed=discovery_performed,
                                slot=now,
                            )
                            enforce_oddspapi_budget(plan, policy=budget_policy)
                            _log("ODDSPAPI_ACQUISITION_PLAN " + json.dumps({
                                "correlation_id": correlation_id,
                                "scheduled_tournament_ids": list(plan.tournament_ids),
                                "deferred_tournament_ids": list(deferred_tournaments),
                                "planned_requests": plan.total_requests,
                                "discovery_performed": discovery_performed,
                            }, separators=(",", ":"), sort_keys=True))
                            if deferred_tournaments:
                                _log(
                                    "ODDSPAPI_QUALIFICATION_DEFERRED "
                                    f"reason=BOUNDED_BUDGET tournaments={len(deferred_tournaments)} "
                                    f"tournament_ids={','.join(map(str, deferred_tournaments))} "
                                    f"scheduled={len(plan.tournament_ids)}"
                                )
                            if preissue_callback is not None and plan.odds_requests > cycle_attempt_cap.remaining:
                                raise OddspapiBudgetError("shared attempt allowance insufficient after preissue collection")
                            # Extra requests allowed for 404 individual retries stay
                            # inside the same per-cycle OddsPapi cap.
                            fallback_budget = max(
                                0, min(int(budget_policy.per_cycle_limit) - int(plan.total_requests),
                                       cycle_attempt_cap.remaining - int(plan.odds_requests))
                            )
                            fallback_stats: dict[str, int] = {}

                            odds_received_at = discovery_received_at
                            odds_rows: list[dict[str, Any]] = []
                            odds_request_metadata: dict[str, Any] = {}
                            if plan.tournament_ids:
                                (
                                    odds_received_at,
                                    board_rows,
                                    odds_requests,
                                ) = fetch_oddspapi_tennis_odds_for_books(
                                    oddspapi_key,
                                    tournament_ids=plan.tournament_ids,
                                    bookmakers=ODDSPAPI_PLAN_BOOKMAKERS,
                                    ledger=qualification_ledger,
                                    fallback_budget=fallback_budget,
                                    fallback_stats=fallback_stats,
                                    metadata_out=odds_request_metadata,
                                )
                                totals["offered_requests"] += odds_requests
                                if fallback_stats.get("batch_404") or fallback_stats.get(
                                    "fallback_requests"
                                ):
                                    _log(
                                        "ODDSPAPI_FALLBACK "
                                        + " ".join(
                                            f"{key}={value}"
                                            for key, value in sorted(fallback_stats.items())
                                        )
                                    )
                                odds_rows = merge_oddspapi_odds_books(
                                    discovery_rows,
                                    board_rows,
                                    trusted_fixture_ids=trusted_fixture_ids,
                                    requested_bookmakers=odds_request_metadata.get(
                                        "requested_bookmakers"
                                    ),
                                    successful_requests=odds_request_metadata.get(
                                        "successful_requests"
                                    ),
                                )

                            ingest_kwargs = dict(
                                payload_rows=odds_rows,
                                received_at=odds_received_at,
                                candidate_match_ids=candidate_match_ids,
                                # Preserve the normal identity window.
                                max_start_delta_minutes=(
                                    ODDSPAPI_DISCOVERY_MAX_START_DELTA_MINUTES
                                    if provider_authority.data_mode == LEGACY_DATA_MODE
                                    else None
                                ),
                            )
                            omission_holds = warm_fixture_omission_holds(
                                warm=warm, merged_rows=odds_rows,
                                request_metadata=odds_request_metadata,
                                received_at=odds_received_at,
                            )
                            if omission_holds:
                                ingest_kwargs["warm_omission_holds"] = omission_holds
                            if pending_review_owner is None:
                                oddspapi = ingest_oddspapi_tennis_odds(conn, **ingest_kwargs)
                            else:
                                # Warm-cache no-request cycles have no owner
                                # token: never manufacture one to write odds.
                                if not pending_review_owner.tokens:
                                    raise RuntimeError("review ingestion requires prior acquisition")
                                oddspapi = pending_review_owner.persist_held_observations(
                                    **ingest_kwargs,
                                    response_id=new_oddspapi_response_id(received_at=odds_received_at),
                                )
                            if omission_holds:
                                _log("ODDSPAPI_WARM_OMISSION_HOLDS "
                                     f"derived={len(omission_holds)} "
                                     f"persisted={oddspapi.warm_omission_holds}")
                            totals["offered_quotes"] = oddspapi.normalized_quotes
                            totals["oddspapi_events"] = oddspapi.provider_events_seen
                            totals["oddspapi_exact"] = (
                                oddspapi.exact_events + oddspapi.existing_events
                            )
                            totals["oddspapi_ambiguous"] = oddspapi.ambiguous_events
                            totals["oddspapi_conflict"] = oddspapi.conflict_events
                            market_as_of = max(market_as_of, odds_received_at)
                            _log(
                                "OFFERED_ODDS "
                                f"provider=ODDSPAPI_TENNIS "
                                f"requests={totals['offered_requests']} "
                                f"planned={plan.total_requests} "
                                f"consensus_matches={len(consensus_context)} "
                                f"tournaments={len(plan.tournament_ids)} "
                                f"events={oddspapi.provider_events_seen} "
                                f"exact={oddspapi.exact_events} "
                                f"existing={oddspapi.existing_events} "
                                f"unmatched={oddspapi.unmatched_events} "
                                f"ambiguous={oddspapi.ambiguous_events} "
                                f"conflict={oddspapi.conflict_events} "
                                f"quotes={oddspapi.normalized_quotes} "
                                f"unknown_bookmaker={oddspapi.unknown_bookmaker_groups} "
                                f"unknown_participant={oddspapi.unknown_participant_groups} "
                                f"correlation_id={correlation_id}"
                            )
                        except (OddspapiBudgetError, OddspapiBudgetExceeded) as exc:
                            # Fail closed: no OddsPapi quotes, so no sharp
                            # reference and therefore zero bets this cycle.
                            _log(f"ODDSPAPI_BUDGET_BLOCKED {exc}")
                        except TransportError as exc:
                            failure = classify_provider_failure(exc.kind)
                            _log(
                                "OFFERED_ODDS_UNAVAILABLE "
                                f"provider=ODDSPAPI_TENNIS kind={exc.kind} "
                                f"class={failure.label}"
                                + (f" restriction={exc.category}" if exc.category else "")
                            )
                        except Exception as exc:  # noqa: BLE001 - fail closed, keep cycle
                            # Any other OddsPapi failure (DB integrity, parsing,
                            # ledger write) leaves no trusted quotes, so zero bets;
                            # Market, Type B and CLV close evidence still run.
                            _log(
                                "OFFERED_ODDS_UNAVAILABLE "
                                "provider=ODDSPAPI_TENNIS kind=IMPLEMENTATION "
                                f"class={type(exc).__name__}"
                            )


            policy = None
            if (prediction_run_ids or candidate_match_ids) and pending_review_before_attempt is None:
                policy = ensure_market_policy_version_v2(conn)
                market_as_of = max(market_as_of, datetime.now(timezone.utc))

            if pending_review_before_attempt is not None:
                _log("PENDING_REVIEW_COMMERCIAL_STAGES_SKIPPED")
            if prediction_run_ids and policy is not None and pending_review_before_attempt is None:
                for prediction_run_id in prediction_run_ids:
                    outcome = evaluate_and_persist_market_slate(
                        conn,
                        prediction_run_id=prediction_run_id,
                        market_policy_version_id=policy.market_policy_version_id,
                        decision_as_of=market_as_of,
                        market_execution_now=market_as_of,
                        sharp_reference=_SHARP,
                        use_database_clock=True,
                    )
                    totals["bets"] += outcome.qualified_bet_count
                    _log(
                        "MARKET "
                        f"prediction_run_id={prediction_run_id} "
                        f"status={outcome.status} "
                        f"decisions={outcome.new_decision_count} "
                        f"bets={outcome.qualified_bet_count}"
                    )
                    market_reason_counts = _load_market_reason_counts(
                        conn, prediction_run_id
                    )
                    if market_reason_counts:
                        _log(
                            "MARKET_REASONS "
                            f"prediction_run_id={prediction_run_id} "
                            + " ".join(
                                f"{signal}:{status}:{reason}={count}"
                                for signal, status, reason, count in market_reason_counts
                            )
                        )
                    if (
                        provider_authority.odds_mode == LEGACY_ODDS_MODE
                        and any(
                            reason == "MISSING_MARKET"
                            for _signal, _status, reason, _count in market_reason_counts
                        )
                    ):
                        for (
                            match_id,
                            selected_side,
                            api_event_id,
                            provider_event_present,
                            offered_rows,
                            fresh_selected_rows,
                            latest_offered_at,
                        ) in _load_missing_market_diagnostics(
                            conn,
                            prediction_run_id,
                            decision_as_of=market_as_of,
                            odds_ttl_minutes=policy.odds_max_staleness_minutes,
                            odds_result=offered_odds_result,
                        ):
                            _log(
                                "OFFERED_MARKET_GAP "
                                f"prediction_run_id={prediction_run_id} "
                                f"match_id={match_id} selected_side={selected_side} "
                                f"api_event_id={api_event_id or '-'} "
                                f"provider_event_present={int(provider_event_present)} "
                                f"offered_rows={offered_rows} "
                                f"fresh_selected_rows={fresh_selected_rows} "
                                f"latest_offered_at={latest_offered_at.isoformat() if latest_offered_at else '-'}"
                            )

            if candidate_match_ids and policy is not None and pending_review_before_attempt is None:
                type_b_signals = scan_type_b_value_signals(
                    conn,
                    match_ids=candidate_match_ids,
                    policy=policy,
                    decision_as_of=market_as_of,
                    sharp_reference=_SHARP,
                )
                totals["type_b_value_signals"] = len(type_b_signals)
                for signal in type_b_signals:
                    _log(
                        "TYPE_B_VALUE "
                        f"match_id={signal.match_id} "
                        f"side={signal.selection_side} "
                        f"bookmaker={signal.bookmaker_code} "
                        f"price={signal.offered_price} "
                        f"sharp_fair_odds={signal.sharp_fair_odds} "
                        f"edge={signal.edge_pct} "
                        f"threshold={signal.threshold} "
                        f"min_price={signal.min_acceptable_odds}"
                    )
                _log(
                    "TYPE_B_VALUE_SUMMARY "
                    f"candidates={len(candidate_match_ids)} "
                    f"signals={len(type_b_signals)}"
                )

                ledger = persist_type_b_scan(
                    conn,
                    signals=type_b_signals,
                    candidate_match_ids=candidate_match_ids,
                    market_policy_version_id=policy.market_policy_version_id,
                    horizon_start=args.start_date,
                    horizon_end=args.start_date + timedelta(days=args.days - 1),
                    decision_as_of=market_as_of,
                    sharp_reference=_SHARP,
                )
                _log(
                    "TYPE_B_LEDGER "
                    f"scan_run_id={ledger.scan_run_id} "
                    f"inserted={ledger.inserted_signal_count} "
                    f"persisted={ledger.persisted_signal_count}"
                )

                zero_days = consecutive_zero_signal_days(
                    conn,
                    through_day=market_as_of.date(),
                    required_days=7,
                )
                if zero_days >= 7:
                    _log(
                        "VOLUME_ALERT "
                        "signal=TYPE_B_PRICE_DISPERSION "
                        f"consecutive_zero_days={zero_days}"
                    )

            clv_activation = activation_from_env()
            if clv_activation is None:
                _log("CLV_CAPTURE_DISABLED activation_env_unset=1")
            else:
                close_outcome = finalize_closing_evidence(
                    conn,
                    activation_at=clv_activation,
                    captured_at=datetime.now(timezone.utc),
                    sharp_reference=_SHARP,
                )
                totals["close_finalized"] = close_outcome.finalized_count
                totals["clv_calculated"] = close_outcome.clv_created_count
                _log(
                    "CLV_CLOSE "
                    f"activation_at={close_outcome.activation_at.isoformat()} "
                    f"eligible={close_outcome.eligible_count} "
                    f"finalized={close_outcome.finalized_count} "
                    f"complete={close_outcome.complete_count} "
                    f"partial={close_outcome.partial_count} "
                    f"missing={close_outcome.missing_count} "
                    f"clv_created={close_outcome.clv_created_count} "
                    f"clv_unavailable={close_outcome.clv_unavailable_count}"
                )
    except PublicationHalted:
        # The market transaction has rolled back. Forecasts and earlier
        # committed observations remain evidence. Do not resume the remaining
        # commercial stages or turn an intentional hold into a runner crash.
        totals["publication_halted"] = 1
        _log("LIVE_BATCH_PUBLICATION_HALTED remaining_commercial_stages=SKIPPED")
    except LiveMvpError as exc:
        _log(f"{exc.result_code}: {exc}")
        if summary_sink is not None:
            summary_sink({**totals, "prediction_run_ids": tuple(prediction_run_ids)})
        return 2
    except MissingCredentialError as exc:
        _log(f"BLOCKED_MISSING_CREDENTIAL: {exc}")
        if summary_sink is not None:
            summary_sink({**totals, "prediction_run_ids": tuple(prediction_run_ids)})
        return 2
    except Exception as exc:  # noqa: BLE001 - fail closed and surface one concise error
        _log(f"IMPLEMENTATION_FAILED: {type(exc).__name__}: {exc}")
        if summary_sink is not None:
            summary_sink({**totals, "prediction_run_ids": tuple(prediction_run_ids)})
        return 2

    if summary_sink is not None:
        summary_sink({**totals, "prediction_run_ids": tuple(prediction_run_ids)})
    # One privacy-safe liveness line even if disabled or no new runs were
    # produced. The log is NOT evidence that future records were archived.
    _log(capture_heartbeat(
        enabled=shadow_capture_enabled,
        attempted=shadow_capture_attempted,
        successful=shadow_capture_successful,
        records=shadow_capture_records,
        failed=shadow_capture_failed,
    ))
    _log(
        ("LIVE_BATCH_HALTED " if totals.get("publication_halted") else "LIVE_BATCH_SUCCESS ")
        + " ".join(f"{key}={value}" for key, value in totals.items())
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
