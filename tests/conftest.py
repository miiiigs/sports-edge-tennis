import json
import os
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
MANIFEST_PATH = REPO_ROOT / "db" / "migrations" / "manifest.json"
POSTGRES_DSN = os.environ.get("TEST_POSTGRES_DSN") or os.environ.get("DATABASE_URL")

if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

# Tests that spawn ``python ops/validation/...`` inherit the environment. The
# package is not installed in the disposable checkout, so make the source root
# explicit for every child process instead of relying on the caller's shell.
_children_path = os.environ.get("PYTHONPATH", "")
if str(SRC_ROOT) not in _children_path.split(os.pathsep):
    os.environ["PYTHONPATH"] = os.pathsep.join(
        part for part in (_children_path, str(SRC_ROOT)) if part)


def _run_psql(dsn: str, sql_path: Path) -> None:
    resolved_psql = shutil.which("psql")
    if resolved_psql is None:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql_path.read_text(encoding="utf-8"))
        return
    subprocess.run(
        [resolved_psql, "-d", dsn, "-v", "ON_ERROR_STOP=1", "-f", str(sql_path)],
        check=True,
        capture_output=True,
        text=True,
    )


def _migration_entries() -> list[dict[str, str]]:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    return manifest["migrations"]


def _run_manifest_migrations(dsn: str, direction: str) -> None:
    entries = _migration_entries()
    if direction == "down":
        entries = list(reversed(entries))
    for entry in entries:
        _run_psql(dsn, REPO_ROOT / Path(entry[direction]))


def _reset_public_schema(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")


def _repair_input_generation_triggers(conn: psycopg.Connection) -> None:
    """Re-create generation triggers removed by schema-rollback test fixtures.

    A few suites deliberately roll historical migrations down and back up to
    model an older production schema. Re-applying 0025 recreates
    ``player_name_versions`` and ``player_alias_versions``, which silently drops
    the statement triggers 0029 had attached to them. This restores exactly the
    triggers the current manifest expects; it never invents new protection.
    """
    if conn.execute(
        "SELECT to_regclass('public.input_generation_revisions')"
    ).fetchone()[0] is None:
        return
    # Migration 0030 registers the source-stat receipt ledger. Suites that roll
    # 0029 down and back up lose that single registration row because the whole
    # counter table is replaced. Restore exactly the relation the applied 0030
    # migration owns; never invent a registration for any other relation.
    if conn.execute(
        "SELECT to_regclass('public.source_stat_receipt_history')"
    ).fetchone()[0] is not None:
        conn.execute(
            "INSERT INTO input_generation_revisions (relation_name) "
            "VALUES ('source_stat_receipt_history') ON CONFLICT DO NOTHING"
        )
    missing = conn.execute(
        """
        SELECT r.relation_name
        FROM input_generation_revisions AS r
        WHERE to_regclass('public.' || quote_ident(r.relation_name)) IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM pg_trigger AS t
              WHERE t.tgrelid = to_regclass('public.' || quote_ident(r.relation_name))
                AND t.tgname = 'trg_' || r.relation_name || '_input_generation'
          )
        ORDER BY r.relation_name
        """
    ).fetchall()
    for (relation,) in missing:
        conn.execute(
            sql.SQL(
                "CREATE TRIGGER {} AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE "
                "ON public.{} FOR EACH STATEMENT "
                "EXECUTE FUNCTION bump_input_generation_revision()"
            ).format(
                sql.Identifier(f"trg_{relation}_input_generation"),
                sql.Identifier(relation),
            )
        )


def _reset_db(conn: psycopg.Connection) -> None:
    # A test can leave the connection inside an aborted transaction (for example
    # by applying a broken schema snapshot). Rolling back here keeps the harness
    # contract "the next test starts from a clean schema" true, and keeps the
    # failure attributed to the test that caused it instead of exploding in
    # teardown and poisoning every later PostgreSQL test.
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        conn.rollback()
    if conn.execute("SELECT to_regclass('public.ingest_runs')").fetchone()[0] is None:
        return
    _repair_input_generation_triggers(conn)
    conn.execute(
        """
        TRUNCATE TABLE
            private_agent2_input_evidence,
            private_settlement_dispute_events,
            forward_settlement_events,
            forward_fixture_expectations,
            forward_delivery_events,
            forward_originals,
            forward_experiment_freezes,
            model_identity_bridge_events,
            publication_control_events,
            data_health_checks,
            decision_clv,
            decision_settlements,
            decision_agents,
            decisions,
            manager_consensus_results,
            manager_policy_versions,
            market_policy_versions,
            prediction_feature_snapshots,
            prediction_run_targets,
            predictions,
            acquisition_pending,
            decision_policy_versions,
            agent_config_versions,
            prediction_runs,
            rating_snapshots,
            odds_snapshots,
            raw_odds_observations,
            provider_bookmaker_mappings,
            oddspapi_event_identity_history,
            oddspapi_event_identity_cache,
            oddspapi_request_ledger,
            match_stat_observations,
            match_result_observations,
            match_version_sources,
            provider_fixture_metadata,
            a3_support_diagnostics,
            match_source_ids,
            match_versions,
            matches,
            tournament_editions,
            tournament_source_ids,
            tournaments,
            identity_resolution_candidates,
            identity_resolution_events,
            identity_resolution_provenance,
            player_alias_versions,
            player_name_versions,
            player_aliases,
            player_source_ids,
            players,
            ingest_runs
        RESTART IDENTITY CASCADE
        """
    )
    # ``market_policy_versions`` is append-only for row UPDATE/DELETE. TRUNCATE
    # is the harness reset primitive used for every append-only relation, so the
    # policy registry is reset the same way. Without this, a non-canonical
    # policy row written by another suite survives the reset and makes the
    # reference preflight measure fixture residue instead of its own input.
    _ensure_runtime_objects(conn)
    # The source-integrity receipt ledger is also runtime-created. Reset it so
    # identities restarted by this harness cannot inherit a previous case's
    # accepted revision.
    if conn.execute(
        "SELECT to_regclass('public.source_stat_receipt_state')"
    ).fetchone()[0] is not None:
        conn.execute(
            """
            TRUNCATE TABLE
                source_stat_contest,
                source_stat_conflict_quarantine,
                source_stat_receipt_history,
                source_stat_receipt_state,
                reference_invalidation_generation
            RESTART IDENTITY
            """
        )


def _ensure_runtime_objects(conn: psycopg.Connection) -> None:
    """Restore derived runtime objects that are not part of the migration set.

    A few suites deliberately rebuild the public schema to compare snapshots.
    The live model checkpoint table is created at runtime, so it disappears in
    those rebuilds. Re-provision it here; the application itself must never
    create schema objects as a side effect of a read or write.
    """
    from sports_edge_tennis.runner import live_model_cache

    # Execute the committed DDL directly. The harness must not route through
    # the runner helper because some tests monkeypatch that symbol to prove the
    # runner never provisions schema as a side effect of a read or write.
    conn.execute(live_model_cache._CHECKPOINT_DDL)


@pytest.fixture(autouse=True)
def _stub_production_lock(request, monkeypatch):
    """Keep unit tests off a live database unless they opt into the real lock."""
    if request.node.get_closest_marker("real_production_lock"):
        return
    from sports_edge_tennis.live import production_lock

    def fake_acquire(dsn, *, environment=None, owner=None, connect=None):
        return production_lock.ProductionLockInfo(
            environment=environment or "test",
            owner=owner or "test",
            reentrant=False,
            lock_namespace=production_lock.PRODUCTION_BATCH_LOCK_NAMESPACE,
            lock_object=0,
        )

    monkeypatch.setattr(
        production_lock, "acquire_production_batch_lock", fake_acquire
    )
    monkeypatch.setattr(
        production_lock, "release_production_batch_lock", lambda info: None
    )


@pytest.fixture(scope="session")
def postgres_dsn() -> str:
    if not POSTGRES_DSN:
        pytest.skip("PostgreSQL DSN not configured")
    return POSTGRES_DSN


@pytest.fixture(scope="session")
def migrated_postgres(postgres_dsn: str) -> str:
    _reset_public_schema(postgres_dsn)
    _run_manifest_migrations(postgres_dsn, "up")
    try:
        # Provision the derived cache explicitly in disposable test databases.
        # The runtime must not create schema objects as a side effect of reads/writes.
        from sports_edge_tennis.runner.live_model_cache import (
            ensure_live_model_checkpoint_table,
        )

        with psycopg.connect(postgres_dsn, autocommit=True) as conn:
            ensure_live_model_checkpoint_table(conn)
        yield postgres_dsn
    finally:
        with psycopg.connect(postgres_dsn, autocommit=True) as conn:
            _reset_db(conn)
        _reset_public_schema(postgres_dsn)


@pytest.fixture()
def db(migrated_postgres: str) -> psycopg.Connection:
    with psycopg.connect(migrated_postgres, autocommit=True) as conn:
        if conn.execute("SELECT to_regclass('public.ingest_runs')").fetchone()[0] is None:
            # A previous test destructively rebuilt the public schema and failed
            # before restoring it. Rebuild the migrated baseline rather than
            # letting this test run against an empty database: one broken test
            # must not decide the outcome of the next hundred. The warning keeps
            # the contamination visible instead of silently masking it.
            warnings.warn(
                "schema was missing at test setup; rebuilt from migrations after a "
                "destructive test left the shared database unprovisioned",
                UserWarning, stacklevel=2,
            )
            _run_manifest_migrations(migrated_postgres, "up")
            _ensure_runtime_objects(conn)
        _reset_db(conn)
        yield conn
        _reset_db(conn)
