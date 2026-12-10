"""Snapshot ownership tests; isolated test PostgreSQL only."""
import pytest

from sports_edge_tennis.validation.manager_c_original_source import research_snapshot


def test_nested_readers_reuse_outer_read_only_snapshot(db):
    with research_snapshot(db):
        before = db.execute("SELECT pg_current_snapshot()::text").fetchone()[0]
        with research_snapshot(db, timeout_seconds=180):
            assert db.execute("SHOW transaction_read_only").fetchone()[0] == "on"
            assert db.execute("SHOW transaction_isolation").fetchone()[0] == "repeatable read"
            assert db.execute("SELECT pg_current_snapshot()::text").fetchone()[0] == before
        assert db.execute("SELECT pg_current_snapshot()::text").fetchone()[0] == before
    assert db.info.transaction_status.name == "IDLE"


def test_caller_read_committed_is_not_accepted(db):
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ ONLY")
        with pytest.raises(RuntimeError, match="repeatable-read"):
            with research_snapshot(db):
                pytest.fail("weaker isolation accepted")


def test_caller_read_write_is_not_accepted(db):
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ WRITE")
        with pytest.raises(RuntimeError, match="read-only"):
            with research_snapshot(db):
                pytest.fail("write-capable transaction accepted")


def test_invalid_timeout_rejected_before_transaction(db):
    with pytest.raises(ValueError, match="timeout"):
        with research_snapshot(db, timeout_seconds=181):
            pytest.fail("unbounded timeout accepted")
    assert db.info.transaction_status.name == "IDLE"
