"""Offline regressions. Use only an empty disposable PostgreSQL cluster."""

from datetime import date

import pytest
from sports_edge_tennis.data.repository import HistoricalRepository
from sports_edge_tennis.live import history_refresh as hr
from tests.test_api_tennis_history_refresh import _fetch_at, _fixture, _received


@pytest.fixture(autouse=True)
def clean_derived_state(db):
    from sports_edge_tennis.runner.live_model_cache import (
        ensure_live_model_checkpoint_table,
    )

    ensure_live_model_checkpoint_table(db)
    db.execute("DELETE FROM live_model_state_checkpoints")
    yield
    db.execute("DELETE FROM live_model_state_checkpoints")


def run(db, rows, h=3):
    return hr.refresh_history_chunk(
        db,
        api_key="unused",
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 15),
        fetch_window=_fetch_at(_received(h), rows),
    )


def values(db):
    return db.execute(
        "SELECT winner_side FROM match_result_observations ORDER BY as_of"
    ).fetchall()


def opposite():
    return _fixture(event_winner="Second Player", event_final_result="1 - 2")


@pytest.mark.parametrize("reverse", [True, False])
def test_same_batch(db, reverse):
    rows = [_fixture(), opposite()]
    with pytest.raises(ValueError, match="conflicting"):
        run(db, rows[::-1] if reverse else rows)
    assert values(db) == []


def test_separate_calls_same_clocks(db):
    run(db, [_fixture()])
    with pytest.raises(ValueError, match="conflicting"):
        run(db, [opposite()])
    assert values(db) == [(1,)]


def test_retry_and_later_correction(db):
    run(db, [_fixture()])
    x = run(db, [_fixture()])
    assert (x.results_inserted, x.results_unchanged) == (0, 1)
    y = run(db, [opposite()], 4)
    z = run(db, [opposite()], 4)
    assert (y.results_inserted, z.results_inserted) == (1, 0)
    assert values(db) == [(1,), (2,)]


def test_result_only_invalidates_both(db, monkeypatch):
    calls = []
    monkeypatch.setattr(
        hr, "_invalidate_model_checkpoint", lambda conn, key: calls.append(key)
    )
    run(db, [_fixture()])
    calls.clear()
    run(db, [opposite()], 4)
    assert sorted(calls) == ["AGENT_2_HIERARCHICAL_MARKOV", "AGENT_3_INTRANSITIVITY"]


def test_no_phantom_count(db, monkeypatch):
    monkeypatch.setattr(
        HistoricalRepository, "insert_match_result", lambda self, **kwargs: False
    )
    x = run(db, [_fixture()])
    assert (x.results_inserted, x.results_unchanged) == (0, 1)
    assert not values(db)


def test_checkpoint_rows_deleted_only_when_needed(db):
    from sports_edge_tennis.runner.live_model_cache import (
        ensure_live_model_checkpoint_table,
    )

    run(db, [_fixture()])
    ensure_live_model_checkpoint_table(db)
    for key in ["AGENT_2_HIERARCHICAL_MARKOV", "AGENT_3_INTRANSITIVITY", "OTHER"]:
        db.execute(
            """INSERT INTO live_model_state_checkpoints
            (checkpoint_key,state_schema_version,model_version,feature_version,
             checkpoint_cutoff,payload,payload_sha256,payload_bytes)
            VALUES (%s,'a','b','c',%s,%s,%s,0)""",
            (key, _received(), b"", "0" * 64),
        )
    run(db, [_fixture()], 4)
    assert db.execute(
        "SELECT count(*) FROM live_model_state_checkpoints"
    ).fetchone() == (3,)
    run(db, [opposite()], 5)
    assert db.execute(
        "SELECT checkpoint_key FROM live_model_state_checkpoints"
    ).fetchall() == [("OTHER",)]


def test_invalidation_failure_rolls_back_correction(db, monkeypatch):
    run(db, [_fixture()])

    def fail(*args):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(hr, "_invalidate_model_checkpoint", fail)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        run(db, [opposite()], 4)
    assert values(db) == [(1,)]


@pytest.mark.parametrize("opposed", [True, False])
def test_two_writers(db, postgres_dsn, opposed):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    import psycopg
    from tests.test_official_settlement_adapter import START, seed

    match, ingest = seed(db)
    ready = Barrier(2, timeout=10)

    def writer(side):
        with psycopg.connect(postgres_dsn, autocommit=True) as c:
            ready.wait()
            try:
                return HistoricalRepository(c, ingest).insert_match_result(
                    match_id=match,
                    outcome_status="COMPLETED",
                    winner_side=side,
                    retired_side=None,
                    sets_won_player_1=None,
                    sets_won_player_2=None,
                    games_won_player_1=None,
                    games_won_player_2=None,
                    scoreline_text=None,
                    source_observed_at=START,
                    as_of=START,
                )
            except ValueError as exc:
                assert "conflicting result" in str(exc)
                return "conflict"

    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(writer, [1, 2 if opposed else 1]))
    assert got.count(True) == 1
    assert ("conflict" if opposed else False) in got
    assert len(values(db)) == 1


def test_repeated_identical_event(db):
    out = run(db, [_fixture(), _fixture()])
    assert values(db) == [(1,)] and out.results_inserted == 1


@pytest.mark.parametrize(
    "mode",
    ["late", "revision", "walkover", "future", "quiet", "asof", "old_source", "legacy"],
)
def test_snapshot_matches_fresh(db, mode):
    from datetime import timedelta

    from sports_edge_tennis.runner import inputs
    from tests.test_agent2_history import (
        _insert_match_shell,
        _insert_match_version,
        _insert_player,
        _insert_result,
        _insert_stat,
    )

    def clock(h):
        return _received(h) - timedelta(days=4 if mode == "old_source" else 0)

    p, q = _insert_player(db, "First Alpha"), _insert_player(db, "Second Beta")
    common = {
        "tour_scope": "ATP_MAIN",
        "competition_tier": "GRAND_SLAM",
        "surface": "HARD",
    }
    m, _ = _insert_match_shell(
        db,
        tournament_name="Australian Open",
        season_year=2026,
        start_date="2026-01-10",
        end_date="2026-01-28",
        **common,
    )
    _insert_match_version(
        db,
        match_id=m,
        player_1_id=p,
        player_2_id=q,
        round_code="R32",
        best_of_sets=5,
        qualifying_flag=False,
        match_status="SCHEDULED",
        match_start_at=clock(2),
        source_observed_at=clock(1),
        as_of=clock(1),
        **common,
    )
    _insert_result(
        db,
        match_id=m,
        outcome_status="COMPLETED",
        winner_side=1,
        source_observed_at=clock(3),
        as_of=_received(5 if mode == "old_source" else 3),
    )

    def points(h, sv, eff=None):
        for i, player in enumerate((p, q)):
            _insert_stat(
                db,
                match_id=m,
                player_id=player,
                source_record_id=f"{m}-{player}-{h}",
                source_observed_at=_received(h),
                as_of=_received(eff or h),
                service_points_played=60,
                first_serve_points_won=sv[i] - 10,
                second_serve_points_won=10,
                return_points_won=60 - sv[1 - i],
                source_system="API_TENNIS",
            )

    if mode != "late":
        points(3, (39, 36))
    old = inputs.build_agent2_history_snapshot(db, _received(4))
    if mode == "walkover":
        _insert_result(
            db,
            match_id=m,
            outcome_status="WALKOVER",
            winner_side=1,
            source_observed_at=_received(5),
            as_of=_received(5),
        )
    elif mode == "asof":
        points(4, (43, 32), 6)
    elif mode not in ("quiet", "old_source"):
        points(7 if mode == "future" else 5, (43, 32))
    assert db.execute(
        "SELECT checkpoint_cutoff FROM live_model_state_checkpoints WHERE checkpoint_key=%s",
        (inputs.AGENT2_CACHE_KEY,),
    ).fetchone() == (_received(4),)
    if mode == "legacy":
        # Simulate v1 advancing its time but retaining the stale, valid payload.
        db.execute(
            """UPDATE live_model_state_checkpoints SET state_schema_version='live_model_state_v1',
            checkpoint_created_at=clock_timestamp(),checkpoint_cutoff=%s WHERE checkpoint_key=%s""",
            (_received(5), inputs.AGENT2_CACHE_KEY),
        )
    actual = inputs.build_agent2_history_snapshot(db, _received(6))
    reference, n = inputs._agent2_full_snapshot(db, _received(6))
    assert n == 1
    assert bool(reference.players) == (mode != "walkover")
    assert (old == reference) == (mode in ("future", "quiet"))
    if mode != "walkover":
        expected = (39, 36) if mode in ("quiet", "future", "old_source") else (43, 32)
        assert (
            tuple(reference.players[k].overall_serve_points_won for k in (p, q))
            == expected
        )
        assert reference.population.global_service_points_played == 120
    assert actual == reference


def test_surface_fill_drops_checkpoint(db):
    from sports_edge_tennis.runner import inputs
    from tests.test_authoritative_surface_recovery import (
        _edition,
        _player,
        _providers,
        recover_authoritative_surfaces,
    )

    _edition(
        db,
        name="Recovery Open",
        season=2026,
        competition_id="sr:competition:1",
        p1=_player(db, "Alpha, One"),
        p2=_player(db, "Beta, Two"),
    )
    fetch_seasons, fetch_info, calls = _providers("Clay")
    inputs.build_agent2_history_snapshot(db, _received(4))

    def exists():
        return db.execute(
            "SELECT 1 FROM live_model_state_checkpoints WHERE checkpoint_key=%s",
            (inputs.AGENT2_CACHE_KEY,),
        ).fetchone()

    assert exists()
    recover_authoritative_surfaces(
        db, api_key="k", fetch_seasons=fetch_seasons, fetch_info=fetch_info
    )
    assert calls == {"seasons": 1, "info": 1}
    assert not exists()


def test_replayed_old_conflict_matching_latest(db):
    run(db, [_fixture()], 3)
    run(db, [opposite()], 4)
    with pytest.raises(ValueError, match="conflicting"):
        run(db, [opposite()], 3)
    assert values(db) == [(1,), (2,)]
