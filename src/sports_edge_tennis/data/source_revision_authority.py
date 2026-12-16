"""Authoritative ordering and admission for corrected match statistics.

The historical ledger (``match_stat_observations``) is append-only. A later
receipt must therefore be judged against the *receipt* that produced the
currently authoritative pair, not against whichever row happens to have the
largest commit clock. This module owns that decision.

Properties implemented here:

* ordering is by the source-backed revision (when supplied) and then by the
  receipt's own ``source_observed_at`` / ``as_of`` clocks;
* an A -> B -> A sequence is a genuine restoration and is accepted as a new
  revision when its receipt is newer than the accepted receipt;
* a delayed copy of an older receipt is inert, even when its content differs
  from the currently accepted bundle;
* a differing duplicate at the same authoritative revision is quarantined
  instead of overwriting the accepted pair;
* both players' rows are written in one transaction, and only then does the
  revision ledger and the shared invalidation generation advance;
* match completion, complete point totals and the ordered player identity are
  checked before anything is written;
* all state lives in PostgreSQL, so a restart or an identical replay resolves
  to the same authoritative revision.

Schema is owner-provisioned by migration; runtime only verifies.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

import psycopg

from sports_edge_tennis.data.contracts import MatchStatLine


class OrderBasis(StrEnum):
    """What makes one receipt authoritative over another."""

    SOURCE_REVISION = "SOURCE_REVISION"
    SOURCE_EFFECTIVE_TIME = "SOURCE_EFFECTIVE_TIME"
    LOCAL_RECEIPT = "LOCAL_RECEIPT"


class AdmissionClassification(StrEnum):
    INITIAL_ACCEPTANCE = "INITIAL_ACCEPTANCE"
    ACCEPTED_CORRECTION = "ACCEPTED_CORRECTION"
    ACCEPTED_RESTORATION = "ACCEPTED_RESTORATION"
    REDUNDANT_RECEIPT = "REDUNDANT_RECEIPT"
    IDENTICAL_DUPLICATE = "IDENTICAL_DUPLICATE"
    DELAYED_DUPLICATE = "DELAYED_DUPLICATE"
    DELAYED_CONFLICT_QUARANTINED = "DELAYED_CONFLICT_QUARANTINED"
    CONFLICT_QUARANTINED = "CONFLICT_QUARANTINED"
    UNRESOLVED_ORDER_QUARANTINED = "UNRESOLVED_ORDER_QUARANTINED"
    REJECTED_NOT_COMPLETED = "REJECTED_NOT_COMPLETED"
    REJECTED_INCOMPLETE_STATS = "REJECTED_INCOMPLETE_STATS"
    REJECTED_IDENTITY_ORDER = "REJECTED_IDENTITY_ORDER"
    REJECTED_NO_VERSION = "REJECTED_NO_VERSION"


ACCEPTED_CLASSIFICATIONS = frozenset({
    AdmissionClassification.INITIAL_ACCEPTANCE,
    AdmissionClassification.ACCEPTED_CORRECTION,
    AdmissionClassification.ACCEPTED_RESTORATION,
})

DUPLICATE_CLASSIFICATIONS = frozenset({
    AdmissionClassification.REDUNDANT_RECEIPT,
    AdmissionClassification.IDENTICAL_DUPLICATE,
    AdmissionClassification.DELAYED_DUPLICATE,
})

QUARANTINE_CLASSIFICATIONS = frozenset({
    AdmissionClassification.CONFLICT_QUARANTINED,
    AdmissionClassification.DELAYED_CONFLICT_QUARANTINED,
    AdmissionClassification.UNRESOLVED_ORDER_QUARANTINED,
})

INVALIDATION_POPULATIONS = ("HISTORY", "AGENT2_CACHE", "SHARED_POPULATION")

_STAT_FIELDS = (
    "first_serves_in",
    "first_serve_points_won",
    "second_serve_points_won",
    "service_points_played",
    "return_points_won",
    "aces",
    "double_faults",
    "break_points_saved",
    "break_points_faced",
)


@dataclass(frozen=True)
class StatBundle:
    """One receipt covering both ordered players of a completed match."""

    match_id: int
    player_1_id: int
    player_2_id: int
    player_1: MatchStatLine
    player_2: MatchStatLine
    source_system: str
    source_record_id: str
    source_observed_at: datetime
    as_of: datetime
    source_revision: int | None = None
    order_basis: OrderBasis = OrderBasis.LOCAL_RECEIPT
    ingest_run_id: int | None = None
    # Optional provider-native record identities for the two persisted rows. The
    # authority ledger keeps its own revision storage id; these only preserve the
    # original per-player source identity in the append-only observations.
    observation_record_ids: tuple[str, str] | None = None


@dataclass(frozen=True)
class AdmissionResult:
    classification: AdmissionClassification
    accepted_revision: int
    inserted_rows: int = 0
    quarantine_id: int | None = None
    generations: dict[str, int] = field(default_factory=dict)
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def accepted(self) -> bool:
        return self.classification in ACCEPTED_CLASSIFICATIONS


@dataclass(frozen=True)
class RevisionState:
    accepted_revision: int
    source_revision: int | None
    order_basis: OrderBasis
    receipt_observed_at: datetime
    receipt_as_of: datetime
    bundle_digest: str
    player_1_id: int
    player_2_id: int


REQUIRED_TABLES = (
    "source_stat_receipt_state",
    "source_stat_receipt_history",
    "source_stat_conflict_quarantine",
    "source_stat_contest",
    "reference_invalidation_generation",
)


def ensure_source_integrity_tables(conn: psycopg.Connection) -> None:
    """Verify the owner-provisioned schema; never issue runtime DDL."""
    missing = [
        name for name in REQUIRED_TABLES
        if conn.execute(
            "SELECT to_regclass('public.' || %s)", (name,)
        ).fetchone()[0] is None
    ]
    if missing:
        raise RuntimeError(
            "migration 0030 (source_stat_authority) is not applied; runtime DDL "
            "is forbidden: missing " + ", ".join(missing)
        )
    registered = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM input_generation_revisions "
        "WHERE relation_name = 'source_stat_receipt_history')"
    ).fetchone()[0]
    if not registered:
        raise RuntimeError(
            "migration 0030 input-generation registration is missing; "
            "runtime schema repair is forbidden"
        )


def _line_payload(line: MatchStatLine) -> dict[str, int | None]:
    return {name: getattr(line, name) for name in _STAT_FIELDS}


def bundle_digest(bundle: StatBundle) -> str:
    payload = {
        "match_id": bundle.match_id,
        "source_system": bundle.source_system,
        "source_record_id": bundle.source_record_id,
        "ordered_players": [
            {"slot": 1, "player_id": bundle.player_1_id,
             "line": _line_payload(bundle.player_1)},
            {"slot": 2, "player_id": bundle.player_2_id,
             "line": _line_payload(bundle.player_2)},
        ],
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def player_line_digest(
    bundle: StatBundle, *, slot: int, line: MatchStatLine
) -> str:
    payload = {
        "match_id": bundle.match_id,
        "source_system": bundle.source_system,
        "source_record_id": bundle.source_record_id,
        "slot": slot,
        "player_id": bundle.player_1_id if slot == 1 else bundle.player_2_id,
        "line": _line_payload(line),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def incomplete_line_reason(line: MatchStatLine) -> str | None:
    required = (
        "first_serve_points_won",
        "second_serve_points_won",
        "service_points_played",
        "return_points_won",
    )
    for name in required:
        if getattr(line, name) is None:
            return f"MISSING_{name.upper()}"
    if any(getattr(line, name) is not None and getattr(line, name) < 0 for name in _STAT_FIELDS):
        return "NEGATIVE_STAT_VALUE"
    if line.service_points_played <= 0:
        return "NO_SERVICE_POINTS"
    if (line.first_serve_points_won + line.second_serve_points_won
            > line.service_points_played):
        return "WON_EXCEEDS_PLAYED"
    if line.return_points_won < 0:
        return "NEGATIVE_RETURN_POINTS"
    return None


def compare_authority(bundle: StatBundle, state: RevisionState) -> int | None:
    """Compare only like authoritative clocks; receipt clocks never break ties."""
    if bundle.order_basis != state.order_basis:
        return None
    if bundle.order_basis == OrderBasis.SOURCE_REVISION:
        if bundle.source_revision is None or state.source_revision is None:
            return None
        left, right = bundle.source_revision, state.source_revision
    elif bundle.order_basis == OrderBasis.SOURCE_EFFECTIVE_TIME:
        left, right = bundle.source_observed_at, state.receipt_observed_at
    else:
        return None
    return (left > right) - (left < right)


def load_revision_state(
    conn: psycopg.Connection,
    *,
    match_id: int,
    source_system: str,
    source_record_id: str,
) -> RevisionState | None:
    row = conn.execute(
        """
        SELECT accepted_revision, source_revision, order_basis, receipt_observed_at,
               receipt_as_of, bundle_digest, player_1_id, player_2_id
        FROM source_stat_receipt_state
        WHERE match_id = %s AND source_system = %s AND source_record_id = %s
        """,
        (match_id, source_system, source_record_id),
    ).fetchone()
    if row is None:
        return None
    return RevisionState(
        accepted_revision=int(row[0]),
        source_revision=int(row[1]) if row[1] is not None else None,
        order_basis=OrderBasis(row[2]),
        receipt_observed_at=row[3],
        receipt_as_of=row[4],
        bundle_digest=row[5],
        player_1_id=int(row[6]),
        player_2_id=int(row[7]),
    )


def _prior_digests(
    conn: psycopg.Connection,
    *,
    match_id: int,
    source_system: str,
    source_record_id: str,
) -> set[str]:
    rows = conn.execute(
        """
        SELECT DISTINCT bundle_digest
        FROM source_stat_receipt_history
        WHERE match_id = %s AND source_system = %s
          AND source_record_id = %s AND accepted
        """,
        (match_id, source_system, source_record_id),
    ).fetchall()
    return {row[0] for row in rows}


def _known_authoritative_receipt(conn: psycopg.Connection, bundle: StatBundle, digest: str) -> bool:
    # SOURCE_REVISION and SOURCE_EFFECTIVE_TIME use different immutable locators.
    # Never infer a revision match from a digest accepted at a different revision.
    if bundle.order_basis == OrderBasis.SOURCE_REVISION:
        predicate, value = "source_revision = %s", bundle.source_revision
    elif bundle.order_basis == OrderBasis.SOURCE_EFFECTIVE_TIME:
        predicate, value = "receipt_observed_at = %s", bundle.source_observed_at
    else:
        return False
    return bool(conn.execute(
        "SELECT EXISTS (SELECT 1 FROM source_stat_receipt_history "
        "WHERE match_id=%s AND source_system=%s AND source_record_id=%s "
        "AND accepted AND bundle_digest=%s AND detail->>'order_basis'=%s AND " + predicate + ")",
        (bundle.match_id, bundle.source_system, bundle.source_record_id, digest,
         bundle.order_basis.value, value),
    ).fetchone()[0])


def _bump_generations(conn: psycopg.Connection, populations: tuple[str, ...]) -> dict[str, int]:
    result: dict[str, int] = {}
    for population in populations:
        row = conn.execute(
            """
            INSERT INTO reference_invalidation_generation (population, generation)
            VALUES (%s, 1)
            ON CONFLICT (population) DO UPDATE
                SET generation = reference_invalidation_generation.generation + 1,
                    updated_at = CURRENT_TIMESTAMP
            RETURNING generation
            """,
            (population,),
        ).fetchone()
        result[population] = int(row[0])
    return result


def _record_history(
    conn: psycopg.Connection,
    *,
    bundle: StatBundle,
    digest: str,
    revision: int,
    accepted: bool,
    classification: AdmissionClassification,
    detail: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO source_stat_receipt_history (
            match_id, source_system, source_record_id, revision, source_revision,
            receipt_observed_at, receipt_as_of, bundle_digest, accepted,
            classification, detail
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            bundle.match_id, bundle.source_system, bundle.source_record_id,
            revision, bundle.source_revision, bundle.source_observed_at,
            bundle.as_of, digest, accepted, classification.value,
            json.dumps(detail or {}, sort_keys=True, default=str),
        ),
    )


def revision_stat_record_id(bundle: StatBundle, revision: int) -> str:
    """Storage identity, distinct from the original provider record ID in the ledger."""
    if revision < 1:
        raise ValueError("accepted revision must be positive")
    identity = json.dumps([bundle.match_id, bundle.source_system,
                           bundle.source_record_id, revision], separators=(",", ":"))
    return "authority-v1:" + hashlib.sha256(identity.encode()).hexdigest()


def _persist_pair(conn: psycopg.Connection, bundle: StatBundle, admitted_at: datetime, revision: int) -> tuple[int, int]:
    stat_ids = []
    storage_id = revision_stat_record_id(bundle, revision)
    for slot, player_id, line in (
        (1, bundle.player_1_id, bundle.player_1),
        (2, bundle.player_2_id, bundle.player_2),
    ):
        row_record_id = (
            bundle.observation_record_ids[slot - 1]
            if bundle.observation_record_ids is not None
            else storage_id
        )
        row = conn.execute(
            """
            INSERT INTO match_stat_observations (
                match_id, player_id, source_system, source_record_id,
                source_record_hash, observation_kind,
                first_serves_in, first_serve_points_won, second_serve_points_won,
                service_points_played, return_points_won, aces, double_faults,
                break_points_saved, break_points_faced, source_observed_at, as_of,
                ingest_run_id
            ) VALUES (
                %s, %s, %s, %s, %s, 'RAW_SOURCE',
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            ) RETURNING match_stat_observation_id
            """,
            (
                bundle.match_id, player_id, bundle.source_system,
                row_record_id,
                player_line_digest(bundle, slot=slot, line=line),
                line.first_serves_in, line.first_serve_points_won,
                line.second_serve_points_won, line.service_points_played,
                line.return_points_won, line.aces, line.double_faults,
                line.break_points_saved, line.break_points_faced,
                bundle.source_observed_at, max(bundle.as_of, admitted_at), bundle.ingest_run_id,
            ),
        ).fetchone()
        stat_ids.append(int(row[0]))
    return tuple(stat_ids)


def _latest_version_pair(
    conn: psycopg.Connection, match_id: int, cutoff: datetime
) -> tuple[int, int, str] | None:
    row = conn.execute(
        """
        SELECT player_1_id, player_2_id, match_status::text
        FROM match_versions
        WHERE match_id = %s AND as_of <= %s AND source_observed_at <= %s
        ORDER BY as_of DESC, match_version_id DESC
        LIMIT 1
        """,
        (match_id, cutoff, cutoff),
    ).fetchone()
    if row is None:
        return None
    return int(row[0]), int(row[1]), row[2]


def admit_completed_stat_bundle(
    conn: psycopg.Connection, bundle: StatBundle
) -> AdmissionResult:
    """Decide and (when accepted) atomically persist a corrected stat pair."""
    if any(t.tzinfo is None or t.utcoffset() is None for t in (bundle.as_of, bundle.source_observed_at)):
        raise ValueError("receipt timestamps must be timezone-aware")
    if bundle.as_of < bundle.source_observed_at:
        raise ValueError("receipt knowledge cannot precede observation")
    with conn.transaction():
        if conn.execute("SHOW transaction_isolation").fetchone()[0] != "read committed":
            raise RuntimeError("Authority admission requires READ COMMITTED")
        # Serialize all writer admissions for a canonical match, including first receipt.
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('source-stat-authority:' || %s::text, 0))", (bundle.match_id,))
        return _admit_locked(conn, bundle)


def _admit_locked(conn: psycopg.Connection, bundle: StatBundle) -> AdmissionResult:
    version = _latest_version_pair(conn, bundle.match_id, bundle.as_of)
    if version is None:
        return AdmissionResult(
            classification=AdmissionClassification.REJECTED_NO_VERSION,
            accepted_revision=0,
            detail={"reason": "MATCH_VERSION_ABSENT"},
        )
    expected_p1, expected_p2, match_status = version
    if match_status != "COMPLETED":
        return AdmissionResult(
            classification=AdmissionClassification.REJECTED_NOT_COMPLETED,
            accepted_revision=0,
            detail={"reason": "MATCH_NOT_COMPLETED", "match_status": match_status},
        )
    if (bundle.player_1_id, bundle.player_2_id) != (expected_p1, expected_p2):
        return AdmissionResult(
            classification=AdmissionClassification.REJECTED_IDENTITY_ORDER,
            accepted_revision=0,
            detail={
                "reason": "PLAYER_IDENTITY_ORDER_MISMATCH",
                "expected": [expected_p1, expected_p2],
                "incoming": [bundle.player_1_id, bundle.player_2_id],
            },
        )
    for slot, line in ((1, bundle.player_1), (2, bundle.player_2)):
        reason = incomplete_line_reason(line)
        if reason is not None:
            return AdmissionResult(
                classification=AdmissionClassification.REJECTED_INCOMPLETE_STATS,
                accepted_revision=0,
                detail={"reason": reason, "slot": slot},
            )

    if (bundle.player_1.return_points_won > bundle.player_2.service_points_played
        or bundle.player_2.return_points_won > bundle.player_1.service_points_played):
        return AdmissionResult(AdmissionClassification.REJECTED_INCOMPLETE_STATS, 0,
                               detail={"reason": "RETURN_WON_EXCEEDS_OPPONENT_SERVICE_POINTS"})
    digest = bundle_digest(bundle)
    state = load_revision_state(
        conn,
        match_id=bundle.match_id,
        source_system=bundle.source_system,
        source_record_id=bundle.source_record_id,
    )

    if state is None:
        # Do not silently initialize over pre-existing history. No provider
        # revision/order can be inferred from legacy row timestamps. Rows written
        # by this authority carry a revision-scoped storage identity; anything
        # else for the match is an unverified legacy baseline.
        legacy = conn.execute(
            "SELECT EXISTS (SELECT 1 FROM match_stat_observations "
            "WHERE match_id=%s AND source_system=%s AND observation_kind='RAW_SOURCE' "
            "AND source_record_id NOT LIKE %s)",
            (bundle.match_id, bundle.source_system, "authority-v1:%"),
        ).fetchone()[0]
        if legacy or (bundle.order_basis == OrderBasis.SOURCE_REVISION and bundle.source_revision is None):
            return _quarantine(conn, bundle, digest,
                RevisionState(0, None, OrderBasis.LOCAL_RECEIPT, bundle.source_observed_at,
                              bundle.as_of, "UNVERIFIED_LEGACY", bundle.player_1_id, bundle.player_2_id),
                classification=AdmissionClassification.UNRESOLVED_ORDER_QUARANTINED,
                reason="LEGACY_BASELINE_OR_AUTHORITY_UNVERIFIED")
        return _accept(conn, bundle, digest, classification=AdmissionClassification.INITIAL_ACCEPTANCE, revision=1)

    relation = compare_authority(bundle, state)
    if relation is None:
        if digest == state.bundle_digest:
            return AdmissionResult(AdmissionClassification.IDENTICAL_DUPLICATE, state.accepted_revision)
        return _quarantine(conn, bundle, digest, state,
            classification=AdmissionClassification.UNRESOLVED_ORDER_QUARANTINED,
            reason="SOURCE_ORDER_UNKNOWN_OR_INCOMPARABLE")
    if relation == 0:
        if digest == state.bundle_digest:
            return AdmissionResult(AdmissionClassification.IDENTICAL_DUPLICATE, state.accepted_revision)
        return _quarantine(conn, bundle, digest, state,
            classification=AdmissionClassification.CONFLICT_QUARANTINED,
            reason="SAME_AUTHORITY_DIFFERENT_CONTENT")
    if relation < 0:
        if _known_authoritative_receipt(conn, bundle, digest):
            return AdmissionResult(AdmissionClassification.DELAYED_DUPLICATE, state.accepted_revision)
        return _quarantine(conn, bundle, digest, state,
            classification=AdmissionClassification.DELAYED_CONFLICT_QUARANTINED,
            reason="OLDER_AUTHORITY_UNRECOGNIZED_CONTENT")
    if digest == state.bundle_digest:
        # A strictly newer authoritative receipt confirms identical content;
        # advance the watermark and resolve a contest without duplicate stats.
        return _accept(conn, bundle, digest, classification=AdmissionClassification.REDUNDANT_RECEIPT,
                       revision=state.accepted_revision + 1, persist_pair=False)
    prior = _prior_digests(
        conn, match_id=bundle.match_id,
        source_system=bundle.source_system,
        source_record_id=bundle.source_record_id,
    )
    classification = (
        AdmissionClassification.ACCEPTED_RESTORATION
        if digest in prior
        else AdmissionClassification.ACCEPTED_CORRECTION
    )
    return _accept(
        conn, bundle, digest,
        classification=classification,
        revision=state.accepted_revision + 1,
    )


def _accept(
    conn: psycopg.Connection,
    bundle: StatBundle,
    digest: str,
    *,
    classification: AdmissionClassification,
    revision: int,
    persist_pair: bool = True,
) -> AdmissionResult:
    with conn.transaction():
        stat_ids = ()
        if persist_pair:
            stat_ids = _persist_pair(conn, bundle, conn.execute("SELECT clock_timestamp()").fetchone()[0], revision)
        state = conn.execute(
            """
            INSERT INTO source_stat_receipt_state (
                match_id, source_system, source_record_id, accepted_revision,
                source_revision, order_basis, receipt_observed_at, receipt_as_of,
                bundle_digest, player_1_id, player_2_id
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (match_id, source_system, source_record_id) DO UPDATE
                SET accepted_revision = EXCLUDED.accepted_revision,
                    source_revision = EXCLUDED.source_revision,
                    order_basis = EXCLUDED.order_basis,
                    receipt_observed_at = EXCLUDED.receipt_observed_at,
                    receipt_as_of = EXCLUDED.receipt_as_of,
                    bundle_digest = EXCLUDED.bundle_digest,
                    player_1_id = EXCLUDED.player_1_id,
                    player_2_id = EXCLUDED.player_2_id,
                    accepted_at = CURRENT_TIMESTAMP
            RETURNING accepted_revision
            """,
            (
                bundle.match_id, bundle.source_system, bundle.source_record_id,
                revision, bundle.source_revision, bundle.order_basis.value, bundle.source_observed_at,
                bundle.as_of, digest, bundle.player_1_id, bundle.player_2_id,
            ),
        ).fetchone()
        conn.execute(
            """
            UPDATE source_stat_contest
               SET active = FALSE, resolved_at = CURRENT_TIMESTAMP
             WHERE match_id = %s AND source_system = %s
               AND source_record_id = %s AND active
            """,
            (bundle.match_id, bundle.source_system, bundle.source_record_id),
        )
        generations = _bump_generations(conn, INVALIDATION_POPULATIONS)
        _record_history(
            conn, bundle=bundle, digest=digest, revision=int(state[0]),
            accepted=True, classification=classification, detail={
                "contest_active": False,
                "stat_observation_ids": list(stat_ids),
                "stat_storage_record_id": revision_stat_record_id(bundle, revision) if persist_pair else None,
                "order_basis": bundle.order_basis.value,
            },
        )
    return AdmissionResult(
        classification=classification,
        accepted_revision=int(state[0]),
        inserted_rows=2 if persist_pair else 0,
        generations=generations,
    )


def _quarantine(
    conn: psycopg.Connection,
    bundle: StatBundle,
    digest: str,
    state: RevisionState,
    *,
    classification: AdmissionClassification,
    reason: str,
) -> AdmissionResult:
    with conn.transaction():
        row = conn.execute(
            """
            INSERT INTO source_stat_conflict_quarantine (
                match_id, source_system, source_record_id, accepted_revision,
                incoming_digest, accepted_digest, incoming_observed_at,
                incoming_as_of, detail
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING source_stat_conflict_id
            """,
            (
                bundle.match_id, bundle.source_system, bundle.source_record_id,
                state.accepted_revision, digest, state.bundle_digest,
                bundle.source_observed_at, bundle.as_of,
                json.dumps({"reason": reason}, sort_keys=True),
            ),
        ).fetchone()
        conn.execute(
            """
            INSERT INTO source_stat_contest (
                match_id, source_system, source_record_id, active,
                accepted_revision, reason, contested_digest
            ) VALUES (%s, %s, %s, TRUE, %s, %s, %s)
            ON CONFLICT (match_id, source_system, source_record_id) DO UPDATE
                SET active = TRUE,
                    accepted_revision = EXCLUDED.accepted_revision,
                    reason = EXCLUDED.reason,
                    contested_digest = EXCLUDED.contested_digest,
                    created_at = CURRENT_TIMESTAMP,
                    resolved_at = NULL
            """,
            (
                bundle.match_id, bundle.source_system, bundle.source_record_id,
                state.accepted_revision, reason, digest,
            ),
        )
        generations = _bump_generations(conn, INVALIDATION_POPULATIONS + ("QUARANTINE",))
        _record_history(
            conn, bundle=bundle, digest=digest, revision=state.accepted_revision,
            accepted=False, classification=classification,
            detail={"reason": reason, "quarantine_id": int(row[0]), "contest_active": True},
        )
    return AdmissionResult(
        classification=classification,
        accepted_revision=state.accepted_revision,
        quarantine_id=int(row[0]),
        generations=generations,
        detail={"reason": reason},
    )


def active_contest(
    conn: psycopg.Connection,
    *,
    match_id: int,
    source_system: str,
    source_record_id: str,
) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT accepted_revision, reason, contested_digest, created_at
        FROM source_stat_contest
        WHERE match_id = %s AND source_system = %s
          AND source_record_id = %s AND active
        """,
        (match_id, source_system, source_record_id),
    ).fetchone()
    if row is None:
        return None
    return {
        "accepted_revision": int(row[0]),
        "reason": row[1],
        "contested_digest": row[2],
        "created_at": row[3],
    }


def replay_bundles(
    conn: psycopg.Connection, bundles: list[StatBundle]
) -> list[AdmissionResult]:
    """Replay receipts in the supplied order; safe across a fresh connection."""
    ensure_source_integrity_tables(conn)
    return [admit_completed_stat_bundle(conn, bundle) for bundle in bundles]


__all__ = [
    "ACCEPTED_CLASSIFICATIONS",
    "DUPLICATE_CLASSIFICATIONS",
    "INVALIDATION_POPULATIONS",
    "QUARANTINE_CLASSIFICATIONS",
    "AdmissionClassification",
    "AdmissionResult",
    "OrderBasis",
    "RevisionState",
    "StatBundle",
    "active_contest",
    "admit_completed_stat_bundle",
    "bundle_digest",
    "ensure_source_integrity_tables",
    "incomplete_line_reason",
    "load_revision_state",
    "player_line_digest",
    "replay_bundles",
    "revision_stat_record_id",
]
