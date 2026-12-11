"""Isolated backup and restore rehearsal for the tennis schema.

Creates two disposable databases (``tennis_backup_src``/``..._dst``), applies the
exact 0001-0024 migration manifest, provisions owner/runtime/research/dashboard
roles, seeds synthetic data, dumps with ``pg_dump -Fc``, restores into a second
database, and verifies schema, constraints, triggers, row counts, checkpoints,
HALT continuity and append-only behaviour.

Uses host PostgreSQL tools when available, or ``--container`` to run them inside
a disposable Docker container. Never points at a production database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import psycopg

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from sports_edge_tennis.live.oddspapi_bootstrap import (
    ensure_oddspapi_bookmaker_mappings,
)
from sports_edge_tennis.market.persistence import (
    ensure_market_policy_version_v2,
)
from sports_edge_tennis.ops.security_roles import (
    RolePlan,
    provision_checkpoint_table,
    provision_roles,
)
from sports_edge_tennis.runner.live_model_cache import save_checkpoint
from sports_edge_tennis.validation.runner_release_preflight import (
    inspect_runner_schema,
)

MANIFEST_PATH = Path(
    os.environ.get(
        "TENNIS_MIGRATION_MANIFEST",
        REPO_ROOT / "db/migrations/manifest.json",
    )
)
MANIFEST = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
HALT_AT = datetime(2026, 12, 2, 12, 51, 6, 838234, tzinfo=UTC)


def _utc(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 9, 15, hour, minute, tzinfo=UTC)


def _admin_base() -> str:
    dsn = os.environ.get("TEST_POSTGRES_DSN") or os.environ.get("DATABASE_URL")
    if not dsn:
        raise SystemExit("TEST_POSTGRES_DSN or DATABASE_URL is required")
    return dsn


def _with_db(dsn: str, dbname: str) -> str:
    from psycopg.conninfo import make_conninfo

    return make_conninfo(dsn, dbname=dbname)


def _role_dsn(base: str, dbname: str, user: str, password: str) -> str:
    from psycopg.conninfo import make_conninfo

    return make_conninfo(base, dbname=dbname, user=user, password=password)


def _ensure_roles(admin_base: str, plan: RolePlan, passwords: dict[str, str]) -> None:
    with psycopg.connect(admin_base, autocommit=True) as conn:
        for name, password in passwords.items():
            exists = conn.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (name,)
            ).fetchone()
            if not exists:
                conn.execute(
                    psycopg.sql.SQL(
                        "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                        "NOREPLICATION NOBYPASSRLS PASSWORD {}"
                    ).format(psycopg.sql.Identifier(name), psycopg.sql.Literal(password))
                )
            else:
                conn.execute(
                    psycopg.sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                        psycopg.sql.Identifier(name), psycopg.sql.Literal(password)
                    )
                )


def _recreate_database(admin_base: str, name: str, owner: str) -> None:
    if not name.startswith("tennis_backup_"):
        raise SystemExit(f"refusing to drop non-lab database: {name}")
    with psycopg.connect(admin_base, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname=%s AND pid <> pg_backend_pid()",
            (name,),
        )
        conn.execute(psycopg.sql.SQL("DROP DATABASE IF EXISTS {}").format(psycopg.sql.Identifier(name)))
        conn.execute(
            psycopg.sql.SQL("CREATE DATABASE {} OWNER {}").format(
                psycopg.sql.Identifier(name), psycopg.sql.Identifier(owner)
            )
        )


def _apply_migrations(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        for entry in MANIFEST["migrations"]:
            conn.execute((REPO_ROOT / entry["up"]).read_text(encoding="utf-8"))


def _seed(conn) -> tuple[int, int, int]:
    p1 = conn.execute(
        "INSERT INTO players (canonical_name) VALUES ('Backup P1') RETURNING player_id"
    ).fetchone()[0]
    p2 = conn.execute(
        "INSERT INTO players (canonical_name) VALUES ('Backup P2') RETURNING player_id"
    ).fetchone()[0]
    tournament = conn.execute(
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier)"
        " VALUES ('Backup Open', 'ATP_MAIN', 'ATP_250') RETURNING tournament_id"
    ).fetchone()[0]
    edition = conn.execute(
        "INSERT INTO tournament_editions (tournament_id, season_year, edition_name, surface)"
        " VALUES (%s, 2026, 'Backup Open 2026', 'HARD') RETURNING tournament_edition_id",
        (tournament,),
    ).fetchone()[0]
    match = conn.execute(
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO match_versions (match_id, player_1_id, player_2_id, match_start_at,"
        " tour_scope, competition_tier, surface, round_code, best_of_sets,"
        " qualifying_flag, match_status, source_observed_at, as_of)"
        " VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_250', 'HARD', 'R32', 3,"
        " FALSE, 'SCHEDULED', %s, %s)",
        (match, p1, p2, _utc(18), _utc(10), _utc(10)),
    )
    result_id = conn.execute(
        "INSERT INTO match_result_observations"
        " (match_id, outcome_status, winner_side, source_observed_at, as_of)"
        " VALUES (%s, 'COMPLETED', 1, %s, %s)"
        " RETURNING match_result_observation_id",
        (match, _utc(20), _utc(20)),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO match_stat_observations"
        " (match_id, player_id, source_system, source_record_id, observation_kind,"
        " source_observed_at, as_of)"
        " VALUES (%s, %s, 'API_TENNIS', 'backup-stat-1', 'RAW_SOURCE', %s, %s)",
        (match, p1, _utc(10), _utc(10)),
    )

    run = conn.execute(
        "INSERT INTO prediction_runs (run_status, as_of, started_at,"
        " prediction_contract_version) VALUES ('RUNNING', %s, %s,"
        " 'predictive_agent_result_v1') RETURNING prediction_run_id",
        (_utc(10), _utc(10)),
    ).fetchone()[0]
    from sports_edge_tennis.agents.contracts import AGENT_PROBABILITY_REPRESENTATIONS

    with conn.transaction():
        conn.execute("SET CONSTRAINTS fk_predictions_prediction_run_finalization DEFERRED")
        conn.execute(
            "INSERT INTO prediction_run_targets (prediction_run_id, match_id) VALUES (%s, %s)",
            (run, match),
        )
        for agent in (
            "AGENT_1_SURFACE_ELO",
            "AGENT_2_HIERARCHICAL_MARKOV",
            "AGENT_3_INTRANSITIVITY",
        ):
            config = conn.execute(
                "INSERT INTO agent_config_versions (agent_code, config_version,"
                " model_version, feature_version, parameter_schema_version, config_payload)"
                " VALUES (%s, %s, 'm1', 'f1', 'params-v1', '{\"backup\": true}'::jsonb)"
                " RETURNING agent_config_version_id",
                (agent, f"backup-{agent.lower()}"),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO predictions (match_id, prediction_run_id,"
                " agent_config_version_id, agent_code, prediction_status, selection_side,"
                " win_probability, model_version, feature_version, as_of,"
                " prediction_locked_at, probability_representation)"
                " VALUES (%s, %s, %s, %s, 'PREDICTED', 1, 0.600000, 'm1', 'f1',"
                " %s, %s, %s)",
                (
                    match,
                    run,
                    config,
                    agent,
                    _utc(10),
                    _utc(10, 30),
                    AGENT_PROBABILITY_REPRESENTATIONS[agent],
                ),
            )
        conn.execute(
            "UPDATE prediction_runs SET run_status='COMPLETED',"
            " prediction_finalized_at=%s, ended_at=%s WHERE prediction_run_id=%s",
            (_utc(10, 30), _utc(10, 35), run),
        )

    decision = conn.execute(
        "INSERT INTO decisions (match_id, prediction_run_id, signal_type, decision_status,"
        " reason_code, market_type, selection_type, selection_side, consensus_probability,"
        " consensus_fair_odds, market_decimal_price, sharp_reference_price,"
        " price_source_system, price_bookmaker_code, devig_method, devig_fair_odds,"
        " edge_pct, min_acceptable_odds, active_agent_count, model_version,"
        " feature_version, as_of, prediction_locked_at, created_at, published_at)"
        " VALUES (%s, %s, 'TYPE_A_MODEL_EDGE', 'BET', 'NONE', 'MATCH_WINNER',"
        " 'PLAYER_1', 1, 0.600000, 2.0, 2.2, 2.0, 'SOFT', 'BOOK_A', 'POWER',"
        " 2.0, 0.100000, 2.0, 3, 'm1', 'f1', %s, %s, %s, %s) RETURNING decision_id",
        (match, run, _utc(10), _utc(10, 30), _utc(10, 31), _utc(10, 32)),
    ).fetchone()[0]
    prediction_id = conn.execute(
        "SELECT prediction_id FROM predictions WHERE prediction_run_id=%s"
        " AND agent_code='AGENT_1_SURFACE_ELO'",
        (run,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO decision_agents (decision_id, prediction_run_id, match_id,"
        " prediction_id, agent_code, participation_status, proposed_selection_side,"
        " proposed_probability)"
        " VALUES (%s, %s, %s, %s, 'AGENT_1_SURFACE_ELO', 'ACTIVE', 1, 0.600000)",
        (decision, run, match, prediction_id),
    )
    conn.execute(
        "INSERT INTO decision_settlements (decision_id, match_result_observation_id,"
        " settlement_status, settled_at, settlement_notes)"
        " VALUES (%s, %s, 'WON', %s, 'synthetic backup rehearsal')",
        (decision, result_id, _utc(21)),
    )
    conn.execute(
        "INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code, market_type,"
        " selection_type, decimal_price, market_status, source_snapshot_id,"
        " source_record_hash, source_observed_at, as_of, ingested_at)"
        " VALUES (%s, 'SHARP', 'PINNACLE', 'MATCH_WINNER', 'PLAYER_1', 2.0, 'OPEN',"
        " 'bk-sharp-1', 'bk-sharp-hash-1', %s, %s, %s)",
        (match, _utc(10, 40), _utc(10, 40), _utc(10, 40)),
    )
    conn.execute(
        "INSERT INTO data_health_checks (source_system, dataset_name, checked_at,"
        " freshness_state, status, notes)"
        " VALUES ('BACKUP_REHEARSAL', 'synthetic', %s, 'UNKNOWN', 'ERROR', 'synthetic')",
        (_utc(9),),
    )
    conn.execute(
        "INSERT INTO oddspapi_request_ledger (requested_at, billing_month, endpoint,"
        " bookmaker, tournament_chunk_size, request_purpose, classification,"
        " attempt_status, retry_sequence)"
        " VALUES (%s, '2026-12', '/v4/odds-by-tournaments', 'pinnacle+30', 5,"
        " 'DIAGNOSTIC', 'DIAGNOSTIC', 'SUCCESS', 0)",
        (_utc(9, 15),),
    )
    conn.execute(
        "INSERT INTO oddspapi_event_identity_cache (canonical_match_id, sportradar_event_id,"
        " oddspapi_event_id, betradar_id, oddspapi_tournament_id, player_orientation,"
        " resolution_status, scheduled_start, resolved_at, last_verified_at)"
        " VALUES (%s, 'sr-1', 'od-1', 'br-1', 77, 'DIRECT', 'EXACT', %s, %s, %s)",
        (match, _utc(18), _utc(9), _utc(9, 5)),
    )
    if conn.execute(
        "SELECT to_regclass('public.oddspapi_event_identity_history') IS NOT NULL"
    ).fetchone()[0]:
        conn.execute(
            "INSERT INTO oddspapi_event_identity_history (canonical_match_id,"
            " sportradar_event_id, oddspapi_event_id, betradar_id, oddspapi_tournament_id,"
            " player_orientation, resolution_status, scheduled_start, resolved_at,"
            " last_verified_at, event_type)"
            " VALUES (%s, 'sr-1', 'od-1', 'br-1', 77, 'DIRECT', 'EXACT', %s, %s, %s, 'UPSERTED')",
            (match, _utc(18), _utc(9), _utc(9, 5)),
        )
    conn.execute(
        "INSERT INTO publication_control_events (action, source, reason, created_at)"
        " VALUES ('HALT', 'SYSTEM', 'synthetic backup rehearsal halt', %s)",
        (HALT_AT,),
    )
    if conn.execute(
        "SELECT to_regclass('public.prediction_feature_snapshots') IS NOT NULL"
    ).fetchone()[0]:
        conn.execute(
            "INSERT INTO prediction_feature_snapshots (prediction_id, prediction_run_id,"
            " match_id, match_version_id, agent_config_version_id, agent_code,"
            " player_1_id, player_2_id, surface, identity_complete, surface_known,"
            " main_draw_verified, model_version, feature_version, as_of,"
            " prediction_locked_at)"
            " SELECT p.prediction_id, p.prediction_run_id, p.match_id, mv.match_version_id,"
            " p.agent_config_version_id, p.agent_code, mv.player_1_id, mv.player_2_id,"
            " mv.surface, FALSE, FALSE, FALSE, p.model_version, p.feature_version,"
            " p.as_of, p.prediction_locked_at"
            " FROM predictions p JOIN match_versions mv ON mv.match_id = p.match_id"
            " WHERE p.prediction_run_id = %s"
            " AND p.agent_code = 'AGENT_1_SURFACE_ELO' LIMIT 1",
            (run,),
        )
    return match, run, decision


def _snapshot(conn) -> dict:
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1"
        )
    ]
    counts = {}
    for table in tables:
        counts[table] = conn.execute(
            psycopg.sql.SQL("SELECT count(*) FROM public.{}").format(
                psycopg.sql.Identifier(table)
            )
        ).fetchone()[0]

    def fingerprint(query: str) -> str:
        rows = [list(map(str, row)) for row in conn.execute(query).fetchall()]
        return hashlib.sha256(
            json.dumps(rows, separators=(",", ":"), sort_keys=False).encode()
        ).hexdigest()

    schema = {
        "columns": fingerprint(
            "SELECT table_name,column_name,data_type,is_nullable,column_default"
            " FROM information_schema.columns WHERE table_schema='public'"
            " ORDER BY table_name,ordinal_position"
        ),
        "constraints": fingerprint(
            "SELECT conrelid::regclass::text,conname,contype,pg_get_constraintdef(c.oid)"
            " FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace"
            " WHERE n.nspname='public' ORDER BY 1,2"
        ),
        "triggers": fingerprint(
            "SELECT tgrelid::regclass::text,tgname,pg_get_triggerdef(t.oid),tgenabled"
            " FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid"
            " JOIN pg_namespace n ON n.oid=c.relnamespace"
            " WHERE n.nspname='public' AND NOT t.tgisinternal ORDER BY 1,2"
        ),
        "indexes": fingerprint(
            "SELECT tablename,indexname,indexdef FROM pg_indexes"
            " WHERE schemaname='public' ORDER BY tablename,indexname"
        ),
        "functions": fingerprint(
            "SELECT p.oid::regprocedure::text,md5(p.prosrc) FROM pg_proc p"
            " JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'"
            " ORDER BY 1"
        ),
    }
    checkpoint = conn.execute(
        "SELECT checkpoint_key,payload_sha256,payload_bytes,observation_count,"
        " checkpoint_cutoff FROM live_model_state_checkpoints ORDER BY 1"
    ).fetchall()
    halt = conn.execute(
        "SELECT action::text,source::text,reason,created_at FROM publication_control_events"
        " ORDER BY created_at,publication_control_event_id"
    ).fetchall()
    return {
        "tables": len(tables),
        "rows": counts,
        "row_total": sum(counts.values()),
        "schema": schema,
        "checkpoints": [
            [
                row[0],
                str(row[1]),
                str(row[2]),
                str(row[3]),
                row[4].astimezone(UTC).isoformat(),
            ]
            for row in checkpoint
        ],
        "control_events": [
            [row[0], row[1], row[2], row[3].astimezone(UTC).isoformat()]
            for row in halt
        ],
    }


def _tool(tool: str, container: str | None) -> list[str]:
    if container:
        return ["docker", "exec", container, tool]
    resolved = shutil.which(tool)
    if not resolved:
        raise SystemExit(f"{tool} is required on PATH or use --container")
    return [resolved]


def _run(cmd: list[str], *, stdin=None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, check=True, capture_output=True, text=True, input=stdin
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", help="run pg_dump/pg_restore inside this container")
    parser.add_argument("--keep", action="store_true", help="keep the two lab databases")
    parser.add_argument("--json-out", help="write the report JSON to this path")
    args = parser.parse_args(argv)

    admin_base = _admin_base()
    plan = RolePlan()
    passwords = {
        plan.owner: os.environ.get("TENNIS_OWNER_PASSWORD") or uuid.uuid4().hex,
        plan.app: os.environ.get("TENNIS_APP_PASSWORD") or uuid.uuid4().hex,
        plan.research: os.environ.get("TENNIS_RESEARCH_PASSWORD") or uuid.uuid4().hex,
        plan.dashboard: os.environ.get("TENNIS_DASHBOARD_PASSWORD") or uuid.uuid4().hex,
    }
    src, dst = "tennis_backup_src", "tennis_backup_dst"
    _ensure_roles(admin_base, plan, passwords)
    _recreate_database(admin_base, src, plan.owner)
    _recreate_database(admin_base, dst, plan.owner)

    src_dsn = _with_db(admin_base, src)
    dst_dsn = _with_db(admin_base, dst)
    started = time.time()
    _apply_migrations(src_dsn)
    with psycopg.connect(src_dsn, autocommit=True) as conn:
        provision_checkpoint_table(conn)
    with psycopg.connect(_with_db(admin_base, src), autocommit=True) as conn:
        provision_roles(conn, database=src, plan=plan, transfer=True)
    with psycopg.connect(src_dsn, autocommit=True) as conn:
        ensure_market_policy_version_v2(conn)
        ensure_oddspapi_bookmaker_mappings(conn)
        match, run, decision = _seed(conn)
        save_checkpoint(
            conn,
            checkpoint_key="BACKUP_REHEARSAL",
            model_version="m1",
            feature_version="f1",
            checkpoint_cutoff=_utc(10, 30),
            observation_count=3,
            payload=b"backup-rehearsal-payload",
        )
    with psycopg.connect(src_dsn, autocommit=True) as conn:
        before = _snapshot(conn)

    dump_dir = Path(tempfile.mkdtemp(prefix="tennis_backup_"))
    dump_name = "tennis_backup_rehearsal.dump"
    inside = f"/tmp/{dump_name}"
    dump_started = time.time()
    if args.container:
        dump_cmd = _tool("pg_dump", args.container) + [
            "-U",
            "postgres",
            "-Fc",
            "-d",
            src,
            "-f",
            inside,
        ]
    else:
        dump_cmd = _tool("pg_dump", None) + [
            "-Fc",
            "-d",
            _with_db(admin_base, src),
            "-f",
            str(dump_dir / dump_name),
        ]
    _run(dump_cmd)
    dump_seconds = round(time.time() - dump_started, 3)
    if args.container:
        _run(["docker", "cp", f"{args.container}:{inside}", str(dump_dir / dump_name)])
    dump_bytes = (dump_dir / dump_name).stat().st_size
    dump_sha = hashlib.sha256((dump_dir / dump_name).read_bytes()).hexdigest()

    restore_started = time.time()
    if args.container:
        restore_cmd = _tool("pg_restore", args.container) + [
            "-U",
            "postgres",
            "-d",
            dst,
            inside,
        ]
    else:
        restore_cmd = _tool("pg_restore", None) + [
            "-d",
            _with_db(admin_base, dst),
            str(dump_dir / dump_name),
        ]
    _run(restore_cmd)
    restore_seconds = round(time.time() - restore_started, 3)

    with psycopg.connect(dst_dsn, autocommit=True) as conn:
        after = _snapshot(conn)

    # Append-only enforcement must survive restore. Mutations are rolled back.
    with psycopg.connect(dst_dsn, autocommit=True) as conn:
        immutable = {}
        present = {
            r[0]
            for r in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname='public'"
            )
        }
        probes = {
            "predictions_update": ("predictions", "UPDATE predictions SET win_probability = 0.1"),
            "decisions_delete": ("decisions", "DELETE FROM decisions"),
            "control_event_update": (
                "publication_control_events",
                "UPDATE publication_control_events SET reason = 'x'",
            ),
            "identity_history_delete": (
                "oddspapi_event_identity_history",
                "DELETE FROM oddspapi_event_identity_history",
            ),
        }
        for name, (table, statement) in probes.items():
            if table not in present:
                immutable[name] = "ABSENT"
                continue
            try:
                with conn.transaction(force_rollback=True):
                    conn.execute(statement)
                immutable[name] = "NOT_ENFORCED"
            except psycopg.Error:
                immutable[name] = "ENFORCED"

    # Runtime/research/dashboard login boundaries after restore.
    app_dsn = _role_dsn(admin_base, dst, plan.app, passwords[plan.app])
    research_dsn = _role_dsn(admin_base, dst, plan.research, passwords[plan.research])
    dashboard_dsn = _role_dsn(admin_base, dst, plan.dashboard, passwords[plan.dashboard])
    with psycopg.connect(app_dsn, autocommit=True) as conn:
        preflight = inspect_runner_schema(conn, expected_halt_since=HALT_AT)
        app_can_select = conn.execute(
            "SELECT has_table_privilege(current_user, 'predictions', 'SELECT')"
        ).fetchone()[0]
        app_cannot_ddl = not conn.execute(
            "SELECT has_schema_privilege(current_user, 'public', 'CREATE')"
        ).fetchone()[0]
        app_evidence_insert = conn.execute(
            "SELECT has_table_privilege(current_user, "
            "'private_agent2_input_evidence', 'INSERT')"
        ).fetchone()[0]
        app_dispute_insert = conn.execute(
            "SELECT has_table_privilege(current_user, "
            "'private_settlement_dispute_events', 'INSERT')"
        ).fetchone()[0]
        app_counter_select = conn.execute(
            "SELECT has_table_privilege(current_user, "
            "'input_generation_revisions', 'SELECT')"
        ).fetchone()[0]
        app_counter_update = conn.execute(
            "SELECT has_table_privilege(current_user, "
            "'input_generation_revisions', 'UPDATE')"
        ).fetchone()[0]
        app_lock_execute = conn.execute(
            "SELECT has_function_privilege(current_user, "
            "'public.lock_input_generation_revisions()', 'EXECUTE')"
        ).fetchone()[0]
        from sports_edge_tennis.validation.reference_generation_revision import (
            capture_reference_generation,
            guarded_reference_write,
        )

        restricted_token = capture_reference_generation(
            conn, recovery_epoch="rollback-rehearsal-epoch"
        )
        with guarded_reference_write(
            conn, restricted_token, recovery_epoch="rollback-rehearsal-epoch"
        ):
            pass
        restricted_guard_executes = True
        try:
            conn.execute(
                "UPDATE input_generation_revisions SET revision = revision + 1 "
                "WHERE relation_name = 'players'"
            )
            restricted_counter_mutation_denied = False
        except psycopg.errors.InsufficientPrivilege:
            restricted_counter_mutation_denied = True
    with psycopg.connect(research_dsn, autocommit=True) as conn:
        research_rows = conn.execute("SELECT count(*) FROM predictions").fetchone()[0]
        research_evidence_select = conn.execute(
            "SELECT has_table_privilege(current_user, "
            "'private_agent2_input_evidence', 'SELECT')"
        ).fetchone()[0]
        research_evidence_insert = conn.execute(
            "SELECT has_table_privilege(current_user, "
            "'private_agent2_input_evidence', 'INSERT')"
        ).fetchone()[0]
    with psycopg.connect(dashboard_dsn, autocommit=True) as conn:
        dashboard_rows = conn.execute("SELECT count(*) FROM decisions").fetchone()[0]

    checks = {
        "schema_columns_equal": before["schema"]["columns"] == after["schema"]["columns"],
        "constraints_equal": before["schema"]["constraints"] == after["schema"]["constraints"],
        "triggers_equal": before["schema"]["triggers"] == after["schema"]["triggers"],
        "indexes_equal": before["schema"]["indexes"] == after["schema"]["indexes"],
        "functions_equal": before["schema"]["functions"] == after["schema"]["functions"],
        "row_counts_equal": before["rows"] == after["rows"],
        "checkpoints_equal": before["checkpoints"] == after["checkpoints"],
        "halt_continuity": (
            before["control_events"] == after["control_events"]
            and any(
                event[0] == "HALT"
                and event[1] == "SYSTEM"
                and event[3].startswith("2026-12-02T12:51:06.838234")
                for event in after["control_events"]
            )
            and not any(event[0] == "ENABLE" for event in after["control_events"])
        ),
        "immutability_enforced": all(
            value in {"ENFORCED", "ABSENT"} for value in immutable.values()
        ),
        "preflight_ready": preflight["sentinels_ready"]
        and preflight["halt_window"]["ready"]
        and preflight["runtime_role_restricted"],
        "app_select_restored": app_can_select and app_cannot_ddl,
        "private_evidence_runtime_insert": bool(app_evidence_insert and app_dispute_insert),
        "generation_counter_runtime_select_only": bool(app_counter_select and not app_counter_update),
        "generation_lock_function_executable": bool(app_lock_execute),
        "restricted_generation_guard_executes": bool(restricted_guard_executes),
        "restricted_counter_mutation_denied": bool(restricted_counter_mutation_denied),
        "private_evidence_research_select_only": bool(
            research_evidence_select and not research_evidence_insert
        ),
        "research_reads": research_rows >= 1,
        "dashboard_reads": dashboard_rows >= 1,
    }
    report = {
        "ok": all(checks.values()),
        "checks": checks,
        "tables": after["tables"],
        "row_total": after["row_total"],
        "checkpoint_rows": len(after["checkpoints"]),
        "control_events": len(after["control_events"]),
        "immutable": immutable,
        "preflight": {
            "sentinels_ready": preflight["sentinels_ready"],
            "reference_data_ready": preflight["reference_data_ready"],
            "halt_window_ready": preflight["halt_window"]["ready"],
            "runtime_role_restricted": preflight["runtime_role_restricted"],
            "startup_ddl_free_verified": preflight["startup_ddl_free_verified"],
            "release_authorized": preflight["release_authorized"],
        },
        "dump_bytes": dump_bytes,
        "dump_sha256": dump_sha,
        "dump_seconds": dump_seconds,
        "restore_seconds": restore_seconds,
        "total_seconds": round(time.time() - started, 3),
        "source_db": src,
        "restore_db": dst,
        "synthetic_ids": {"match": match, "prediction_run": run, "decision": decision},
        "production_data_used": False,
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    if not args.keep:
        for name in (dst, src):
            with psycopg.connect(admin_base, autocommit=True) as conn:
                conn.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname=%s AND pid <> pg_backend_pid()",
                    (name,),
                )
                conn.execute(
                    psycopg.sql.SQL("DROP DATABASE IF EXISTS {}").format(
                        psycopg.sql.Identifier(name)
                    )
                )
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
