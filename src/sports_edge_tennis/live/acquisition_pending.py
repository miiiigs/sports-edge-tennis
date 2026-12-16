"""Application-owned pending-acquisition state.

The OddsPapi request ledger records billable attempts but has no match id, so it
cannot answer "is this fixture still awaiting a price". This module owns that
question: one row per (match, deadline), advanced only from durable evidence.

Guarantees:

* **one row per attempt window** - the unique constraint makes a retry an update,
  never a duplicate; concurrent workers either update the same row or lose the race;
* **no actionable selection from a missing price** - only a CAPTURED row with an
  evidence digest records collection evidence only. Offer admissibility and
  original-time forecast qualification remain separate gates;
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
    match_version_id: int | None = None


def _row(row) -> PendingRow:
    return PendingRow(match_id=row[0], deadline=row[1], state=row[2],
                      attempt_count=row[3], last_attempt_at=row[4],
                      last_reason=row[5], evidence_sha256=row[6],
                      match_version_id=row[7])


_COLUMNS = ("match_id, deadline, state, attempt_count, last_attempt_at, "
            "last_reason, evidence_sha256, match_version_id")


def pending_for_window(conn: psycopg.Connection, *, match_id: int,
                       deadline: datetime) -> PendingRow | None:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM acquisition_pending WHERE match_id=%s AND deadline=%s",
        (match_id, deadline)).fetchone()
    return _row(row) if row else None


def record_pending(conn: psycopg.Connection, *, match_id: int, deadline: datetime,
                   reason: str, match_version_id: int | None = None,
                   clock=lambda: datetime.now(UTC)) -> PendingRow:
    """Record or refresh one attempt window without reopening a terminal row.

    A previously unbound window can acquire its approved fixture version once.
    A conflicting version invalidates the window and preserves its old identity.
    Reusing a terminal window requires a separate, explicit generation/reset
    contract; this API cannot infer one from a retry or a replenished budget.
    """
    if deadline.tzinfo is None:
        raise ValueError("deadline must be timezone-aware")
    now = clock()
    if now.utcoffset() is None:
        raise ValueError("clock must be timezone-aware")
    row = conn.execute(
        f"""INSERT INTO acquisition_pending
                (match_id, match_version_id, deadline, state, attempt_count,
                 last_attempt_at, last_reason)
            VALUES (%s, %s, %s, %s, 1, %s, %s)
            ON CONFLICT (match_id, deadline) DO UPDATE
              SET attempt_count = acquisition_pending.attempt_count + 1,
                  last_attempt_at = EXCLUDED.last_attempt_at,
                  match_version_id = COALESCE(acquisition_pending.match_version_id,
                                              EXCLUDED.match_version_id),
                  last_reason = CASE
                    WHEN acquisition_pending.match_version_id IS NOT NULL
                     AND EXCLUDED.match_version_id IS NOT NULL
                     AND acquisition_pending.match_version_id <> EXCLUDED.match_version_id
                      THEN 'FIXTURE_VERSION_CHANGED'
                    WHEN acquisition_pending.deadline <= EXCLUDED.last_attempt_at
                      THEN 'DEADLINE_PASSED'
                    ELSE EXCLUDED.last_reason END,
                  state = CASE
                    WHEN acquisition_pending.match_version_id IS NOT NULL
                     AND EXCLUDED.match_version_id IS NOT NULL
                     AND acquisition_pending.match_version_id <> EXCLUDED.match_version_id
                      THEN 'INVALIDATED'
                    WHEN acquisition_pending.deadline <= EXCLUDED.last_attempt_at
                      THEN 'EXPIRED'
                    ELSE 'PENDING' END,
                  updated_at = EXCLUDED.last_attempt_at
            WHERE acquisition_pending.state = 'PENDING'
              AND acquisition_pending.last_attempt_at <= EXCLUDED.last_attempt_at
            RETURNING {_COLUMNS}""",
        (match_id, match_version_id, deadline, EXPIRED if deadline <= now else PENDING,
         now, "DEADLINE_PASSED" if deadline <= now else reason)).fetchone()
    if row:
        return _row(row)
    current = pending_for_window(conn, match_id=match_id, deadline=deadline)
    if current is None:
        raise RuntimeError("pending window disappeared after conflict")
    return current


def mark_captured(conn: psycopg.Connection, *, match_id: int, deadline: datetime,
                  evidence_sha256: str, match_version_id: int | None = None,
                  reason: str | None = None,
                  clock=lambda: datetime.now(UTC)) -> PendingRow | None:
    """Compare-and-set a current pending window; return the actual durable state."""
    if (not evidence_sha256 or len(evidence_sha256) != 64
            or any(c not in "0123456789abcdef" for c in evidence_sha256)):
        raise ValueError("captured state requires a sha256 evidence digest")
    now = clock()
    if now.utcoffset() is None or deadline.utcoffset() is None:
        raise ValueError("clock and deadline must be timezone-aware")
    row = conn.execute(
        f"""UPDATE acquisition_pending
              SET state = CASE
                    WHEN %(version)s::bigint IS NOT NULL
                     AND match_version_id IS DISTINCT FROM %(version)s::bigint
                      THEN 'INVALIDATED'
                    WHEN deadline <= %(now)s THEN 'EXPIRED'
                    ELSE 'CAPTURED' END,
                  evidence_sha256 = CASE
                    WHEN deadline > %(now)s AND
                        (%(version)s::bigint IS NULL OR match_version_id = %(version)s::bigint)
                      THEN %(digest)s ELSE NULL END,
                  last_reason = CASE
                    WHEN %(version)s::bigint IS NOT NULL
                     AND match_version_id IS DISTINCT FROM %(version)s::bigint
                      THEN 'FIXTURE_VERSION_CHANGED'
                    WHEN deadline <= %(now)s THEN 'DEADLINE_PASSED'
                    ELSE COALESCE(%(reason)s, last_reason) END,
                  updated_at = %(now)s
            WHERE match_id=%(match)s AND deadline=%(deadline)s
              AND state='PENDING' AND last_attempt_at <= %(now)s
            RETURNING {_COLUMNS}""",
        {"version":match_version_id,"now":now,"digest":evidence_sha256,
         "reason":reason,
         "match":match_id,"deadline":deadline}).fetchone()
    return _row(row) if row else pending_for_window(
        conn, match_id=match_id, deadline=deadline)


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
    "mark_terminal", "pending_for_match", "pending_for_window", "projection", "record_pending",
]
