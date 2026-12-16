"""Provision the isolated least-privilege role boundary.

Reads credentials from the environment only. Never prints passwords or DSNs.

Required:
  TENNIS_OWNER_DSN       owner/superuser connection for the target database
  TENNIS_TARGET_DB       database name (for ownership/grants)

Optional (new labs only; existing roles keep their credential):
  TENNIS_OWNER_PASSWORD
  TENNIS_APP_PASSWORD
  TENNIS_RESEARCH_PASSWORD
  TENNIS_DASHBOARD_PASSWORD

Usage:
  python ops/security/provision_isolated_roles.py
  python ops/security/provision_isolated_roles.py --drop
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from sports_edge_tennis.ops.security_roles import (
    RolePlan,
    drop_roles,
    provision_checkpoint_table,
    provision_roles,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drop", action="store_true", help="remove non-owner roles")
    args = parser.parse_args(argv)
    dsn = os.environ.get("TENNIS_OWNER_DSN")
    database = os.environ.get("TENNIS_TARGET_DB")
    if not dsn or not database:
        print(json.dumps({"ok": False, "error": "owner DSN and target DB required"}))
        return 2
    plan = RolePlan()
    with psycopg.connect(dsn, autocommit=True) as conn:
        if args.drop:
            drop_roles(conn, plan)
            print(json.dumps({"ok": True, "dropped": [plan.app, plan.research,
                                                      plan.dashboard]}))
            return 0
        provision_checkpoint_table(conn)
        report = provision_roles(
            conn,
            database=database,
            plan=plan,
            owner_password=os.environ.get("TENNIS_OWNER_PASSWORD"),
            app_password=os.environ.get("TENNIS_APP_PASSWORD"),
            research_password=os.environ.get("TENNIS_RESEARCH_PASSWORD"),
            dashboard_password=os.environ.get("TENNIS_DASHBOARD_PASSWORD"),
            transfer=True,
        )
        # Metadata only: role names and counts, never credentials.
        print(
            json.dumps(
                {
                    "ok": True,
                    "database": database,
                    "roles": {
                        "owner": plan.owner,
                        "app": plan.app,
                        "research": plan.research,
                        "dashboard": plan.dashboard,
                    },
                    "created": report.created,
                    "ownership_statements": report.ownership_transferred,
                    "app_grant_targets": report.app_tables,
                    "research_tables": report.research_tables,
                    "dashboard_tables": report.dashboard_tables,
                },
                sort_keys=True,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
