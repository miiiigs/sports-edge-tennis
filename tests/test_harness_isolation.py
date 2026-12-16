"""Harness isolation controls.

These two tests are ordered on purpose. The first reproduces the failure mode that
turned one broken schema snapshot into 109 unrelated failures: a test rebuilds the
public schema, dies before restoring it, and every following PostgreSQL test then
runs against an empty database.

The harness must keep the failure attributable to the test that caused it and must
restore a migrated baseline for the next test. That is asserted here rather than
left implicit in teardown ordering.
"""
from __future__ import annotations


def test_destructive_schema_rebuild_does_not_poison_the_next_test(db):
    # Deliberately leave the shared database without any application schema.
    db.execute("DROP SCHEMA public CASCADE")
    db.execute("CREATE SCHEMA public")


def test_next_test_receives_a_migrated_schema_after_that(db):
    tables = {
        row[0]
        for row in db.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
        ).fetchall()
    }
    assert {"ingest_runs", "matches", "decisions", "market_policy_versions"} <= tables
    # ...and it is the migrated schema, not a partially rebuilt one.
    assert db.execute("SELECT count(*) FROM ingest_runs").fetchone()[0] == 0
    column = db.execute(
        "SELECT is_nullable, column_default FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name='market_policy_versions' "
        "AND column_name='odds_two_sided_required'"
    ).fetchone()
    assert column is not None
    assert column[0] == "NO"
    assert "false" in column[1].lower()
