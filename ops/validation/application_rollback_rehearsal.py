"""Application rollback rehearsal against a forward-migrated database.

Application rollback is by revision, not by database downgrade. The additive
``0027``-``0029`` relations must be ignored by the previous application
revision while canonical history, the HALT control event and the derived model
checkpoint remain intact.

This command builds a disposable database with the *current* migration manifest,
then executes the *previous* revision's real modules from a checked-out source
tree in a subprocess. It verifies that revision imports, reads the existing
schema, observes the HALT and leaves schema and row counts unchanged. It never
touches a production database and never writes application rows.

    python ops/validation/application_rollback_rehearsal.py \
        --admin-dsn postgresql://postgres:postgres@127.0.0.1:55442/rc_dec11_suite \
        --previous-source C:\\dev\\rc-dec11-rollback \
        --json-out docs/operations/evidence/.../application-rollback.json

Exit 0 when every check passes, 2 on refusal or a failed check.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = json.loads((ROOT / "db" / "migrations" / "manifest.json").read_text("utf-8"))
DB_NAME = "tennis_rollback_probe"
HALT_AT = datetime(2026, 12, 2, 12, 51, 6, 838234, tzinfo=UTC)

PROBE = r"""
import json
import sys
import psycopg

import sports_edge_tennis
from sports_edge_tennis.dashboard import app as dashboard
from sports_edge_tennis.publication_control import load_publication_control_state

dsn = sys.argv[1]
result = {"package": sports_edge_tennis.__file__}
with psycopg.connect(dsn, autocommit=True) as conn:
    state = load_publication_control_state(conn)
    result["control"] = {
        "enabled": state.enabled,
        "action": state.action,
        "source": state.source,
        "created_at": state.created_at.isoformat() if state.created_at else None,
    }
    result["counts"] = {
        table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in (
            "players", "matches", "match_versions", "predictions",
            "decisions", "live_model_state_checkpoints",
        )
    }
    result["dashboard_title"] = dashboard.app.title
    # Previous-revision read paths select these canonical columns. A failure
    # here means the additive schema broke the rollback target.
    conn.execute(
        "SELECT decision_id, decision_status, published_at FROM decisions LIMIT 1"
    ).fetchall()
    conn.execute(
        "SELECT match_version_id, match_start_at FROM match_versions LIMIT 1"
    ).fetchall()
    conn.execute(
        "SELECT prediction_id, agent_code FROM predictions LIMIT 1"
    ).fetchall()
print(json.dumps(result, sort_keys=True))
"""


def _snapshot(conn) -> dict[str, object]:
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1"
        )
    ]
    counts = {
        table: conn.execute(
            sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(table))
        ).fetchone()[0]
        for table in tables
    }
    columns = [
        list(map(str, row))
        for row in conn.execute(
            "SELECT table_name, column_name, data_type, is_nullable "
            "FROM information_schema.columns WHERE table_schema='public' "
            "ORDER BY table_name, ordinal_position"
        )
    ]
    return {"tables": tables, "counts": counts, "columns": columns}


def _recreate(admin_dsn: str) -> None:
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname=%s AND pid <> pg_backend_pid()",
            (DB_NAME,),
        )
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(DB_NAME)))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB_NAME)))


def _apply(conn) -> None:
    for entry in MANIFEST["migrations"]:
        conn.execute((ROOT / entry["up"]).read_text("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--admin-dsn",
        default=os.environ.get("TEST_POSTGRES_DSN") or os.environ.get("DATABASE_URL"),
    )
    parser.add_argument("--previous-source", required=True)
    parser.add_argument("--json-out")
    args = parser.parse_args(argv)
    if not args.admin_dsn:
        parser.error("--admin-dsn or TEST_POSTGRES_DSN is required")

    previous_src = Path(args.previous_source).resolve() / "src"
    if not (previous_src / "sports_edge_tennis" / "publication_control.py").is_file():
        parser.error(f"not a previous source checkout: {previous_src}")

    _recreate(args.admin_dsn)
    dsn = make_conninfo(args.admin_dsn, dbname=DB_NAME)
    with psycopg.connect(dsn, autocommit=True) as conn:
        _apply(conn)
        from sports_edge_tennis.runner.live_model_cache import (
            ensure_live_model_checkpoint_table,
        )
        from sports_edge_tennis.publication_control import halt_publication

        ensure_live_model_checkpoint_table(conn)
        halt_publication(
            conn,
            source="SYSTEM",
            reason="application rollback rehearsal halt",
            created_at=HALT_AT,
        )
        before = _snapshot(conn)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(previous_src) + os.pathsep + env.get("PYTHONPATH", "")
    with tempfile.TemporaryDirectory(prefix="tennis_rollback_") as tmp:
        script = Path(tmp) / "probe.py"
        script.write_text(PROBE, encoding="utf-8")
        completed = subprocess.run(
            [sys.executable, str(script), dsn],
            capture_output=True,
            text=True,
            env=env,
        )

    with psycopg.connect(dsn, autocommit=True) as conn:
        after = _snapshot(conn)

    probe = json.loads(completed.stdout) if completed.returncode == 0 else None
    checks = {
        "previous_process_succeeded": completed.returncode == 0,
        "previous_package_loaded": bool(
            probe and str(previous_src).lower() in probe["package"].lower()
        ),
        "halt_observed": bool(
            probe
            and probe["control"]["action"] == "HALT"
            and probe["control"]["enabled"] is False
        ),
        "previous_read_paths_ok": probe is not None,
        "dashboard_imported": bool(probe and probe["dashboard_title"]),
        "schema_unchanged": before["tables"] == after["tables"]
        and before["columns"] == after["columns"],
        "row_counts_unchanged": before["counts"] == after["counts"],
        "evidence_tables_present": {
            "private_agent2_input_evidence",
            "private_settlement_dispute_events",
            "input_generation_revisions",
        }.issubset(set(after["tables"])),
    }
    report = {
        "ok": all(checks.values()),
        "checks": checks,
        "previous_source": str(previous_src),
        "database": DB_NAME,
        "migration_head": MANIFEST["migrations"][-1]["version"],
        "previous_package": probe["package"] if probe else None,
        "previous_control": probe["control"] if probe else None,
        "previous_counts": probe["counts"] if probe else None,
        "stderr": completed.stderr[-2000:],
        "production_data_used": False,
        "note": (
            "Additive evidence tables are ignored by the previous revision; "
            "the database is not downgraded."
        ),
    }
    print(json.dumps(report, indent=2, sort_keys=True))
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    with psycopg.connect(args.admin_dsn, autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(DB_NAME))
        )
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
