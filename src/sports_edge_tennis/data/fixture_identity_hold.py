"""Read-time containment for sealed API-Tennis event identity conflicts.

Terminal ingest rows are immutable. An exact rejection remains a hold across
process restarts; a later successful/unrelated receipt cannot erase it. No
automatic reopening contract is asserted. This does not change match status,
canonical identity, original predictions, raw observations or settlement truth.
"""
from __future__ import annotations

from datetime import datetime


IDENTITY_CONFLICT_REASONS = (
    "event_identity_conflict:player_1",
    "event_identity_conflict:player_2",
    "event_identity_conflict:tournament",
)


def load_fixture_identity_holds(conn, *, match_ids, as_of: datetime) -> tuple[dict, ...]:
    """Return exact, cutoff-visible terminal rejection evidence in one query.

    Results retain the fixture denominator and each reason/run/event binding.
    Unknown/missing event keys are never guessed. ``finished_at`` is the actual
    native sealing clock; a backdated start or an in-progress run cannot make
    that evidence available earlier. This is not a commit-visibility or
    concurrent-writer barrier. Reopening requires a separate reviewed contract.
    """
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("aware identity hold cutoff required")
    ids = tuple(dict.fromkeys(match_ids))
    if any(type(value) is not int or value <= 0 for value in ids):
        raise ValueError("positive canonical match IDs required")
    if not ids:
        return ()
    rows = conn.execute(
        """
        SELECT DISTINCT msi.match_id, msi.source_match_id,
               ir.ingest_run_id, rejected.value->>'reason', ir.finished_at
        FROM match_source_ids msi
        JOIN ingest_runs ir ON ir.source_system=msi.source_system
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE WHEN jsonb_typeof(ir.error_summary)='array'
                 THEN ir.error_summary ELSE '[]'::jsonb END
        ) rejected(value)
        WHERE msi.source_system='API_TENNIS'
          AND msi.match_id=ANY(%s::bigint[])
          AND msi.created_at<=%s
          AND ir.source_dataset='api_tennis_scheduled_fixtures'
          AND ir.status IN ('COMPLETED','PARTIAL','FAILED','CANCELLED')
          AND ir.started_at<=%s AND ir.finished_at<=%s AND ir.created_at<=%s
          AND rejected.value->>'event_key'=msi.source_match_id
          AND rejected.value->>'reason'=ANY(%s::text[])
        ORDER BY msi.match_id, ir.ingest_run_id, msi.source_match_id,
                 rejected.value->>'reason', ir.finished_at
        """,
        (list(ids), as_of, as_of, as_of, as_of, list(IDENTITY_CONFLICT_REASONS)),
    ).fetchall()
    return tuple({"match_id": int(row[0]), "source_system": "API_TENNIS",
                  "source_match_id": row[1], "ingest_run_id": int(row[2]),
                  "reason": row[3], "sealed_at": row[4].isoformat()}
                 for row in rows)


def log_fixture_identity_holds(holds, *, boundary: str) -> None:
    """Emit stable diagnostics without changing the stored source population."""
    for row in holds:
        print("FIXTURE_IDENTITY_HOLD "
              f"boundary={boundary} match_id={row['match_id']} "
              f"source_system={row['source_system']} source_match_id={row['source_match_id']} "
              f"ingest_run_id={row['ingest_run_id']} reason={row['reason']} "
              f"sealed_at={row['sealed_at']}", flush=True)
