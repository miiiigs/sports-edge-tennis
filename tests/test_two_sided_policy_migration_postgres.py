"""Migration 0031 upgrade, downgrade and backward compatibility.

Runs on its own scratch database so the shared suite database is never left in a
partially migrated state. The scratch database is dropped in ``finally``.
"""
from __future__ import annotations

import json
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "db/migrations/manifest.json").read_text())["migrations"]
DOWN = next(m for m in MANIFEST if m["version"] == "0031")["down"]
UP = next(m for m in MANIFEST if m["version"] == "0031")["up"]

STRIPPED = (
    "ALTER TYPE competition_tier\n"
    "    ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500';\n"
)


def _apply(conn, relative: str) -> None:
    text = (ROOT / relative).read_text(encoding="utf-8").replace(STRIPPED, "")
    conn.execute(text)


def _column(conn):
    return conn.execute(
        "SELECT is_nullable, column_default FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name='market_policy_versions' "
        "AND column_name='odds_two_sided_required'"
    ).fetchone()


@pytest.fixture()
def scratch(postgres_dsn):
    admin = psycopg.connect(postgres_dsn, autocommit=True)
    name = "tennis_migration_0031_check"
    admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name)))
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    parts = psycopg.conninfo.conninfo_to_dict(postgres_dsn)
    parts["dbname"] = name
    dsn = psycopg.conninfo.make_conninfo(**parts)
    conn = psycopg.connect(dsn, autocommit=True)
    try:
        for entry in MANIFEST:
            _apply(conn, entry["up"])
        conn.execute(
            "ALTER TYPE competition_tier ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500'")
        yield conn
    finally:
        conn.close()
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
            sql.Identifier(name)))
        admin.close()


def test_upgrade_adds_a_not_null_default_false_column(scratch):
    column = _column(scratch)
    assert column == ("NO", "false")


def test_existing_policy_rows_are_backfilled_to_false(scratch):
    scratch.execute(
        """INSERT INTO market_policy_versions (policy_key, policy_version,
               atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
               long_price_min_edge_pct, default_devig_method,
               sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled)
           VALUES ('LEGACY', 'v1', 0.05, 0.08, 4.0, 0.08, 'POWER', 'PINNACLE_SHARP', 15, FALSE)""")
    assert scratch.execute(
        "SELECT odds_two_sided_required FROM market_policy_versions "
        "WHERE policy_key='LEGACY'").fetchone()[0] is False


def test_downgrade_and_reupgrade_preserve_policy_rows(scratch):
    scratch.execute(
        """INSERT INTO market_policy_versions (policy_key, policy_version,
               atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
               long_price_min_edge_pct, default_devig_method,
               sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled,
               odds_two_sided_required)
           VALUES ('FLAGGED', 'v1', 0.05, 0.08, 4.0, 0.08, 'POWER', 'PINNACLE_SHARP', 15,
                   FALSE, TRUE)""")

    _apply(scratch, DOWN)
    assert _column(scratch) is None
    scratch.execute(
        """INSERT INTO market_policy_versions (policy_key, policy_version,
               atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
               long_price_min_edge_pct, default_devig_method,
               sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled)
           VALUES ('DURING_DOWN', 'v1', 0.05, 0.08, 4.0, 0.08, 'POWER',
                   'PINNACLE_SHARP', 15, FALSE)""")

    _apply(scratch, UP)
    flags = dict(scratch.execute(
        "SELECT policy_key, odds_two_sided_required FROM market_policy_versions"
    ).fetchall())
    assert flags["FLAGGED"] is False, "re-upgrade must not invent an opt-in"
    assert flags["DURING_DOWN"] is False


def test_policy_loader_round_trips_the_flag(scratch):
    from sports_edge_tennis.market.persistence import load_market_policy_version

    off = scratch.execute(
        """INSERT INTO market_policy_versions (policy_key, policy_version,
               atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
               long_price_min_edge_pct, default_devig_method,
               sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled)
           VALUES ('OFF', 'v1', 0.05, 0.08, 4.0, 0.08, 'POWER', 'PINNACLE_SHARP', 15, FALSE)
           RETURNING market_policy_version_id""").fetchone()[0]
    on = scratch.execute(
        """INSERT INTO market_policy_versions (policy_key, policy_version,
               atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
               long_price_min_edge_pct, default_devig_method,
               sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled,
               odds_two_sided_required)
           VALUES ('ON', 'v1', 0.05, 0.08, 4.0, 0.08, 'POWER', 'PINNACLE_SHARP', 15, FALSE, TRUE)
           RETURNING market_policy_version_id""").fetchone()[0]

    assert load_market_policy_version(
        scratch, market_policy_version_id=off).odds_two_sided_required is False
    assert load_market_policy_version(
        scratch, market_policy_version_id=on).odds_two_sided_required is True


def test_default_dataclass_keeps_existing_callers_unchanged():
    from decimal import Decimal

    from sports_edge_tennis.market.contracts import MarketPolicyV1

    policy = MarketPolicyV1(
        1, "k", "v1", Decimal("0.05"), Decimal("0.08"), Decimal("4"),
        Decimal("0.08"), "POWER", "PINNACLE_SHARP", 15, False,
    )
    assert policy.odds_two_sided_required is False
