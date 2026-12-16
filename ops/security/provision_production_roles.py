"""Production-safe least-privilege role provisioning for the tennis database.

This is the production equivalent of ``provision_isolated_roles.py``. It is
deliberately *not* the disposable-lab script:

* it refuses to run unless a real HALT is the current publication control state
  and no publication happened at/after it;
* it never creates or alters the schema objects it grants on. The derived
  checkpoint table must already exist and match the expected definition; the
  script verifies and refuses instead of running ``CREATE TABLE IF NOT EXISTS``
  against production;
* it refuses to silently change a SECURITY DEFINER function's effective
  privileges through an ownership transfer;
* every password is generated locally, written only to a restricted secret file
  and never printed, logged or passed on a command line;
* ownership transfer and grant application run in one transaction with a lock
  timeout, so a blocked table cannot leave a half-applied boundary;
* ``--apply`` is required to mutate; the default is a read-only plan.

Environment:
  TENNIS_OWNER_DSN        superuser or current-object-owner DSN (never printed)
  TENNIS_TARGET_DB        expected database name (binding guard)
  TENNIS_EXPECTED_HALT_AT exact HALT timestamp, e.g. 2026-12-02T12:51:06.838234+00:00
  TENNIS_SECRET_OUT       path for the generated JSON secret file (mode 600)

Usage:
  python ops/security/provision_production_roles.py                 # plan only
  python ops/security/provision_production_roles.py --apply
  python ops/security/provision_production_roles.py --verify-only
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg import sql

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from sports_edge_tennis.ops.credential_store import (  # noqa: E402
    load_secrets,
    persist_secrets,
    rotate_role_password,
)
from sports_edge_tennis.ops.security_roles import (  # noqa: E402
    APP_DELETE_TABLES,
    APP_INSERT_TABLES,
    APP_LOCK_ONLY_TABLES,
    APP_UPDATE_TABLES,
    DASHBOARD_ROLE,
    DASHBOARD_TABLES,
    OPTIONAL_LATER_TABLES,
    OWNER_ROLE,
    RESEARCH_ROLE,
    RESEARCH_TABLES,
    RolePlan,
    provision_roles,
)

# The owner-provisioned derived cache table. Verified, never created here.
CHECKPOINT_TABLE = "live_model_state_checkpoints"
CHECKPOINT_COLUMNS = {
    "checkpoint_key": "text",
    "state_schema_version": "text",
    "model_version": "text",
    "feature_version": "text",
    "checkpoint_cutoff": "timestamp with time zone",
    "checkpoint_created_at": "timestamp with time zone",
    "observation_count": "bigint",
    "payload": "bytea",
    "payload_sha256": "text",
    "payload_bytes": "bigint",
    "updated_at": "timestamp with time zone",
}


def _restrict(path: Path) -> None:
    if os.name == "nt":
        subprocess.run(
            ["icacls", str(path), "/inheritance:r",
             "/grant:r", f"{os.environ.get('USERNAME')}:F"],
            capture_output=True, check=False,
        )
    else:  # pragma: no cover - POSIX operator machines
        path.chmod(0o600)


@dataclass
class Gates:
    database: str
    server_version: str
    halt_action: str | None
    halt_at: str | None
    enable_after_halt: int
    publications_after_halt: int
    checkpoint_ready: bool
    security_definer: list[str]
    tables: set[str]

    @property
    def halt_ok(self) -> bool:
        return self.halt_action == "HALT" and self.enable_after_halt == 0 \
            and self.publications_after_halt == 0

    @property
    def ok(self) -> bool:
        return self.halt_ok and self.checkpoint_ready and not self.security_definer


def read_gates(conn: psycopg.Connection, expected_halt: datetime | None) -> Gates:
    server_version = conn.execute("SHOW server_version").fetchone()[0]
    database = conn.execute("SELECT current_database()").fetchone()[0]

    row = conn.execute(
        """
        SELECT action::text, created_at
        FROM publication_control_events
        ORDER BY created_at DESC, publication_control_event_id DESC
        LIMIT 1
        """
    ).fetchone()
    halt_action = row[0] if row else None
    halt_at = row[1] if row else None

    enable_after = 0
    publications_after = 0
    if halt_at is not None:
        enable_after = conn.execute(
            "SELECT count(*) FROM publication_control_events "
            "WHERE action='ENABLE' AND created_at >= %s", (halt_at,)
        ).fetchone()[0]
        publications_after = conn.execute(
            "SELECT count(*) FROM decisions WHERE published_at >= %s", (halt_at,)
        ).fetchone()[0]

    cols = conn.execute(
        """
        SELECT column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name=%s
        """, (CHECKPOINT_TABLE,),
    ).fetchall()
    actual = {name: (kind, nullable) for name, kind, nullable in cols}
    checkpoint_ready = bool(actual) and all(
        actual.get(name) == (kind, "NO") for name, kind in CHECKPOINT_COLUMNS.items()
    ) and conn.execute(
        "SELECT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid=%s::regclass "
        "AND contype='p')", (f"public.{CHECKPOINT_TABLE}",)
    ).fetchone()[0]

    secdef = [r[0] for r in conn.execute(
        "SELECT p.oid::regprocedure::text FROM pg_proc p "
        "JOIN pg_namespace n ON n.oid=p.pronamespace "
        "WHERE n.nspname='public' AND p.prosecdef"
    ).fetchall()]

    tables = {r[0] for r in conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public'"
    ).fetchall()}

    return Gates(database=database, server_version=server_version,
                 halt_action=halt_action,
                 halt_at=halt_at.isoformat() if halt_at else None,
                 enable_after_halt=enable_after,
                 publications_after_halt=publications_after,
                 checkpoint_ready=bool(checkpoint_ready),
                 security_definer=secdef, tables=tables)


def role_state(conn: psycopg.Connection, plan: RolePlan) -> dict:
    out = {}
    for label, name in (("owner", plan.owner), ("app", plan.app),
                        ("research", plan.research), ("dashboard", plan.dashboard)):
        row = conn.execute(
            "SELECT rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, "
            "rolreplication, rolbypassrls FROM pg_roles WHERE rolname=%s",
            (name,)).fetchone()
        out[label] = {
            "role": name,
            "exists": row is not None,
            "can_login": bool(row and row[0]),
            "superuser": bool(row and row[1]),
            "create_role": bool(row and row[2]),
            "create_db": bool(row and row[3]),
            "replication": bool(row and row[4]),
            "bypass_rls": bool(row and row[5]),
        } if row else {"role": name, "exists": False}
    return out


def privilege_probe(conn: psycopg.Connection, plan: RolePlan) -> dict:
    """Read-only grant inventory for the four roles (counts only)."""

    def table_privs(role: str) -> dict:
        rows = conn.execute(
            """
            SELECT privilege_type, count(*)
            FROM information_schema.role_table_grants
            WHERE grantee=%s AND table_schema='public'
            GROUP BY privilege_type ORDER BY 1
            """, (role,)).fetchall()
        return {priv: int(n) for priv, n in rows}

    return {role: table_privs(role) for role in
            (plan.app, plan.research, plan.dashboard)}


def provision(conn: psycopg.Connection, *, database: str, plan: RolePlan,
              passwords: dict[str, str] | None, transfer: bool) -> dict:
    # One transaction: a failure leaves no partial ownership/ACL boundary.
    conn.autocommit = False
    try:
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute("SET LOCAL statement_timeout = '120s'")
        report = provision_roles(
            conn,
            database=database,
            plan=plan,
            # Credentials are applied afterwards as SCRAM verifiers. Passing
            # None here guarantees no plaintext password reaches the server
            # statement, the statement log or an error context.
            owner_password=None,
            app_password=None,
            research_password=None,
            dashboard_password=None,
            transfer=transfer,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    return {
        "created": report.created,
        "ownership_statements": report.ownership_transferred,
        "app_grant_targets": report.app_tables,
        "research_tables": report.research_tables,
        "dashboard_tables": report.dashboard_tables,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="mutate")
    parser.add_argument("--verify-only", action="store_true", help="inspect only")
    parser.add_argument("--no-transfer", action="store_true",
                        help="leave object ownership with the current owner")
    args = parser.parse_args(argv)

    dsn = os.environ.get("TENNIS_OWNER_DSN")
    target = os.environ.get("TENNIS_TARGET_DB")
    expected_halt_raw = os.environ.get("TENNIS_EXPECTED_HALT_AT")
    secret_out = os.environ.get("TENNIS_SECRET_OUT")
    if not dsn or not target:
        print(json.dumps({"ok": False, "error": "TENNIS_OWNER_DSN and TENNIS_TARGET_DB required"}))
        return 2

    expected_halt = None
    if expected_halt_raw:
        expected_halt = datetime.fromisoformat(expected_halt_raw.replace("Z", "+00:00"))
        if expected_halt.tzinfo is None:
            print(json.dumps({"ok": False, "error": "expected HALT must be timezone aware"}))
            return 2

    plan = RolePlan()
    with psycopg.connect(dsn, autocommit=True) as conn:
        gates = read_gates(conn, expected_halt)
        if gates.database != target:
            print(json.dumps({"ok": False, "error": "database binding mismatch",
                              "expected": target, "actual": gates.database}))
            return 3
        result = {"ok": True, "gates": {
            "database": gates.database,
            "server_version": gates.server_version,
            "halt_action": gates.halt_action,
            "halt_at": gates.halt_at,
            "enable_after_halt": gates.enable_after_halt,
            "publications_after_halt": gates.publications_after_halt,
            "halt_ok": gates.halt_ok,
            "checkpoint_table_ready": gates.checkpoint_ready,
            "security_definer_functions": len(gates.security_definer),
            "public_tables": len(gates.tables),
        }}

        if expected_halt is not None and gates.halt_at != expected_halt.isoformat():
            print(json.dumps({"ok": False, "error": "HALT event does not match the "
                              "expected authorized timestamp",
                              "expected": expected_halt.isoformat(),
                              "actual": gates.halt_at}))
            return 3
        if not gates.ok:
            print(json.dumps({"ok": False, "error": "release gates failed",
                              "gates": result["gates"]}, indent=2))
            return 4

        missing = sorted(
            (APP_INSERT_TABLES | APP_UPDATE_TABLES | APP_DELETE_TABLES | APP_LOCK_ONLY_TABLES)
            - gates.tables - OPTIONAL_LATER_TABLES - {CHECKPOINT_TABLE})
        if missing:
            print(json.dumps({"ok": False, "error": "grant matrix references missing tables",
                              "missing": missing}))
            return 5

        if args.verify_only:
            result["roles"] = role_state(conn, plan)
            result["privileges"] = privilege_probe(conn, plan)
            print(json.dumps(result, indent=2))
            return 0

        if not args.apply:
            result["mode"] = "plan"
            result["roles"] = role_state(conn, plan)
            result["privileges"] = privilege_probe(conn, plan)
            result["planned"] = {
                "create_or_update": [plan.owner, plan.app, plan.research, plan.dashboard],
                "transfer_ownership": not args.no_transfer,
                "app_insert_tables": len(APP_INSERT_TABLES & gates.tables),
                "app_update_tables": len(APP_UPDATE_TABLES & gates.tables),
                "app_lock_only_tables": len(APP_LOCK_ONLY_TABLES & gates.tables),
                "app_delete_tables": len(APP_DELETE_TABLES & gates.tables),
                "research_tables": len(RESEARCH_TABLES & gates.tables),
                "dashboard_tables": len(DASHBOARD_TABLES & gates.tables),
                "ddl_executed": False,
                "checkpoint_table_created": False,
            }
            print(json.dumps(result, indent=2))
            return 0

        if not secret_out:
            print(json.dumps({"ok": False, "error": "--apply requires TENNIS_SECRET_OUT "
                              "so generated passwords are not lost"}))
            return 6

        secrets_path = Path(secret_out)
        existing: dict[str, str] = {}
        if secrets_path.exists():
            existing = load_secrets(secrets_path)
        passwords = {}
        for role in (plan.owner, plan.app, plan.research, plan.dashboard):
            passwords[role] = existing.get(role) or secrets.token_urlsafe(32)
        result["mode"] = "apply"
        result["password_action"] = {
            "reused_existing": sorted(r for r in passwords if r in existing),
            "generated_new": sorted(r for r in passwords if r not in existing),
        }
        # Roles are created/updated without a password, then each credential is
        # applied as a client-side SCRAM verifier so plaintext never reaches the
        # server, a statement log or an error context.
        result["provision"] = provision(conn, database=gates.database, plan=plan,
                                        passwords=None,
                                        transfer=not args.no_transfer)
        result["password_verifiers"] = {
            role: rotate_role_password(conn, role, password)
            for role, password in passwords.items()
        }
        result["roles"] = role_state(conn, plan)
        result["privileges"] = privilege_probe(conn, plan)

        persisted = persist_secrets(secrets_path, passwords)
        result["secret_file"] = persisted["path"]
        result["secret_file_acl"] = persisted["acl"]
        result["secret_file_protection"] = persisted["protection"]
        result["secret_fingerprints"] = persisted["fingerprints"]
        result["secret_file_note"] = "DPAPI at rest, ACL verified private before write"
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
