"""Conservative reference guard for isolated private model-write acceptance.

Not the production fast path. This deliberately hashes full source relations
and takes SHARE locks while writing. It is a correctness oracle for testing a
future scoped revision-counter implementation, not a performance claim.
Database restore requires a separate independently witnessed recovery epoch.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json

import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus

# Input-bearing relations for A1/A2/A3 and target resolution on the research
# candidate. This is a conservative superset. Missing relations fail closed.
REFERENCE_RELATIONS = tuple(sorted((
    "agent_config_versions", "manager_policy_versions",
    "ingest_runs", "match_result_observations", "match_stat_observations",
    "source_stat_receipt_history",
    "match_versions", "match_version_sources", "matches",
    "match_source_ids", "provider_fixture_metadata",
    "model_identity_bridge_events", "players", "player_source_ids",
    "player_aliases", "player_name_versions", "player_alias_versions",
    "identity_resolution_candidates", "identity_resolution_events",
    "tournaments", "tournament_editions", "tournament_source_ids",
)))


class InputGenerationChanged(RuntimeError):
    """Stale or unverified generation: the guarded write is not admitted."""


@dataclass(frozen=True)
class ReferenceGeneration:
    digest: str
    # Explicit external witness identity, not automatically generated or verified.
    recovery_epoch: str


def _check_idle(conn):
    if not conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise InputGenerationChanged("reference guard requires an idle autocommit connection")


def _capture(conn, recovery_epoch):
    if not isinstance(recovery_epoch, str) or not recovery_epoch.strip():
        raise InputGenerationChanged("external recovery epoch required")
    # Every component is read by a single statement and hence one MVCC snapshot.
    # Include row version and content to catch update/delete/reinsert, not only
    # cardinality or max ID. Sort row digests so scan order is immaterial.
    # Explicit relation identifiers are not caller-controlled.
    arms = [
        sql.SQL("""
            SELECT {} AS relation_name, count(*)::bigint AS row_count,
                encode(sha256(convert_to(COALESCE(string_agg(h, '' ORDER BY h), ''),
                    'UTF8')), 'hex') AS digest
            FROM (SELECT encode(sha256(convert_to(
                t.xmin::text || ':' || to_jsonb(t)::text, 'UTF8')), 'hex') AS h
                  FROM {} t) s
        """).format(sql.Literal(name), sql.Identifier("public", name))
        for name in REFERENCE_RELATIONS
    ]
    rows = conn.execute(sql.SQL(" UNION ALL ").join(arms)).fetchall()
    digest = sha256(json.dumps(sorted(rows), separators=(",", ":")).encode()).hexdigest()
    return ReferenceGeneration(digest=digest, recovery_epoch=recovery_epoch)


def capture_reference_generation(conn: psycopg.Connection, *, recovery_epoch: str):
    """Capture before reading inputs; no mutation and no implicit schema setup."""
    _check_idle(conn)
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '30s'")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        return _capture(conn, recovery_epoch)


@contextmanager
def guarded_reference_write(conn: psycopg.Connection, expected: ReferenceGeneration,
                            *, recovery_epoch: str):
    """Recheck while holding locks through the actual private write/commit.

    Call separately at cache persistence, matrix persistence and action
    reservation. Never wrap a supplier request or remote send in this helper.
    A caller-owned transaction is rejected rather than silently committed.
    The caller must bind the recovery epoch to independent current evidence.
    """
    _check_idle(conn)
    if expected.recovery_epoch != recovery_epoch:
        raise InputGenerationChanged("recovery epoch changed")
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        conn.execute("SET LOCAL lock_timeout = '2s'")
        conn.execute("SET LOCAL statement_timeout = '30s'")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        conn.execute(sql.SQL("LOCK TABLE {} IN SHARE MODE").format(
            sql.SQL(", ").join(sql.Identifier("public", name)
                               for name in REFERENCE_RELATIONS)))
        if _capture(conn, recovery_epoch) != expected:
            raise InputGenerationChanged("source content changed before write")
        yield
