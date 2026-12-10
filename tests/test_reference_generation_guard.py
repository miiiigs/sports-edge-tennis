"""Disposable PostgreSQL WorkerRace reference controls; no supplier traffic."""
from datetime import UTC, datetime

import psycopg
import pytest

from sports_edge_tennis.runner.live_model_cache import (
    AGENT2_CACHE_KEY, save_checkpoint,
)
from sports_edge_tennis.validation.reference_generation_guard import (
    InputGenerationChanged, capture_reference_generation, guarded_reference_write,
)


def _player(conn):
    return conn.execute("INSERT INTO players (canonical_name) VALUES ('Race One') "
                        "RETURNING player_id").fetchone()[0]


def _save(conn):
    save_checkpoint(conn, checkpoint_key=AGENT2_CACHE_KEY, model_version="race",
                    feature_version="race", checkpoint_cutoff=datetime(2026,12,10,tzinfo=UTC),
                    observation_count=1, payload=b"private race test")


def _reset_cache(conn):
    conn.execute("DELETE FROM live_model_state_checkpoints WHERE checkpoint_key=%s",
                 (AGENT2_CACHE_KEY,))


@pytest.mark.parametrize("operation", ["same_count_update", "insert"])
def test_reference_rejects_stale_cache_after_source_commit(db,migrated_postgres,operation):
    _reset_cache(db)
    player=_player(db)
    before=capture_reference_generation(db,recovery_epoch="isolated-1")
    with psycopg.connect(migrated_postgres,autocommit=True) as writer:
        if operation == "same_count_update":
            writer.execute("UPDATE players SET canonical_name='Race Corrected' WHERE player_id=%s",
                           (player,))
        else:
            _player(writer)
    with pytest.raises(InputGenerationChanged,match="source content changed"):
        with guarded_reference_write(db,before,recovery_epoch="isolated-1"):
            _save(db)
    assert db.execute("SELECT count(*) FROM live_model_state_checkpoints WHERE checkpoint_key=%s",
                      (AGENT2_CACHE_KEY,)).fetchone()[0] == 0
    current=capture_reference_generation(db,recovery_epoch="isolated-1")
    with guarded_reference_write(db,current,recovery_epoch="isolated-1"):
        _save(db)
    assert db.execute("SELECT count(*) FROM live_model_state_checkpoints WHERE checkpoint_key=%s",
                      (AGENT2_CACHE_KEY,)).fetchone()[0] == 1


def test_reference_accepts_rolled_back_source_edit_and_rejects_epoch_change(db,migrated_postgres):
    _reset_cache(db)
    player=_player(db)
    before=capture_reference_generation(db,recovery_epoch="isolated-1")
    with psycopg.connect(migrated_postgres,autocommit=True) as writer:
        with pytest.raises(RuntimeError,match="rollback control"):
            with writer.transaction():
                writer.execute("UPDATE players SET canonical_name='Uncommitted' WHERE player_id=%s",
                               (player,))
                raise RuntimeError("rollback control")
    assert capture_reference_generation(db,recovery_epoch="isolated-1") == before
    with pytest.raises(InputGenerationChanged,match="epoch changed"):
        with guarded_reference_write(db,before,recovery_epoch="isolated-2"):
            _save(db)
    with guarded_reference_write(db,before,recovery_epoch="isolated-1"):
        _save(db)


def test_reference_holds_source_lock_through_write_and_never_commits_caller_tx(db,migrated_postgres):
    _reset_cache(db)
    player=_player(db)
    before=capture_reference_generation(db,recovery_epoch="isolated-1")
    with db.transaction():
        with pytest.raises(InputGenerationChanged,match="idle autocommit"):
            with guarded_reference_write(db,before,recovery_epoch="isolated-1"):
                pytest.fail("caller transaction admitted")
    with psycopg.connect(migrated_postgres,autocommit=True) as writer:
        writer.execute("SET lock_timeout='100ms'")
        with guarded_reference_write(db,before,recovery_epoch="isolated-1"):
            with pytest.raises(psycopg.errors.LockNotAvailable):
                writer.execute("UPDATE players SET canonical_name='Blocked' WHERE player_id=%s",
                               (player,))
            _save(db)
        writer.execute("UPDATE players SET canonical_name='After commit' WHERE player_id=%s",
                       (player,))
    assert capture_reference_generation(db,recovery_epoch="isolated-1") != before
