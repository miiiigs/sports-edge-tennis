"""Application-owned pending-acquisition state.

The OddsPapi request ledger records billable attempts but has no match id, so it
cannot answer "is this fixture still awaiting a price". This module owns that
question: one row per (match, deadline), advanced only from durable evidence.

Guarantees:

* **one row per attempt window** - the unique constraint makes a retry an update,
  never a duplicate; concurrent workers either update the same row or lose the race;
* **no actionable selection from a missing price** - only a CAPTURED row with an
  evidence digest can be treated as captured, and only the odds pipeline creates
  odds snapshots;
* **expiry and invalidation are explicit** - a passed deadline expires a pending
  row; a fixture revision invalidates it instead of leaving it silently stale;
* **restart recovery** - the projection is a query, not process memory.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import psycopg

PENDING = "PENDING"
CAPTURED = "CAPTURED"
EXPIRED = "EXPIRED"
INVALIDATED = "INVALIDATED"
BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
ABANDONED = "ABANDONED"
TERMINAL = (CAPTURED, EXPIRED, INVALIDATED, BUDGET_EXHAUSTED, ABANDONED)


@dataclass(frozen=True)
class PendingRow:
    match_id: int
    deadline: datetime
    state: str
    attempt_count: int
    last_attempt_at: datetime
    last_reason: str | None
    evidence_sha256: str | None


def _row(row) -> PendingRow:
    return PendingRow(match_id=row[0], deadline=row[1], state=row[2],
                      attempt_count=row[3], last_attempt_at=row[4],
                      last_reason=row[5], evidence_sha256=row[6])


_COLUMNS = ("match_id, deadline, state, attempt_count, last_attempt_at, "
            "last_reason, evidence_sha256")


def record_pending(conn: psycopg.Connection, *, match_id: int, deadline: datetime,
                   reason: str, match_version_id: int | None = None,
                   clock=lambda: datetime.now(UTC)) -> PendingRow:
    """Record (or refresh) a pending acquisition. Idempotent per deadline."""
    if deadline.tzinfo is None:
        raise ValueError("deadline must be timezone-aware")
    now = clock()
    row = conn.execute(
        f"""INSERT INTO acquisition_pending
                (match_id, match_version_id, deadline, state, attempt_count,
                 last_attempt_at, last_reason)
            VALUES (%s, %s, %s, 'PENDING', 1, %s, %s)
            ON CONFLICT (match_id, deadline) DO UPDATE
              SET attempt_count = acquisition_pending.attempt_count + 1,
                  last_attempt_at = EXCLUDED.last_attempt_at,
                  last_reason = EXCLUDED.last_reason,
                  state = CASE WHEN acquisition_pending.state = 'CAPTURED'
                               THEN acquisition_pending.state ELSE 'PENDING' END,
                  updated_at = EXCLUDED.last_attempt_at
            RETURNING {_COLUMNS}""",
        (match_id, match_version_id, deadline, now, reason)).fetchone()
    return _row(row)


def mark_captured(conn: psycopg.Connection, *, match_id: int, deadline: datetime,
                  evidence_sha256: str, clock=lambda: datetime.now(UTC)) -> None:
    if not evidence_sha256 or len(evidence_sha256) != 64:
        raise ValueError("captured state requires a sha256 evidence digest")
    conn.execute(
        """UPDATE acquisition_pending
              SET state='CAPTURED', evidence_sha256=%s, updated_at=%s
            WHERE match_id=%s AND deadline=%s""",
        (evidence_sha256, clock(), match_id, deadline))


def mark_terminal(conn: psycopg.Connection, *, match_id: int, deadline: datetime,
                  state: str, reason: str, clock=lambda: datetime.now(UTC)) -> None:
    if state not in (EXPIRED, INVALIDATED, BUDGET_EXHAUSTED, ABANDONED):
        raise ValueError(f"unsupported terminal state {state!r}")
    conn.execute(
        """UPDATE acquisition_pending
              SET state=%s, last_reason=%s, updated_at=%s
            WHERE match_id=%s AND deadline=%s AND state='PENDING'""",
        (state, reason, clock(), match_id, deadline))


def expire_due(conn: psycopg.Connection, *, clock=lambda: datetime.now(UTC)) -> int:
    now = clock()
    return conn.execute(
        """UPDATE acquisition_pending
              SET state='EXPIRED', last_reason='DEADLINE_PASSED', updated_at=%s
            WHERE state='PENDING' AND deadline <= %s""", (now, now)).rowcount


def eligible_pending(conn: psycopg.Connection, *,
                     clock=lambda: datetime.now(UTC)) -> tuple[PendingRow, ...]:
    rows = conn.execute(
        f"""SELECT {_COLUMNS} FROM acquisition_pending
            WHERE state='PENDING' AND deadline > %s
            ORDER BY deadline, match_id""", (clock(),)).fetchall()
    return tuple(_row(row) for row in rows)


def projection(conn: psycopg.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT state, count(*) FROM acquisition_pending GROUP BY 1").fetchall()
    return {str(state): int(count) for state, count in rows}


def pending_for_match(conn: psycopg.Connection, match_id: int) -> PendingRow | None:
    row = conn.execute(
        f"""SELECT {_COLUMNS} FROM acquisition_pending
            WHERE match_id=%s ORDER BY deadline DESC LIMIT 1""", (match_id,)).fetchone()
    return _row(row) if row else None


__all__ = [
    "ABANDONED", "BUDGET_EXHAUSTED", "CAPTURED", "EXPIRED", "INVALIDATED", "PENDING",
    "PendingRow", "TERMINAL", "eligible_pending", "expire_due", "mark_captured",
    "mark_terminal", "pending_for_match", "projection", "record_pending",
]
