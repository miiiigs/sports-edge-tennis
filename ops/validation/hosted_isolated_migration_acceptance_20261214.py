"""Hosted isolated migration acceptance for migrations 0031 and 0032.

Targets ONLY the pre-existing, non-canonical hosted ``Postgres`` service
(database ``tennis_db``), never the canonical production database ``railway`` on
``Postgres-Sdqz``. The script refuses non-disposable production names, records
the starting schema before DDL, applies the manifest through 0030, exercises
0031/0032 upgrade and rollback compatibility, provisions the restricted roles,
and verifies restricted-role writes to ``acquisition_pending`` plus the runner
startup preflight with HALT preserved.

Run through the hosted service variable binding, e.g.:

    railway run --service Postgres --environment production -- \
        python ops/validation/hosted_isolated_migration_acceptance_20261214.py \
        --evidence docs/operations/evidence/live_verification_20261214/hosted_isolated_migration_acceptance.json
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
MANIFEST = ROOT / "db" / "migrations" / "manifest.json"
STRIPPED = (
    "ALTER TYPE competition_tier\n"
    "    ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500';\n"
)


def _dsn() -> str:
    explicit = os.environ.get("TEST_POSTGRES_DSN")
    if explicit:
        return explicit
    host = os.environ.get("RAILWAY_TCP_PROXY_DOMAIN")
    port = os.environ.get("RAILWAY_TCP_PROXY_PORT")
    user = os.environ.get("POSTGRES_USER")
    password = os.environ.get("POSTGRES_PASSWORD")
    dbname = os.environ.get("POSTGRES_DB")
    if not all((host, port, user, password, dbname)):
        raise RuntimeError("isolated hosted database variables unavailable")
    return psycopg.conninfo.make_conninfo(
        host=host, port=int(port), user=user, password=password,
        dbname=dbname, connect_timeout=10,
    )


def _with_user(dsn: str, user: str, password: str) -> str:
    params = psycopg.conninfo.conninfo_to_dict(dsn)
    params.update(user=user, password=password)
    return psycopg.conninfo.make_conninfo(**params)


def _entries() -> list[dict[str, str]]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["migrations"]


def _apply(conn, relative: str) -> float:
    text = (ROOT / relative).read_text(encoding="utf-8").replace(STRIPPED, "")
    started = perf_counter()
    conn.execute(text)
    return round((perf_counter() - started) * 1000, 2)


def _tables(conn) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public'"
    ).fetchall()}


def _column(conn):
    return conn.execute(
        """SELECT is_nullable, column_default
           FROM information_schema.columns
           WHERE table_schema='public' AND table_name='market_policy_versions'
             AND column_name='odds_two_sided_required'"""
    ).fetchone()


def _seed_match(conn) -> int:
    p1 = conn.execute(
        "INSERT INTO players(canonical_name) VALUES ('Isolated Hosted P1') RETURNING player_id"
    ).fetchone()[0]
    p2 = conn.execute(
        "INSERT INTO players(canonical_name) VALUES ('Isolated Hosted P2') RETURNING player_id"
    ).fetchone()[0]
    tour = conn.execute(
        "INSERT INTO tournaments(canonical_name,tour_scope,competition_tier) "
        "VALUES ('Isolated Hosted Open','ATP_MAIN','ATP_250') RETURNING tournament_id"
    ).fetchone()[0]
    edition = conn.execute(
        "INSERT INTO tournament_editions(tournament_id,season_year,edition_name,surface) "
        "VALUES (%s,2026,'Isolated Hosted 2026','HARD') RETURNING tournament_edition_id",
        (tour,),
    ).fetchone()[0]
    match = conn.execute(
        "INSERT INTO matches(tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition,),
    ).fetchone()[0]
    return match


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True)
    args = parser.parse_args(argv)
    dsn = _dsn()
    entries = _entries()
    by_version = {entry["version"]: entry for entry in entries}
    report: dict = {"generated_at": datetime.now(UTC).isoformat()}

    with psycopg.connect(dsn, autocommit=True) as conn:
        identity = conn.execute(
            """SELECT current_user, current_database(), current_setting('server_version'),
                      (SELECT rolsuper FROM pg_roles WHERE rolname=current_user),
                      coalesce(inet_server_port(),0)"""
        ).fetchone()
        database = identity[1]
        if database in ("railway", "postgres") or "sdqz" in database.lower():
            raise RuntimeError("refusing canonical/production database")
        if database != "tennis_db" and not any(
            hint in database.lower() for hint in ("disposable", "test", "scratch", "sandbox")
        ):
            raise RuntimeError("refusing non-isolated database name")
        report["identity"] = {
            "current_user": identity[0],
            "current_database": database,
            "server_version": identity[2],
            "current_role_superuser": bool(identity[3]),
        }
        starting_tables = _tables(conn)
        report["starting_schema"] = {
            "public_tables": len(starting_tables),
            "table_names_sample": sorted(starting_tables)[:10],
            "0031_column_present": _column(conn) is not None,
            "0032_table_present": "acquisition_pending" in starting_tables,
        }
        if starting_tables:
            raise RuntimeError("expected an empty isolated starting schema")

        report["pre_candidate_forward"] = []
        for entry in entries:
            if entry["version"] > "0030":
                break
            elapsed = _apply(conn, entry["up"])
            report["pre_candidate_forward"].append(
                {"version": entry["version"], "ms": elapsed})
        conn.execute(
            "ALTER TYPE competition_tier ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500'"
        )
        tables_0030 = _tables(conn)
        report["schema_at_0030"] = {
            "public_tables": len(tables_0030),
            "0030_source_stat_receipt_state_present":
                "source_stat_receipt_state" in tables_0030,
            "0030_input_generation_revisions_present":
                "input_generation_revisions" in tables_0030,
            "0031_column_present": _column(conn) is not None,
            "0032_table_present": "acquisition_pending" in tables_0030,
        }
        if report["schema_at_0030"]["0030_source_stat_receipt_state_present"] is not True:
            raise RuntimeError("pre-0031 base schema was not at 0030")
        if _column(conn) is not None or "acquisition_pending" in tables_0030:
            raise RuntimeError("0031/0032 objects unexpectedly present before applying")

        # Seed history before the additive candidates; it must survive cycle.
        conn.execute(
            """INSERT INTO market_policy_versions
               (policy_key, policy_version, atp_main_min_edge_pct, challenger_min_edge_pct,
                long_price_threshold, long_price_min_edge_pct, default_devig_method,
                sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled)
               VALUES ('ISOLATED_LEGACY','v1',0.05,0.08,4.0,0.08,'POWER',
                       'PINNACLE_SHARP',15,FALSE)"""
        )
        match_id = _seed_match(conn)

        # 0031 upgrade -> downgrade -> re-upgrade.
        t31 = _apply(conn, by_version["0031"]["up"])
        column_31 = _column(conn)
        legacy_flag = conn.execute(
            "SELECT odds_two_sided_required FROM market_policy_versions "
            "WHERE policy_key='ISOLATED_LEGACY' AND policy_version='v1'"
        ).fetchone()[0]
        _apply(conn, by_version["0031"]["down"])
        column_after_down = _column(conn)
        legacy_preserved = conn.execute(
            "SELECT count(*) FROM market_policy_versions "
            "WHERE policy_key='ISOLATED_LEGACY' AND policy_version='v1'"
        ).fetchone()[0] == 1
        t31_re = _apply(conn, by_version["0031"]["up"])
        legacy_flag_re = conn.execute(
            "SELECT odds_two_sided_required FROM market_policy_versions "
            "WHERE policy_key='ISOLATED_LEGACY' AND policy_version='v1'"
        ).fetchone()[0]
        report["migration_0031"] = {
            "up_ms": t31,
            "column_is_nullable": column_31[0] if column_31 else None,
            "column_default": column_31[1] if column_31 else None,
            "legacy_backfill_false": legacy_flag is False,
            "down_removed_column": column_after_down is None,
            "down_preserved_legacy_row": legacy_preserved,
            "reupgrade_ms": t31_re,
            "reupgrade_keeps_existing_false": legacy_flag_re is False,
            "rollback_compatible": (column_31 == ("NO", "false")
                                    and legacy_flag is False
                                    and column_after_down is None
                                    and legacy_preserved
                                    and legacy_flag_re is False),
        }

        # 0032 upgrade, empty rollback, re-upgrade, then captured-row refusal.
        t32 = _apply(conn, by_version["0032"]["up"])
        table_after_up = "acquisition_pending" in _tables(conn)
        down_empty_elapsed = _apply(conn, by_version["0032"]["down"])
        table_after_empty_down = "acquisition_pending" not in _tables(conn)
        t32_re = _apply(conn, by_version["0032"]["up"])
        table_after_reup = "acquisition_pending" in _tables(conn)
        constraints = {
            r[0] for r in conn.execute(
                """SELECT conname FROM pg_constraint
                   WHERE conrelid='public.acquisition_pending'::regclass"""
            ).fetchall()
        }
        indexes = {
            r[0] for r in conn.execute(
                """SELECT indexname FROM pg_indexes
                   WHERE schemaname='public' AND tablename='acquisition_pending'"""
            ).fetchall()
        }
        from sports_edge_tennis.live import acquisition_pending
        now = datetime.now(UTC)
        deadline = now + timedelta(hours=1)
        acquisition_pending.record_pending(
            conn, match_id=match_id, deadline=deadline,
            reason="ISOLATED_ACCEPTANCE", clock=lambda: now)
        acquisition_pending.mark_captured(
            conn, match_id=match_id, deadline=deadline,
            evidence_sha256="e" * 64, clock=lambda: now)
        captured = acquisition_pending.pending_for_match(conn, match_id)
        down_refused = False
        try:
            _apply(conn, by_version["0032"]["down"])
        except psycopg.Error:
            down_refused = True
            conn.rollback()
        table_still_present = "acquisition_pending" in _tables(conn)
        captured_still_present = conn.execute(
            "SELECT state, evidence_sha256 FROM acquisition_pending WHERE match_id=%s",
            (match_id,),
        ).fetchone()
        report["migration_0032"] = {
            "up_ms": t32,
            "table_present_after_up": table_after_up,
            "down_empty_ms": down_empty_elapsed,
            "down_empty_removed_table": table_after_empty_down,
            "reupgrade_ms": t32_re,
            "table_present_after_reupgrade": table_after_reup,
            "constraints": sorted(constraints),
            "indexes": sorted(indexes),
            "captured_row_present": bool(captured and captured.state == "CAPTURED"
                                          and captured.evidence_sha256 == "e" * 64),
            "down_with_capture_refused": down_refused,
            "table_still_present_after_refusal": table_still_present,
            "captured_row_still_present_after_refusal":
                bool(captured_still_present
                     and captured_still_present[0] == "CAPTURED"
                     and captured_still_present[1] == "e" * 64),
            "rollback_compatible": (table_after_up and table_after_empty_down
                                    and table_after_reup and down_refused
                                    and table_still_present),
        }

        # Restricted role compatibility on the isolated schema.
        from sports_edge_tennis.ops.security_roles import (
            RolePlan, provision_checkpoint_table, provision_roles,
        )
        from sports_edge_tennis.live.oddspapi_bootstrap import (
            ensure_oddspapi_bookmaker_mappings,
        )
        from sports_edge_tennis.market.persistence import ensure_market_policy_version_v2

        plan = RolePlan()
        passwords = {name: secrets.token_urlsafe(32) for name in (
            plan.owner, plan.app, plan.research, plan.dashboard)}
        provision_checkpoint_table(conn)
        role_report = provision_roles(
            conn, database=database, plan=plan,
            owner_password=passwords[plan.owner],
            app_password=passwords[plan.app],
            research_password=passwords[plan.research],
            dashboard_password=passwords[plan.dashboard],
            transfer=True,
        )
        ensure_market_policy_version_v2(conn)
        ensure_oddspapi_bookmaker_mappings(conn)
        halt_at = datetime.now(UTC) - timedelta(seconds=5)
        conn.execute(
            """INSERT INTO publication_control_events
               (action, source, actor, reason, created_at)
               VALUES ('HALT','OPERATOR','hosted-isolated-acceptance',
                       'HALT preserved in isolated hosted environment', %s)""",
            (halt_at,),
        )

        app_dsn = _with_user(dsn, plan.app, passwords[plan.app])
        with psycopg.connect(app_dsn, autocommit=True) as app:
            app_identity = app.execute(
                "SELECT current_user, session_user"
            ).fetchone()
            record = acquisition_pending.record_pending(
                app, match_id=match_id, deadline=now + timedelta(hours=2),
                reason="RESTRICTED_ROLE_ACCEPTANCE", clock=lambda: now)
            acquisition_pending.mark_captured(
                app, match_id=match_id, deadline=now + timedelta(hours=2),
                evidence_sha256="f" * 64, clock=lambda: now)
            restricted_row = acquisition_pending.pending_for_match(app, match_id)
            denied = {}
            for label, statement in {
                "delete_acquisition_pending":
                    ("DELETE FROM acquisition_pending WHERE match_id=%s", (match_id,)),
                "truncate_acquisition_pending":
                    ("TRUNCATE TABLE acquisition_pending", ()),
                "update_version_table":
                    ("UPDATE player_name_versions SET canonical_name='x'", ()),
                "delete_version_table":
                    ("DELETE FROM player_alias_versions", ()),
            }.items():
                try:
                    app.execute(statement[0], statement[1])
                    denied[label] = False
                except psycopg.errors.InsufficientPrivilege:
                    denied[label] = True
                finally:
                    if app.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                        app.rollback()
            privileges = {}
            for table in ("player_name_versions", "player_alias_versions",
                          "acquisition_pending"):
                privileges[table] = {
                    verb: bool(app.execute(
                        "SELECT has_table_privilege(current_user,%s,%s)",
                        (f"public.{table}", verb),
                    ).fetchone()[0])
                    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
                }
            from sports_edge_tennis.validation.runner_release_preflight import (
                inspect_runner_schema,
            )
            preflight = inspect_runner_schema(
                app, require_oddspapi=True, expected_halt_since=halt_at)
            halt_state = app.execute(
                "SELECT action::text, count(*) FROM publication_control_events "
                "GROUP BY 1"
            ).fetchall()
            published = app.execute(
                "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL"
            ).fetchone()[0]
        report["restricted_role"] = {
            "provisioned": {
                "created": role_report.created,
                "ownership_transferred": role_report.ownership_transferred,
                "app_grant_targets": role_report.app_tables,
                "research_tables": role_report.research_tables,
                "dashboard_tables": role_report.dashboard_tables,
            },
            "app_identity": list(app_identity),
            "acquisition_pending_writable": bool(
                record.state == "PENDING" and restricted_row.state == "CAPTURED"
                and restricted_row.evidence_sha256 == "f" * 64),
            "denied_operations": denied,
            "effective_privileges": privileges,
        }
        report["application_startup_preflight"] = {
            "sentinels_ready": bool(preflight.get("sentinels_ready")),
            "reference_data_ready": bool(preflight.get("reference_data_ready")),
            "runtime_role_restricted": bool(preflight.get("runtime_role_restricted")),
            "halt_confirmed": bool(preflight.get("halt_confirmed")),
            "halt_window_ready": bool((preflight.get("halt_window") or {}).get("ready")),
            "read_only": bool(preflight.get("read_only")),
            "provider_calls": int(preflight.get("provider_calls", -1)),
            "checks": preflight.get("checks"),
        }
        report["halt_and_publication"] = {
            "control_events": {str(action): int(count) for action, count in halt_state},
            "published_decisions": int(published),
            "halt_preserved": (dict((str(a), int(c)) for a, c in halt_state)
                               == {"HALT": 1} and int(published) == 0),
        }

    report["ok"] = bool(
        report["migration_0031"]["rollback_compatible"]
        and report["migration_0032"]["rollback_compatible"]
        and report["migration_0032"]["down_with_capture_refused"]
        and report["migration_0032"]["captured_row_still_present_after_refusal"]
        and report["restricted_role"]["acquisition_pending_writable"]
        and all(report["restricted_role"]["denied_operations"].values())
        and report["application_startup_preflight"]["sentinels_ready"]
        and report["application_startup_preflight"]["reference_data_ready"]
        and report["application_startup_preflight"]["runtime_role_restricted"]
        and report["application_startup_preflight"]["halt_confirmed"]
        and report["application_startup_preflight"]["halt_window_ready"]
        and report["halt_and_publication"]["halt_preserved"]
    )
    out = Path(args.evidence)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8", newline="\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
