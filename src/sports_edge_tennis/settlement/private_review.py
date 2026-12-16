"""Private review of immutable settlement conflicts; never changes a grade.

A later observation agreeing with the original grade does not resolve a
previous contradiction. No automatic resolution is authorized. This projection
is derived from retained rows, not a substitute for a witnessed dispute ledger.
"""
from __future__ import annotations

from dataclasses import dataclass

import psycopg


@dataclass(frozen=True)
class SettlementReview:
    decision_id: int
    match_id: int
    stored_status: str | None
    original_result_id: int | None
    conflicting_result_ids: tuple[int, ...]
    review_status: str


def load_settlement_review(
    conn: psycopg.Connection, *, match_id: int | None = None,
) -> tuple[SettlementReview, ...]:
    """One row per persisted Type A decision, including ungraded decisions.

    Compare every later terminal result to the immutable original settlement,
    including ambiguous same-clock observations. Use a single SQL snapshot.
    A missing or cross-match original observation is unresolved, not a win.
    No claim is made about independently verified bookmaker-specific grading.
    """
    rows = conn.execute(
        """
        SELECT d.decision_id, d.match_id, ds.settlement_status::text,
               ds.match_result_observation_id,
               COALESCE(c.conflicting_ids, ARRAY[]::bigint[]),
               CASE
                   WHEN ds.decision_id IS NULL OR ds.settlement_status = 'PENDING'
                       THEN 'PENDING'
                   WHEN original.match_result_observation_id IS NULL
                       OR original.match_id <> d.match_id
                       OR original.outcome_status NOT IN
                           ('COMPLETED','RETIRED','WALKOVER','DEFAULTED','CANCELLED')
                       OR (original.outcome_status = 'COMPLETED'
                           AND (original.winner_side IS NULL
                                OR original.winner_side NOT IN (1,2)))
                       THEN 'UNRESOLVED_LINEAGE'
                   WHEN ds.settlement_status::text IS DISTINCT FROM
                       CASE
                           WHEN original.outcome_status = 'COMPLETED'
                               THEN CASE WHEN original.winner_side = d.selection_side
                                    THEN 'WON' ELSE 'LOST' END
                           WHEN original.outcome_status = 'CANCELLED' THEN 'CANCELLED'
                           ELSE 'VOID'
                       END
                       THEN 'UNRESOLVED_LINEAGE'
                   WHEN cardinality(c.conflicting_ids) > 0 THEN 'DISPUTED'
                   ELSE 'CONSISTENT_RETAINED_GRADE'
               END
        FROM decisions d
        LEFT JOIN decision_settlements ds ON ds.decision_id = d.decision_id
        LEFT JOIN match_result_observations original
            ON original.match_result_observation_id = ds.match_result_observation_id
        LEFT JOIN LATERAL (
            SELECT array_agg(r.match_result_observation_id ORDER BY
                             r.as_of, r.source_observed_at, r.match_result_observation_id)
                   AS conflicting_ids
            FROM match_result_observations r
            WHERE r.match_id = d.match_id
              AND r.match_result_observation_id <> original.match_result_observation_id
              AND (r.as_of, r.source_observed_at) >=
                  (original.as_of, original.source_observed_at)
              AND r.outcome_status IN ('COMPLETED','RETIRED','WALKOVER','DEFAULTED','CANCELLED')
              AND (
                  CASE
                      WHEN r.outcome_status = 'COMPLETED' AND r.winner_side IN (1,2)
                          THEN CASE WHEN r.winner_side = d.selection_side
                               THEN 'WON' ELSE 'LOST' END
                      WHEN r.outcome_status = 'COMPLETED' THEN 'UNKNOWN'
                      WHEN r.outcome_status = 'CANCELLED' THEN 'CANCELLED'
                      ELSE 'VOID'
                  END
              ) IS DISTINCT FROM ds.settlement_status::text
        ) c ON TRUE
        WHERE d.signal_type = 'TYPE_A_MODEL_EDGE'
          AND d.market_type = 'MATCH_WINNER' AND d.decision_status = 'BET'
          AND d.selection_side IN (1,2)
          AND (%s::bigint IS NULL OR d.match_id = %s)
        ORDER BY d.decision_id
        """,
        (match_id, match_id),
    ).fetchall()
    return tuple(SettlementReview(r[0], r[1], r[2], r[3], tuple(r[4]), r[5])
                 for r in rows)


def unresolved_settlement_dispute_reason(
    conn: psycopg.Connection, *, match_id: int,
) -> str | None:
    """Return a fail-closed reason when a match has an unresolved dispute.

    Checks both the append-only durable dispute journal (when provisioned) and
    the derived review status for the match's persisted Type A BETs. This is
    shared by the actual Market and final publication boundaries; it never
    clears, resolves or rewrites a dispute.
    """
    if conn.execute(
        "SELECT to_regclass('public.private_settlement_dispute_events')"
    ).fetchone()[0] is not None:
        row = conn.execute(
            """
            SELECT count(*)
            FROM private_settlement_dispute_events e
            JOIN decisions d ON d.decision_id = e.decision_id
            WHERE d.match_id = %s
            """,
            (int(match_id),),
        ).fetchone()
        if row is not None and int(row[0]) > 0:
            return "durable_private_settlement_dispute_event"
    for review in load_settlement_review(conn, match_id=int(match_id)):
        if review.review_status == "DISPUTED":
            return "disputed_settlement_review"
        if review.review_status == "UNRESOLVED_LINEAGE":
            return "unresolved_settlement_lineage"
    return None


def summarize_settlement_review(rows: tuple[SettlementReview, ...]) -> dict[str, int]:
    """Exclude unresolved/disputed grades without removing issued decisions."""
    counts = dict(issued=len(rows), consistent_won=0, consistent_lost=0,
                  consistent_void=0, consistent_cancelled=0,
                  pending=0, disputed=0, unresolved=0)
    if len({row.decision_id for row in rows}) != len(rows):
        raise ValueError("duplicate decision in review population")
    for row in rows:
        if row.review_status == "CONSISTENT_RETAINED_GRADE":
            key = "consistent_" + str(row.stored_status).lower()
            if key not in counts:
                raise ValueError("unsupported retained grade")
        else:
            key = {"PENDING": "pending", "DISPUTED": "disputed",
                   "UNRESOLVED_LINEAGE": "unresolved"}[row.review_status]
        counts[key] += 1
    return counts


def settle_and_record_private_disputes(conn, *, settled_at, settle=None):
    """Execute real settlement plus durable private hold; fail closed on disputes.

    The caller must use idle autocommit so unrelated settlements survive the
    conflict alarm. No automatic disposition or bookmaker-specific regrade.
    Recovery may re-run this operation; the event key is idempotent. ``settle``
    may inject the canonical settlement callable for the caller's module-level
    binding; it is not allowed to weaken the journal or disposition rules.
    """
    from psycopg.pq import TransactionStatus
    from sports_edge_tennis.settlement.service import (
        SettlementEvidenceConflict, settle_type_a_match_winner_decisions,
    )

    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise SettlementEvidenceConflict("private settlement requires idle autocommit")
    if conn.execute("SELECT to_regclass('public.private_settlement_dispute_events')").fetchone()[0] is None:
        raise SettlementEvidenceConflict("private dispute schema not provisioned")
    settle_fn = settle if settle is not None else settle_type_a_match_winner_decisions
    conflict = None
    outcome = None
    try:
        outcome = settle_fn(conn, settled_at=settled_at)
    except SettlementEvidenceConflict as exc:
        conflict = exc

    # Reconcile every retained contradiction, including a conflict followed
    # by an equivalent observation before this invocation.
    with conn.transaction():
        review = load_settlement_review(conn)
        for row in review:
            if row.review_status != "DISPUTED":
                continue
            for result_id in row.conflicting_result_ids:
                conn.execute("""
                    INSERT INTO private_settlement_dispute_events
                        (decision_id, original_result_id, conflicting_result_id, stored_status)
                    SELECT ds.decision_id, ds.match_result_observation_id,
                           r.match_result_observation_id, ds.settlement_status::text
                    FROM decision_settlements ds
                    JOIN decisions d USING(decision_id)
                    JOIN match_result_observations r ON r.match_id=d.match_id
                    WHERE ds.decision_id=%s
                      AND ds.match_result_observation_id=%s
                      AND r.match_result_observation_id=%s
                    ON CONFLICT (decision_id, conflicting_result_id) DO NOTHING
                """, (row.decision_id, row.original_result_id, result_id))
                saved = conn.execute("""
                    SELECT original_result_id, stored_status
                    FROM private_settlement_dispute_events
                    WHERE decision_id=%s AND conflicting_result_id=%s
                """, (row.decision_id, result_id)).fetchone()
                if saved != (row.original_result_id, row.stored_status):
                    raise SettlementEvidenceConflict("private dispute lineage mismatch")
        open_disputes = conn.execute(
            "SELECT count(DISTINCT decision_id) FROM private_settlement_dispute_events"
        ).fetchone()[0]
        unresolved = sum(row.review_status == "UNRESOLVED_LINEAGE" for row in review)

    # Alarm after the append-only journal commits. A matching later result is
    # not an authorized adjudication and cannot clear the hold.
    if conflict is not None or open_disputes or unresolved:
        raise SettlementEvidenceConflict(
            f"private settlement hold disputed={open_disputes} unresolved={unresolved}"
        ) from conflict
    return outcome
