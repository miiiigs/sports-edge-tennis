"""Restricted application role can actually ingest players, aliases and versions.

Reproduces the production failure
``InsufficientPrivilege: permission denied for table player_name_versions`` by
exercising the provisioned grant matrix instead of an owner connection. Migration
0025 creates ``player_name_versions`` / ``player_alias_versions`` and writes them
from triggers, so the application role needs INSERT on both and nothing more.
"""
from __future__ import annotations

import json

import psycopg
import pytest
from psycopg import sql

ROOT_PATH = __import__("pathlib").Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT_PATH / "db/migrations/manifest.json").read_text())["migrations"]
STRIPPED = ("ALTER TYPE competition_tier\n"
            "    ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500';\n")


def _apply(conn, relative: str) -> None:
    conn.execute((ROOT_PATH / relative).read_text(encoding="utf-8").replace(STRIPPED, ""))


@pytest.fixture()
def scratch(postgres_dsn):
    admin = psycopg.connect(postgres_dsn, autocommit=True)
    name = "tennis_role_ingest_check"
    admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    parts = psycopg.conninfo.conninfo_to_dict(postgres_dsn)
    parts["dbname"] = name
    dsn = psycopg.conninfo.make_conninfo(**parts)
    setup = psycopg.connect(dsn, autocommit=True)
    for entry in MANIFEST:
        _apply(setup, entry["up"])
    setup.execute("ALTER TYPE competition_tier ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500'")
    setup.close()

    from sports_edge_tennis.ops.security_roles import drop_roles, provision_roles
    provision = psycopg.connect(dsn, autocommit=True)
    try:
        drop_roles(provision)
    except Exception:
        pass
    provision_roles(provision, database=name, transfer=False)
    provision.close()
    try:
        yield dsn
    finally:
        try:
            cleanup = psycopg.connect(dsn, autocommit=True)
            drop_roles(cleanup)
            cleanup.close()
        except Exception:
            pass
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
            sql.Identifier(name)))
        admin.close()


def _player(conn, name: str) -> int:
    return conn.execute(
        "INSERT INTO players (canonical_name) VALUES (%s) RETURNING player_id",
        (name,)).fetchone()[0]


def test_restricted_app_role_can_ingest_players_and_alias_versions(scratch):
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SET ROLE tennis_app")
        first = _player(conn, "Restricted One")
        second = _player(conn, "Restricted Two")
        conn.execute(
            """INSERT INTO player_aliases
                   (player_id, source_system, alias, normalized_alias)
               VALUES (%s, 'API_TENNIS', 'R One', 'r one')""", (first,))
        conn.execute(
            """INSERT INTO player_name_versions
                   (player_id, canonical_name, valid_from, actor, reason)
               VALUES (%s, 'Restricted One', now(), 'test', 'explicit')""", (first,))
        conn.execute(
            """INSERT INTO player_alias_versions
                   (player_id, player_alias_id, source_system, alias, normalized_alias,
                    valid_from, actor, reason)
               VALUES (%s, %s, 'API_TENNIS', 'R One', 'r one', now(), 'test', 'explicit')""",
            (first, conn.execute(
                "SELECT player_alias_id FROM player_aliases WHERE player_id=%s",
                (first,)).fetchone()[0]))
        names = conn.execute(
            "SELECT count(*) FROM player_name_versions").fetchone()[0]
        aliases = conn.execute(
            "SELECT count(*) FROM player_alias_versions").fetchone()[0]
        assert names >= 3          # two trigger rows plus the explicit insert
        assert aliases >= 2        # trigger row plus the explicit insert
        assert conn.execute("SELECT count(*) FROM players").fetchone()[0] == 2
        assert second > first


def test_restricted_app_role_cannot_rewrite_append_only_versions(scratch):
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SET ROLE tennis_app")
        player = _player(conn, "Append Only")
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SET ROLE tennis_app")
        with pytest.raises(psycopg.errors.Error, match="append|permission"):
            conn.execute(
                "UPDATE player_name_versions SET canonical_name='x' WHERE player_id=%s",
                (player,))
        conn.rollback()
        with pytest.raises(psycopg.errors.Error, match="append|permission"):
            conn.execute("DELETE FROM player_name_versions WHERE player_id=%s", (player,))
        conn.rollback()


def test_restricted_app_role_advances_pending_but_cannot_delete_capture(scratch):
    from datetime import UTC, datetime, timedelta

    from sports_edge_tennis.live import acquisition_pending
    from tests.abstention_helpers import insert_match

    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SET ROLE tennis_app")
        match_id = insert_match(conn)
        now = datetime.now(UTC)
        deadline = now + timedelta(hours=1)
        acquisition_pending.record_pending(
            conn, match_id=match_id, deadline=deadline,
            reason="PRICE_UNAVAILABLE", clock=lambda: now)
        acquisition_pending.mark_captured(
            conn, match_id=match_id, deadline=deadline,
            evidence_sha256="d" * 64, clock=lambda: now)
        row = acquisition_pending.pending_for_match(conn, match_id)
        assert row.state == "CAPTURED" and row.evidence_sha256 == "d" * 64
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM acquisition_pending WHERE match_id=%s", (match_id,))
        conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("TRUNCATE TABLE acquisition_pending")
        conn.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DROP TABLE acquisition_pending")
        conn.rollback()
        assert acquisition_pending.pending_for_match(conn, match_id).state == "CAPTURED"


def test_restricted_app_role_keeps_research_style_reads_out(scratch):
    """The app role must not gain blanket DDL or role administration."""
    with psycopg.connect(scratch, autocommit=True) as conn:
        conn.execute("SET ROLE tennis_app")
        with pytest.raises(psycopg.errors.Error):
            conn.execute("CREATE TABLE should_not_exist (id int)")
        conn.rollback()
        with pytest.raises(psycopg.errors.Error):
            conn.execute("CREATE ROLE should_not_exist_role")
        conn.rollback()
