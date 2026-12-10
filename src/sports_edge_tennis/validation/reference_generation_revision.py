"""Transactional input-generation revision guard: the production write path.

``reference_generation_guard`` hashes every row of every input-bearing relation
and takes SHARE locks on those relations. It is the correctness oracle but costs
a full scan per capture and per guarded write, so it cannot wrap every private
cache, matrix, manager and reservation write.

This module keeps the same contract at row granularity:

* capture reads the monotonic revision counters in one statement (one MVCC
  snapshot) and digests them;
* a guarded write locks only the ~22 counter rows ``FOR SHARE``, re-reads them
  and compares against the captured digest.

Correctness argument, matching the oracle:

* every INSERT, UPDATE, DELETE and TRUNCATE on a registered relation bumps its
  counter inside the mutating transaction (migration 0029), so a committed
  mutation between capture and write always changes the digest;
* re-reading after acquiring ``FOR SHARE`` means a mutation that committed
  first is seen, and a mutation still in flight blocks the read until it
  commits, after which it is seen too;
* a mutation that starts after the locks are held blocks until the guarded
  write commits, so it can never land between verification and write.

Restore and recovery epochs are not derivable from the counters: a restored
dump carries its own counter values, so a stale token from before the restore
could match again. The caller must supply an independently witnessed recovery
epoch, exactly as with the oracle, and the guard rejects a mismatch.

The guard fails closed if the database's registered relation set differs from
``REFERENCE_RELATIONS``. That keeps Python and SQL from drifting silently.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Iterator

import psycopg
from psycopg.pq import TransactionStatus

from sports_edge_tennis.validation.reference_generation_guard import (
    InputGenerationChanged,
    REFERENCE_RELATIONS,
)

__all__ = [
    "RevisionGeneration",
    "InputGenerationChanged",
    "capture_reference_generation",
    "guarded_reference_write",
]

STATE_QUERY = (
    "SELECT relation_name, revision FROM input_generation_revisions "
    "ORDER BY relation_name"
)


@dataclass(frozen=True)
class RevisionGeneration:
    """Captured counter state. ``revisions`` is the exact compared value."""

    digest: str
    recovery_epoch: str
    revisions: tuple[tuple[str, int], ...]


def _check_idle(conn: psycopg.Connection) -> None:
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise InputGenerationChanged(
            "reference guard requires an idle autocommit connection"
        )


def _read_revisions(conn: psycopg.Connection, *, lock: bool) -> tuple[tuple[str, int], ...]:
    statement = STATE_QUERY
    if lock:
        # Deterministic order keeps concurrent guarded writers from deadlocking
        # against each other. SHARE (not KEY SHARE) is required: the trigger
        # updates a non-key column.
        statement += " FOR SHARE"
    try:
        rows = conn.execute(statement).fetchall()
    except psycopg.errors.UndefinedTable as exc:
        raise InputGenerationChanged(
            "input_generation_revisions is missing; apply migration 0029"
        ) from exc
    revisions = tuple((str(name), int(value)) for name, value in rows)
    registered = {name for name, _ in revisions}
    expected = set(REFERENCE_RELATIONS)
    if registered != expected:
        raise InputGenerationChanged(
            "input generation relations differ from the guard expectation "
            f"missing={sorted(expected - registered)} "
            f"unexpected={sorted(registered - expected)}"
        )
    return revisions


def _digest(revisions: tuple[tuple[str, int], ...]) -> str:
    return sha256(
        json.dumps(revisions, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _require_epoch(recovery_epoch: object) -> str:
    if not isinstance(recovery_epoch, str) or not recovery_epoch.strip():
        raise InputGenerationChanged("external recovery epoch required")
    return recovery_epoch


def capture_reference_generation(
    conn: psycopg.Connection, *, recovery_epoch: str
) -> RevisionGeneration:
    """Capture before reading inputs; no mutation and no implicit schema setup."""
    _check_idle(conn)
    epoch = _require_epoch(recovery_epoch)
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '10s'")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        revisions = _read_revisions(conn, lock=False)
    return RevisionGeneration(
        digest=_digest(revisions), recovery_epoch=epoch, revisions=revisions
    )


@contextmanager
def guarded_reference_write(
    conn: psycopg.Connection,
    expected: RevisionGeneration,
    *,
    recovery_epoch: str,
) -> Iterator[None]:
    """Recheck while holding only the counter rows through the actual write."""
    _check_idle(conn)
    if not isinstance(expected, RevisionGeneration):
        raise TypeError("expected must be a RevisionGeneration")
    epoch = _require_epoch(recovery_epoch)
    if expected.recovery_epoch != epoch:
        raise InputGenerationChanged("recovery epoch changed")
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL statement_timeout = '30s'")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        if _read_revisions(conn, lock=True) != expected.revisions:
            raise InputGenerationChanged("source content changed before write")
        yield
