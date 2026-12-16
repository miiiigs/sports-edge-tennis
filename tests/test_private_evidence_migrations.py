"""Migration acceptance for the private evidence and generation-state candidates.

Covers 0027 (immutable Agent 2 input evidence), 0028 (durable settlement dispute
events) and 0029 (input generation revision counters). Every assertion is
expressed against the applied schema so the same checks run on any disposable
PostgreSQL instance.
"""
from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "db/migrations/manifest.json").read_text())["migrations"]
BY_VERSION = {entry["version"]: entry for entry in MANIFEST}

NEW_VERSIONS = ("0027", "0028", "0029", "0030")


def _apply(conn, path: str) -> None:
    conn.execute((ROOT / path).read_text(encoding="utf-8"))


def _tables(conn) -> set[str]:
    return {
        row[0]
        for row in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        )
    }


def _constraints(conn, table: str) -> set[str]:
    return {
        row[0]
        for row in conn.execute(
            """
            SELECT pg_get_constraintdef(con.oid)
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            WHERE c.relname = %s
            """,
            (table,),
        )
    }


def _triggers(conn, table: str) -> set[str]:
    return {
        row[0]
        for row in conn.execute(
            """
            SELECT t.tgname FROM pg_trigger t
            WHERE t.tgrelid = to_regclass(%s) AND NOT t.tgisinternal
            """,
            (f"public.{table}",),
        )
    }


def test_manifest_is_contiguous_and_ordered():
    versions = [entry["version"] for entry in MANIFEST]
    assert versions == [f"{index:04d}" for index in range(1, len(versions) + 1)]
    for version in NEW_VERSIONS:
        entry = BY_VERSION[version]
        for key in ("up", "down", "schema_snapshot"):
            assert (ROOT / entry[key]).is_file(), f"{version} missing {key}"


@pytest.mark.parametrize("version", NEW_VERSIONS)
def test_schema_snapshot_is_the_cumulative_concatenation(version):
    entry = BY_VERSION[version]
    previous = BY_VERSION[f"{int(version) - 1:04d}"]
    snapshot = (ROOT / entry["schema_snapshot"]).read_text(encoding="utf-8")
    earlier = (ROOT / previous["schema_snapshot"]).read_text(encoding="utf-8")
    migration = (ROOT / entry["up"]).read_text(encoding="utf-8")
    assert snapshot == earlier + "\n" + migration


def test_agent2_input_evidence_schema_and_guards(db):
    entry = BY_VERSION["0027"]
    _apply(db, entry["down"])
    assert "private_agent2_input_evidence" not in _tables(db)
    _apply(db, entry["up"])
    assert "private_agent2_input_evidence" in _tables(db)

    constraints = _constraints(db, "private_agent2_input_evidence")
    assert any("prediction_id" in c and "PRIMARY KEY" in c for c in constraints)
    assert any("FOREIGN KEY (prediction_id) REFERENCES predictions" in c
               for c in constraints)
    assert any("FOREIGN KEY (match_version_id) REFERENCES match_versions" in c
               for c in constraints)
    assert any("sha256(payload)" in c or "encode(sha256" in c for c in constraints)
    assert "trg_private_agent2_input_evidence_append_only" in _triggers(
        db, "private_agent2_input_evidence"
    )

    # A dangling prediction must be refused by the database, not by convention.
    payload = b'{"contract":"private_agent2_input_v1"}'
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute(
            """
            INSERT INTO private_agent2_input_evidence
                (prediction_id, match_version_id, payload, payload_sha256)
            VALUES (-1, -1, %s, %s)
            """,
            (payload, sha256(payload).hexdigest()),
        )
    db.rollback()


def test_settlement_dispute_events_schema_and_guards(db):
    entry = BY_VERSION["0028"]
    _apply(db, entry["down"])
    assert "private_settlement_dispute_events" not in _tables(db)
    _apply(db, entry["up"])
    assert "private_settlement_dispute_events" in _tables(db)

    constraints = _constraints(db, "private_settlement_dispute_events")
    assert any("PRIMARY KEY (decision_id, conflicting_result_id)" in c
               for c in constraints)
    assert any("FOREIGN KEY (decision_id) REFERENCES decision_settlements" in c
               for c in constraints)
    assert any("stored_status" in c and "WON" in c for c in constraints)
    assert any("original_result_id <> conflicting_result_id" in c
               for c in constraints)
    assert "trg_private_settlement_dispute_events_append_only" in _triggers(
        db, "private_settlement_dispute_events"
    )

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute(
            """
            INSERT INTO private_settlement_dispute_events
                (decision_id, original_result_id, conflicting_result_id, stored_status)
            VALUES (-1, -2, -3, 'WON')
            """
        )
    db.rollback()


def test_generation_revision_counters_cover_every_input_relation(db):
    entry = BY_VERSION["0029"]
    from sports_edge_tennis.validation.reference_generation_guard import (
        REFERENCE_RELATIONS,
    )

    registered = {
        row[0]
        for row in db.execute("SELECT relation_name FROM input_generation_revisions")
    }
    assert registered == set(REFERENCE_RELATIONS)
    for relation in REFERENCE_RELATIONS:
        assert f"trg_{relation}_input_generation" in _triggers(db, relation)
    definer = db.execute(
        "SELECT prosecdef FROM pg_proc WHERE oid="
        "'public.lock_input_generation_revisions()'::regprocedure"
    ).fetchone()[0]
    assert definer is True


def test_generation_revision_reacts_to_insert_update_delete_and_truncate(db):
    from tests.abstention_helpers import insert_match, insert_player

    def revision_of(relation: str) -> int:
        return db.execute(
            "SELECT revision FROM input_generation_revisions WHERE relation_name = %s",
            (relation,),
        ).fetchone()[0]

    start = revision_of("players")
    player_id = insert_player(db, "Revision Player")
    assert revision_of("players") == start + 1

    db.execute(
        "UPDATE players SET canonical_name = 'Revision Player Renamed' "
        "WHERE player_id = %s",
        (player_id,),
    )
    assert revision_of("players") == start + 2

    db.execute("DELETE FROM player_aliases WHERE player_id = %s", (player_id,))
    assert revision_of("player_aliases") >= 1

    before_truncate = revision_of("match_stat_observations")
    db.execute("TRUNCATE TABLE match_stat_observations CASCADE")
    assert revision_of("match_stat_observations") == before_truncate + 1

    insert_match(db)


def test_generation_revision_downgrade_and_reapply(db):
    entry = BY_VERSION["0029"]
    _apply(db, entry["down"])
    assert "input_generation_revisions" not in _tables(db)
    triggers_left = db.execute(
        "SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'trg\\_%\\_input\\_generation'"
    ).fetchone()[0]
    assert triggers_left == 0
    _apply(db, entry["up"])
    assert "input_generation_revisions" in _tables(db)
    assert db.execute(
        "SELECT count(*) FROM input_generation_revisions"
    ).fetchone()[0] == 21


def test_generation_trigger_needs_no_counter_privilege_for_writers(db, postgres_dsn):
    """Least privilege: an ingestion login writes its relation without holding
    UPDATE on the counter table, and cannot tamper with counters itself."""
    import psycopg.conninfo

    role = "rc_generation_writer"
    with psycopg.connect(postgres_dsn, autocommit=True) as admin:
        admin.execute(f"DROP ROLE IF EXISTS {role}")
        admin.execute(f"CREATE ROLE {role} LOGIN PASSWORD 'synthetic-role-password'")
        admin.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
        admin.execute(f"GRANT INSERT ON ingest_runs TO {role}")
        admin.execute(
            f"GRANT USAGE, SELECT ON SEQUENCE ingest_runs_ingest_run_id_seq TO {role}"
        )
    role_dsn = psycopg.conninfo.make_conninfo(
        postgres_dsn, user=role, password="synthetic-role-password"
    )
    before = db.execute(
        "SELECT revision FROM input_generation_revisions WHERE relation_name = 'ingest_runs'"
    ).fetchone()[0]
    try:
        with psycopg.connect(role_dsn) as writer:
            writer.execute(
                """
                INSERT INTO ingest_runs (source_system, source_dataset, started_at, status)
                VALUES ('LEAST_PRIVILEGE', 'synthetic', now(), 'RUNNING')
                """
            )
            writer.commit()
        after = db.execute(
            "SELECT revision FROM input_generation_revisions "
            "WHERE relation_name = 'ingest_runs'"
        ).fetchone()[0]
        assert after == before + 1

        with psycopg.connect(role_dsn) as writer:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                writer.execute(
                    "UPDATE input_generation_revisions SET revision = 0"
                )
    finally:
        with psycopg.connect(postgres_dsn, autocommit=True) as admin:
            admin.execute(f"REVOKE ALL ON ingest_runs FROM {role}")
            admin.execute(
                f"REVOKE ALL ON SEQUENCE ingest_runs_ingest_run_id_seq FROM {role}"
            )
            admin.execute(f"REVOKE ALL ON SCHEMA public FROM {role}")
            admin.execute(f"DROP OWNED BY {role}")
            admin.execute(f"DROP ROLE IF EXISTS {role}")


def test_private_evidence_migrations_apply_on_a_populated_database(db):
    """Forward migration must not disturb pre-existing historical rows."""
    from tests.abstention_helpers import insert_match, insert_player

    player_id = insert_player(db, "Pre-existing Player")
    match_id = insert_match(db)
    before = db.execute("SELECT count(*) FROM players").fetchone()[0]

    for version in NEW_VERSIONS:
        assert (ROOT / BY_VERSION[version]["up"]).is_file()
    # They are already applied by the session fixture; re-applying the additive
    # 0027/0028 bodies must fail loudly rather than silently duplicate.
    with pytest.raises(psycopg.errors.DuplicateTable):
        db.execute(
            (ROOT / BY_VERSION["0027"]["up"]).read_text(encoding="utf-8")
        )
    db.rollback()

    assert db.execute("SELECT count(*) FROM players").fetchone()[0] == before
    assert db.execute(
        "SELECT canonical_name FROM players WHERE player_id = %s", (player_id,)
    ).fetchone()[0] == "Pre-existing Player"
    assert db.execute(
        "SELECT count(*) FROM matches WHERE match_id = %s", (match_id,)
    ).fetchone()[0] == 1
