"""Disposable PostgreSQL WorkerRace reference controls; no supplier traffic."""
from datetime import UTC, datetime

import psycopg
import pytest

from sports_edge_tennis.runner.live_model_cache import (
    AGENT2_CACHE_KEY, save_checkpoint, ensure_live_model_checkpoint_table,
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
    ensure_live_model_checkpoint_table(conn)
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


@pytest.mark.parametrize("boundary", ["matrix", "manager"])
def test_reference_guards_actual_prediction_and_manager_writes(db,migrated_postgres,boundary):
    from tests.test_full_slate_runner import _seed_configs, _insert_scheduled_target, _request, _utc
    from sports_edge_tennis.runner import full_slate as fs

    ensure_live_model_checkpoint_table(db)
    db.execute("DELETE FROM live_model_state_checkpoints")
    _seed_configs(db)
    target=_insert_scheduled_target(db)
    request=_request(db,match_ids=[target["match_id"]])
    now=_utc(10,1)
    expected=capture_reference_generation(db,recovery_epoch="isolated-1")
    targets,configs,_=fs._preflight(db,request,now)
    run_id=fs.create_prediction_run(db,request=request,started_at=now)
    matrix=fs._execute_matrix(db,targets,configs,request.as_of,prediction_run_id=run_id)

    def persist():
        return fs.persist_and_finalize_prediction_matrix(db,prediction_run_id=run_id,
                    rows=matrix,prediction_finalized_at=now,ended_at=now,
                    require_agent1_features=True)

    def count(table):
        # Fixed internal names only.
        assert table in ("predictions","manager_consensus_results")
        return db.execute(f"SELECT count(*) FROM {table} WHERE prediction_run_id=%s",
                          (run_id,)).fetchone()[0]

    if boundary=="manager":
        with guarded_reference_write(db,expected,recovery_epoch="isolated-1"):
            assert len(persist())==3
        assert count("predictions")==3
    with psycopg.connect(migrated_postgres,autocommit=True) as writer:
        # Same cardinality and same match ID; mutable edition fallback is part
        # of the history and target context even when the saved counts agree.
        writer.execute("""
            UPDATE tournament_editions SET surface='CLAY'
            WHERE tournament_edition_id=(
                SELECT tournament_edition_id FROM matches WHERE match_id=%s)
        """,(target["match_id"],))
    with pytest.raises(InputGenerationChanged,match="source content changed"):
        with guarded_reference_write(db,expected,recovery_epoch="isolated-1"):
            if boundary=="matrix":
                persist()
            else:
                fs._manager_handoff(db,run_id,request,targets)
    assert count("predictions")== (0 if boundary=="matrix" else 3)
    assert count("manager_consensus_results")==0


@pytest.mark.parametrize("pause_before", [None, 3, 4])
def test_private_reference_full_slate_rejects_changed_sources_at_write_boundaries(
    db, migrated_postgres, monkeypatch, pause_before,
):
    from contextlib import contextmanager
    from tests.test_full_slate_runner import _seed_configs, _insert_scheduled_target, _request, _utc
    from sports_edge_tennis.runner import full_slate as fs
    from sports_edge_tennis.validation import reference_generation_guard as generation

    _seed_configs(db)
    target = _insert_scheduled_target(db)
    request = _request(db, match_ids=[target["match_id"]])
    original_guard = generation.guarded_reference_write
    calls = []

    @contextmanager
    def pause(conn, expected, *, recovery_epoch):
        calls.append(len(calls) + 1)
        if len(calls) == pause_before:
            # This independent commit occurs after the preceding guarded
            # stage released its locks, immediately before the next guard.
            with psycopg.connect(migrated_postgres, autocommit=True) as writer:
                writer.execute(
                    "UPDATE tournament_editions SET surface='CLAY' "
                    "WHERE tournament_edition_id=(SELECT tournament_edition_id "
                    "FROM matches WHERE match_id=%s)", (target["match_id"],),
                )
        with original_guard(conn, expected, recovery_epoch=recovery_epoch):
            yield

    monkeypatch.setattr(generation, "guarded_reference_write", pause)
    result = fs.run_full_slate(
        db, request, clock=lambda: _utc(10,1),
        reference_recovery_epoch="disposable-test-epoch",
    )
    expected = {
        None: ("COMPLETED", 3, 1),
        3: ("PREDICTION_FAILED", 0, 0),
        4: ("MANAGER_FAILED", 3, 0),
    }[pause_before]
    assert (result.runner_status, result.prediction_result_count,
            result.manager_result_count) == expected
    if pause_before:
        assert "source content changed" in result.failure_reason
    assert db.execute(
        "SELECT count(*) FROM predictions WHERE prediction_run_id=%s",
        (result.prediction_run_id,),
    ).fetchone()[0] == expected[1]
    assert db.execute(
        "SELECT count(*) FROM manager_consensus_results WHERE prediction_run_id=%s",
        (result.prediction_run_id,),
    ).fetchone()[0] == expected[2]
