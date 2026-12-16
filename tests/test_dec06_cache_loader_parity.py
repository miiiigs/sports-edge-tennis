"""PostgreSQL loader/cache parity regressions on invented history only.

These cases compare the current loader's semantics; they do not certify
historical transaction visibility or change frozen research policies.
"""
from datetime import UTC, datetime, timedelta

import pytest

from sports_edge_tennis.runner.inputs import (
    build_agent2_history_snapshot,
    build_agent3_history_snapshot,
    _agent2_full_snapshot,
    _agent3_bootstrap_snapshot,
)
from sports_edge_tennis.runner.live_model_cache import (
    encode_agent2_snapshot,
    encode_agent3_snapshot,
)

OLD = datetime(2025, 1, 3, 12, tzinfo=UTC)
BEFORE = OLD + timedelta(days=7)
AFTER = BEFORE + timedelta(days=1)


def _seed(db, *, result=True, stats=True, version_at=OLD):
    ids = []
    for n in (1, 2):
        player = db.execute(
            "INSERT INTO players (canonical_name, status) VALUES (%s, 'ACTIVE') RETURNING player_id",
            (f"Cache Parity Player {n}",),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO player_source_ids (player_id, source_system, source_player_id) VALUES (%s, 'SACKMANN', %s)",
            (player, f"cache-parity-{n}"),
        )
        ids.append(player)
    tournament = db.execute(
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier) VALUES ('Brisbane', 'ATP_MAIN', 'ATP_250') RETURNING tournament_id"
    ).fetchone()[0]
    edition = db.execute(
        "INSERT INTO tournament_editions (tournament_id, season_year, edition_name) VALUES (%s, 2025, 'Brisbane 2025') RETURNING tournament_edition_id",
        (tournament,),
    ).fetchone()[0]
    match = db.execute(
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id", (edition,)
    ).fetchone()[0]
    db.execute(
        """
        INSERT INTO match_versions (match_id, player_1_id, player_2_id, match_start_at,
          tour_scope, competition_tier, surface, round_code, best_of_sets, qualifying_flag,
          match_status, source_observed_at, as_of)
        VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_250', 'HARD', 'R32', 3, FALSE,
          'COMPLETED', %s, %s)
        """, (match, *ids, OLD, version_at, version_at)
    )
    if result:
        _result(db, match, "COMPLETED", 1, OLD, OLD)
    if stats:
        _stats(db, match, ids, OLD)
    return match, ids


def _result(db, match, status, winner, observed, effective):
    db.execute(
        """
        INSERT INTO match_result_observations (match_id, outcome_status, winner_side,
            source_observed_at, as_of) VALUES (%s, %s, %s, %s, %s)
        """, (match, status, winner, observed, effective)
    )


def _stats(db, match, ids, observed):
    for player, first, second, returns in ((ids[0], 30, 15, 25), (ids[1], 25, 10, 15)):
        db.execute(
            """
            INSERT INTO match_stat_observations (match_id, player_id, source_system,
              source_record_id, observation_kind, first_serve_points_won,
              second_serve_points_won, service_points_played, return_points_won,
              source_observed_at, as_of)
            VALUES (%s, %s, 'SACKMANN', %s, 'RAW_SOURCE', %s, %s, 60, %s, %s, %s)
            """, (match, player, f"parity-{player}-{observed.isoformat()}",
                   first, second, returns, observed, observed)
        )


@pytest.mark.parametrize("status,winner", [("RETIRED", 2), ("WALKOVER", 2), ("CANCELLED", None)])
def test_noncompleted_correction_rebuilds_both_agents(db, status, winner):
    with db.transaction(force_rollback=True):
        db.execute("DELETE FROM live_model_state_checkpoints")
        match, _ = _seed(db)
        a2_before = build_agent2_history_snapshot(db, BEFORE)
        a3_before = build_agent3_history_snapshot(db, BEFORE)
        assert a2_before.players
        assert a3_before.players
        # Both current loader paths exclude a non-completed result from history.
        _result(db, match, status, winner, BEFORE + timedelta(hours=1), BEFORE + timedelta(hours=1))
        a2 = build_agent2_history_snapshot(db, AFTER)
        a3 = build_agent3_history_snapshot(db, AFTER)
        assert not a2.players
        assert not a3.players
        assert encode_agent2_snapshot(a2) == encode_agent2_snapshot(_agent2_full_snapshot(db, AFTER)[0])
        assert encode_agent3_snapshot(a3) == encode_agent3_snapshot(_agent3_bootstrap_snapshot(db, AFTER)[0])


def test_old_result_with_new_effective_clock_is_not_lost_in_delta_window(db):
    with db.transaction(force_rollback=True):
        db.execute("DELETE FROM live_model_state_checkpoints")
        match, _ = _seed(db, result=False)
        assert not build_agent2_history_snapshot(db, BEFORE).players
        assert not build_agent3_history_snapshot(db, BEFORE).players
        _result(db, match, "COMPLETED", 1, OLD, BEFORE + timedelta(hours=1))
        a2 = build_agent2_history_snapshot(db, AFTER)
        a3 = build_agent3_history_snapshot(db, AFTER)
        assert a2.players and a3.players
        assert encode_agent2_snapshot(a2) == encode_agent2_snapshot(_agent2_full_snapshot(db, AFTER)[0])
        assert encode_agent3_snapshot(a3) == encode_agent3_snapshot(_agent3_bootstrap_snapshot(db, AFTER)[0])


def test_late_effective_stats_rebuild_agent2_without_new_result(db):
    with db.transaction(force_rollback=True):
        db.execute("DELETE FROM live_model_state_checkpoints")
        match, ids = _seed(db, stats=False)
        assert not build_agent2_history_snapshot(db, BEFORE).players
        _stats(db, match, ids, BEFORE + timedelta(hours=1))
        a2 = build_agent2_history_snapshot(db, AFTER)
        assert a2.players
        assert encode_agent2_snapshot(a2) == encode_agent2_snapshot(_agent2_full_snapshot(db, AFTER)[0])


@pytest.mark.parametrize("agent", [2, 3])
def test_result_committed_after_checkpoint_is_not_lost(db, migrated_postgres, agent):
    """A pre-checkpoint ingestion clock does not establish commit visibility."""
    import psycopg

    build, cold, encode = {
        2: (build_agent2_history_snapshot, _agent2_full_snapshot, encode_agent2_snapshot),
        3: (build_agent3_history_snapshot, _agent3_bootstrap_snapshot, encode_agent3_snapshot),
    }[agent]
    db.execute("DELETE FROM live_model_state_checkpoints")
    try:
        match, _ = _seed(db, result=False)
        with psycopg.connect(migrated_postgres) as writer:
            _result(writer, match, "COMPLETED", 1, OLD, OLD)
            ingested = writer.execute(
                "SELECT ingested_at FROM match_result_observations WHERE match_id = %s",
                (match,),
            ).fetchone()[0]
            assert db.execute(
                "SELECT count(*) FROM match_result_observations WHERE match_id = %s",
                (match,),
            ).fetchone()[0] == 0
            assert not build(db, BEFORE).players
            checkpoint_at = db.execute(
                "SELECT checkpoint_created_at FROM live_model_state_checkpoints"
            ).fetchone()[0]
            assert ingested <= checkpoint_at
            writer.commit()
        assert db.execute(
            "SELECT count(*) FROM match_result_observations WHERE match_id = %s",
            (match,),
        ).fetchone()[0] == 1
        expected = cold(db, AFTER)[0]
        assert expected.players
        actual = build(db, AFTER)
        assert encode(actual) == encode(expected)
    finally:
        db.execute("DELETE FROM live_model_state_checkpoints")


def test_stats_committed_after_checkpoint_are_not_lost(db, migrated_postgres):
    import psycopg

    db.execute("DELETE FROM live_model_state_checkpoints")
    try:
        match, ids = _seed(db, stats=False)
        with psycopg.connect(migrated_postgres) as writer:
            _stats(writer, match, ids, OLD)
            assert not build_agent2_history_snapshot(db, BEFORE).players
            writer.commit()
        expected = _agent2_full_snapshot(db, AFTER)[0]
        assert expected.players
        actual = build_agent2_history_snapshot(db, AFTER)
        assert encode_agent2_snapshot(actual) == encode_agent2_snapshot(expected)
    finally:
        db.execute("DELETE FROM live_model_state_checkpoints")


@pytest.mark.parametrize("agent", [2, 3])
def test_unchanged_history_keeps_warm_cache_path(db, capsys, agent):
    build, cold, encode = {
        2: (build_agent2_history_snapshot, _agent2_full_snapshot, encode_agent2_snapshot),
        3: (build_agent3_history_snapshot, _agent3_bootstrap_snapshot, encode_agent3_snapshot),
    }[agent]
    with db.transaction(force_rollback=True):
        db.execute("DELETE FROM live_model_state_checkpoints")
        _seed(db)
        assert build(db, BEFORE).players
        capsys.readouterr()
        actual = build(db, AFTER)
        output = capsys.readouterr().out
        if agent == 2:
            # Migration 0030 disables the incremental Agent 2 cache path until a
            # certified contested-aware checkpoint exists.
            assert "MODEL_CACHE_BYPASS" in output
        else:
            assert "MODEL_CACHE_HIT" in output
        assert encode(actual) == encode(cold(db, AFTER)[0])


@pytest.mark.parametrize("agent", [2, 3])
def test_compatible_fixture_version_committed_after_checkpoint_rebuilds(db, migrated_postgres, capsys, agent):
    """Historical fixture correction changes the cached surface without a result delta."""
    import psycopg

    build, cold, encode = {
        2: (build_agent2_history_snapshot, _agent2_full_snapshot, encode_agent2_snapshot),
        3: (build_agent3_history_snapshot, _agent3_bootstrap_snapshot, encode_agent3_snapshot),
    }[agent]
    db.execute("DELETE FROM live_model_state_checkpoints")
    try:
        match, _ = _seed(db, version_at=OLD-timedelta(hours=1))
        with psycopg.connect(migrated_postgres) as writer:
            writer.execute("""
                INSERT INTO match_versions (match_id, player_1_id, player_2_id, match_start_at,
                    tour_scope, competition_tier, surface, round_code, best_of_sets,
                    qualifying_flag, match_status, source_observed_at, as_of)
                SELECT match_id,player_1_id,player_2_id,match_start_at,tour_scope,
                    competition_tier,'CLAY',round_code,best_of_sets,qualifying_flag,
                    match_status,%s,%s
                FROM match_versions WHERE match_id=%s
            """,(OLD,OLD,match))
            previous = build(db, BEFORE)
            assert previous.players
            writer.commit()
        expected = cold(db, AFTER)[0]
        assert expected.players and encode(previous) != encode(expected)
        capsys.readouterr()
        actual = build(db, AFTER)
        output = capsys.readouterr().out
        if agent == 2:
            assert "MODEL_CACHE_BYPASS" in output
        else:
            assert "reason=HISTORY_VISIBILITY_CHANGED" in output
        assert encode(actual) == encode(expected)
    finally:
        db.execute("DELETE FROM live_model_state_checkpoints")
