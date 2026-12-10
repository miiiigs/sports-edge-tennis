from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from sports_edge_tennis.data.agent1_history import _bridged_player_pair, load_agent1_history
from sports_edge_tennis.data.agent3_history import (
    Agent3HistoricalMatch,
    build_history_snapshot,
    load_agent3_history,
)
from sports_edge_tennis.data.normalize import normalize_person_lookup
from sports_edge_tennis.live import history_refresh
from sports_edge_tennis.live.history_refresh import (
    HistoryRefreshError,
    fetch_api_tennis_fixture_window,
    parse_terminal_result,
    refresh_history_chunk,
)
from sports_edge_tennis.runner.agent3_live_snapshot import build_live_agent3_history_snapshot


def _received(hour: int = 3) -> datetime:
    return datetime(2026, 9, 9, hour, 0, tzinfo=UTC)


def _fixture(**overrides):
    payload = {
        "event_key": "990001",
        "tournament_key": "7701",
        "tournament_name": "ATP Winston Salem",
        "event_type_type": "Atp Singles",
        "event_date": "2026-08-15",
        "event_time": "12:00",
        "event_status": "Finished",
        "event_first_player": "Carlos Alcaraz",
        "event_second_player": "Alex Example",
        "first_player_key": "api-alcaraz",
        "second_player_key": "api-example",
        "event_surface": "Hard",
        "event_round": "R32",
        "event_winner": "First Player",
        "event_final_result": "2 - 0",
    }
    payload.update(overrides)
    return payload


def _fetch_at(received_at: datetime, fixtures: list[dict]):
    def fetch(_api_key: str, _start: date, _end: date):
        return received_at, fixtures

    return fetch


def test_parse_terminal_result_maps_completed_retired_and_cancelled():
    completed = parse_terminal_result(_fixture())
    assert completed is not None
    assert completed.outcome_status == "COMPLETED"
    assert completed.winner_side == 1
    assert completed.retired_side is None
    assert (completed.sets_won_player_1, completed.sets_won_player_2) == (2, 0)

    retired = parse_terminal_result(
        _fixture(event_status="Retired", event_winner="Second Player", event_final_result="0 - 1")
    )
    assert retired is not None
    assert retired.outcome_status == "RETIRED"
    assert retired.winner_side == 2
    assert retired.retired_side == 1

    cancelled = parse_terminal_result(
        _fixture(event_status="Cancelled", event_winner="First Player", event_final_result="-")
    )
    assert cancelled is not None
    assert cancelled.outcome_status == "CANCELLED"
    assert cancelled.winner_side is None


def test_parse_terminal_result_allows_winnerless_walkover_only():
    result = parse_terminal_result(
        _fixture(event_status="Walkover", event_winner=None, event_final_result="-")
    )
    assert result is not None
    assert result.outcome_status == "WALKOVER"
    assert result.winner_side is None
    assert result.retired_side is None

    for event_status in ("Finished", "Retired"):
        with pytest.raises(HistoryRefreshError, match="missing_terminal_winner"):
            parse_terminal_result(_fixture(event_status=event_status, event_winner=""))


def test_two_word_api_tennis_walk_over_is_terminal_and_void_eligible():
    for status in ("Walkover", "Walk Over", "walk over"):
        row = parse_terminal_result(
            _fixture(event_status=status, event_winner="Second Player")
        )
        assert row is not None
        assert row.outcome_status == "WALKOVER"
        assert row.winner_side == 2


def test_parse_terminal_result_fails_closed_without_terminal_winner():
    with pytest.raises(HistoryRefreshError, match="missing_terminal_winner"):
        parse_terminal_result(_fixture(event_winner=""))


def test_fetch_fixture_window_uses_one_bounded_provider_request(monkeypatch):
    calls = []

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"success": 1, "result": [_fixture()]}

    def fake_get(url, *, params, timeout):
        calls.append((url, params, timeout))
        return Response()

    monkeypatch.setattr(history_refresh.requests, "get", fake_get)
    received_at, fixtures = fetch_api_tennis_fixture_window(
        "secret",
        date(2026, 8, 1),
        date(2026, 8, 31),
        clock=lambda: _received(),
    )

    assert received_at == _received()
    assert fixtures == [_fixture()]
    assert len(calls) == 1
    assert calls[0][1]["method"] == "get_fixtures"
    assert calls[0][1]["date_start"] == "2026-08-01"
    assert calls[0][1]["date_stop"] == "2026-08-31"
    assert calls[0][1]["timezone"] == "UTC"

    with pytest.raises(ValueError, match="31 days"):
        fetch_api_tennis_fixture_window(
            "secret",
            date(2026, 1, 1),
            date(2026, 2, 1),
        )


def test_refresh_persists_completed_result_once_and_preserves_pit_visibility(
    db: psycopg.Connection,
):
    received_at = _received()
    outcome = refresh_history_chunk(
        db,
        api_key="secret",
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 15),
        fetch_window=_fetch_at(received_at, [_fixture()]),
    )

    assert outcome.fixtures_seen == 1
    assert outcome.fixtures_ingested == 1
    assert outcome.results_inserted == 1
    assert outcome.results_unchanged == 0
    persisted = db.execute(
        """
        SELECT outcome_status::text, winner_side, sets_won_player_1, sets_won_player_2,
               source_observed_at, as_of
        FROM match_result_observations
        """
    ).fetchone()
    assert persisted == ("COMPLETED", 1, 2, 0, received_at, received_at)

    assert load_agent3_history(db, cutoff=received_at - timedelta(microseconds=1)) == []
    history = load_agent3_history(db, cutoff=received_at + timedelta(seconds=1))
    assert len(history) == 1
    assert history[0].visibility_cohort == received_at
    assert history[0].recency_anchor == datetime(2026, 8, 15, 12, 0, tzinfo=UTC)


def test_refresh_semantically_dedupes_and_appends_provider_correction(db: psycopg.Connection):
    first_at = _received(3)
    second_at = _received(4)
    third_at = _received(5)

    first = refresh_history_chunk(
        db,
        api_key="secret",
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 15),
        fetch_window=_fetch_at(first_at, [_fixture()]),
    )
    duplicate = refresh_history_chunk(
        db,
        api_key="secret",
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 15),
        fetch_window=_fetch_at(second_at, [_fixture()]),
    )
    correction = refresh_history_chunk(
        db,
        api_key="secret",
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 15),
        fetch_window=_fetch_at(
            third_at,
            [_fixture(event_winner="Second Player", event_final_result="1 - 2")],
        ),
    )

    assert first.results_inserted == 1
    assert duplicate.results_inserted == 0
    assert duplicate.results_unchanged == 1
    assert correction.results_inserted == 1
    assert db.execute("SELECT count(*) FROM match_result_observations").fetchone()[0] == 2
    latest = db.execute(
        """
        SELECT winner_side, sets_won_player_1, sets_won_player_2
        FROM match_result_observations
        ORDER BY as_of DESC
        LIMIT 1
        """
    ).fetchone()
    assert latest == (2, 1, 2)


def _seed_historical_identity(db: psycopg.Connection, name: str) -> int:
    visible_at = datetime(2025, 8, 1, 12, 0, tzinfo=UTC)
    player_id = db.execute(
        "INSERT INTO players (canonical_name, status) VALUES (%s, 'ACTIVE') RETURNING player_id",
        (name,),
    ).fetchone()[0]
    opponent_id = db.execute(
        "INSERT INTO players (canonical_name, status) VALUES ('Historical Opponent', 'ACTIVE') RETURNING player_id"
    ).fetchone()[0]
    db.execute(
        """
        INSERT INTO player_source_ids
            (player_id, source_system, source_player_id, created_at)
        VALUES (%s, 'SACKMANN', 'hist-player', %s)
        """,
        (player_id, visible_at),
    )
    db.execute(
        """
        INSERT INTO player_source_ids
            (player_id, source_system, source_player_id, created_at)
        VALUES (%s, 'SACKMANN', 'hist-opponent', %s)
        """,
        (opponent_id, visible_at),
    )
    db.execute(
        """
        INSERT INTO player_aliases (
            player_id, source_system, alias, normalized_alias,
            first_observed_at, last_observed_at, created_at, updated_at
        ) VALUES (%s, 'TENNIS_DATA', %s, %s, %s, %s, %s, %s)
        """,
        (
            player_id,
            name,
            normalize_person_lookup(name),
            visible_at,
            visible_at,
            visible_at,
            visible_at,
        ),
    )
    tournament_id = db.execute(
        """
        INSERT INTO tournaments (canonical_name, tour_scope, competition_tier)
        VALUES ('Historical Open', 'ATP_MAIN', 'ATP_250') RETURNING tournament_id
        """
    ).fetchone()[0]
    edition_id = db.execute(
        """
        INSERT INTO tournament_editions (
            tournament_id, season_year, edition_name, surface, start_date
        ) VALUES (%s, 2025, 'Historical Open 2025', 'HARD', '2025-08-01')
        RETURNING tournament_edition_id
        """,
        (tournament_id,),
    ).fetchone()[0]
    match_id = db.execute(
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition_id,),
    ).fetchone()[0]
    db.execute(
        """
        INSERT INTO match_versions (
            match_id, player_1_id, player_2_id, match_start_at, tour_scope,
            competition_tier, surface, round_code, best_of_sets, qualifying_flag,
            match_status, source_observed_at, as_of
        ) VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_250', 'HARD', 'R32', 3,
                  FALSE, 'COMPLETED', %s, %s)
        """,
        (match_id, player_id, opponent_id, visible_at - timedelta(hours=2), visible_at, visible_at),
    )
    db.execute(
        """
        INSERT INTO match_result_observations (
            match_id, outcome_status, winner_side, source_observed_at, as_of
        ) VALUES (%s, 'COMPLETED', 1, %s, %s)
        """,
        (match_id, visible_at, visible_at),
    )
    return int(player_id)


def test_agent3_history_bridges_new_api_results_to_existing_historical_identity(
    db: psycopg.Connection,
):
    historical_id = _seed_historical_identity(db, "Carlos Alcaraz")
    received_at = _received()
    refresh_history_chunk(
        db,
        api_key="secret",
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 15),
        fetch_window=_fetch_at(received_at, [_fixture()]),
    )

    history = load_agent3_history(db, cutoff=received_at + timedelta(seconds=1))
    recent = next(item for item in history if item.match_start_at.year == 2026)
    assert recent.player_1_id == historical_id

    api_player_id = db.execute(
        """
        SELECT player_id FROM player_source_ids
        WHERE source_system = 'API_TENNIS' AND source_player_id = 'api-alcaraz'
        """
    ).fetchone()[0]
    assert api_player_id != historical_id


def test_agent1_history_bridges_api_results_only_when_opted_in(
    db: psycopg.Connection,
):
    historical_id = _seed_historical_identity(db, "Carlos Alcaraz")
    received_at = _received()
    refresh_history_chunk(
        db,
        api_key="secret",
        start_date=date(2026, 8, 15),
        end_date=date(2026, 8, 15),
        fetch_window=_fetch_at(received_at, [_fixture()]),
    )
    api_player_id = db.execute(
        """
        SELECT player_id FROM player_source_ids
        WHERE source_system = 'API_TENNIS' AND source_player_id = 'api-alcaraz'
        """
    ).fetchone()[0]
    assert api_player_id != historical_id
    cutoff = received_at + timedelta(seconds=1)

    # Production default is unchanged: the API-Tennis result stays on the live ID.
    default = load_agent1_history(db, cutoff=cutoff)
    recent_default = next(item for item in default if item.match_start_at.year == 2026)
    assert recent_default.player_1_id == api_player_id

    bridged = load_agent1_history(db, cutoff=cutoff, bridge_model_identities=True)
    recent = next(item for item in bridged if item.match_start_at.year == 2026)
    assert recent.player_1_id == historical_id
    assert recent.player_2_id == recent_default.player_2_id
    assert [item.match_id for item in bridged] == [item.match_id for item in default]

    # Before the API result is visible, opting in changes nothing.
    earlier = received_at - timedelta(days=1)
    assert load_agent1_history(db, cutoff=earlier, bridge_model_identities=True) == load_agent1_history(
        db, cutoff=earlier
    )


def test_agent1_bridged_pair_keeps_both_ids_when_bridges_collide():
    assert _bridged_player_pair({10: 1, 20: 1}, 10, 20) == (10, 20)
    assert _bridged_player_pair({10: 1}, 10, 20) == (1, 20)
    assert _bridged_player_pair({}, 10, 20) == (10, 20)


def test_agent3_snapshots_use_match_time_for_decay_only_after_visibility():
    visible_at = _received()
    match_at = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)
    observation = Agent3HistoricalMatch(
        match_id=1,
        player_1_id=1,
        player_2_id=2,
        match_start_at=match_at,
        surface="HARD",
        tour_scope="ATP_MAIN",
        competition_tier="ATP_250",
        outcome_status="COMPLETED",
        winner_side=1,
        result_source_observed_at=visible_at,
        result_as_of=visible_at,
        version_source_observed_at=visible_at,
        version_as_of=visible_at,
    )

    before = build_history_snapshot([observation], cutoff=visible_at)
    assert before.players == {}

    cutoff = visible_at + timedelta(seconds=1)
    reference = build_history_snapshot([observation], cutoff=cutoff)
    optimized = build_live_agent3_history_snapshot([observation], cutoff=cutoff)
    assert reference.players[1].all_observations[0].observed_at == match_at
    assert optimized.players[1].all_observations[0].observed_at == match_at

    invalid_start = Agent3HistoricalMatch(
        **{**observation.__dict__, "match_start_at": visible_at + timedelta(days=1)}
    )
    assert invalid_start.recency_anchor == visible_at


def test_history_fetch_provider_failure_only_logs_safe_category(monkeypatch):
    from sports_edge_tennis.live.transport import TransportError

    class FailureResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"success": 0, "error": "Subscription expired KEY_SECRET_99"}

    monkeypatch.setattr(history_refresh.requests, "get", lambda *args, **kwargs: FailureResponse())
    with pytest.raises(TransportError) as exc_info:
        fetch_api_tennis_fixture_window("KEY_SECRET_99", date(2026, 10, 10), date(2026, 10, 11))
    assert exc_info.value.kind == "PROVIDER_ERROR"
    assert "diagnostic=ACCOUNT_OR_PLAN" in str(exc_info.value)
    assert "KEY_SECRET_99" not in str(exc_info.value)

def test_parse_terminal_result_preserves_awarded_as_defaulted_with_winner():
    result = parse_terminal_result(
        _fixture(event_status="Awarded", event_winner="First Player", event_final_result="-")
    )
    assert result is not None
    assert result.outcome_status == "DEFAULTED"
    assert result.winner_side == 1
    assert result.retired_side is None

    with pytest.raises(HistoryRefreshError, match="missing_terminal_winner"):
        parse_terminal_result(
            _fixture(event_status="Awarded", event_winner=None, event_final_result="-")
        )


def _brian_refresh(db, fixtures, hour=3):
    return refresh_history_chunk(
        db, api_key="unused", start_date=date(2026,8,15),
        end_date=date(2026,8,15), fetch_window=_fetch_at(_received(hour), fixtures),
    )


def _brian_winners(db):
    return db.execute("SELECT winner_side FROM match_result_observations ORDER BY as_of").fetchall()


def _brian_opposite():
    return _fixture(event_winner="Second Player",event_final_result="1 - 2")


@pytest.mark.parametrize("reverse",[True,False])
def test_brian_dec10_conflicting_response_does_not_write(db, reverse):
    rows=[_fixture(),_brian_opposite()]
    with pytest.raises(ValueError,match="conflicting"):
        _brian_refresh(db, rows[::-1] if reverse else rows)
    assert _brian_winners(db)==[]


def test_brian_dec10_conflicting_exact_clock_and_older_replay(db):
    first=_brian_refresh(db,[_fixture()])
    retry=_brian_refresh(db,[_fixture()])
    assert (first.results_inserted,retry.results_inserted,retry.results_unchanged)==(1,0,1)
    with pytest.raises(ValueError,match="conflicting"):
        _brian_refresh(db,[_brian_opposite()])
    assert _brian_winners(db)==[(1,)]
    corrected=_brian_refresh(db,[_brian_opposite()],4)
    assert corrected.results_inserted==1
    # The incoming old-clock content agrees with latest but contradicts its
    # actual historical observation. It must not be called an unchanged retry.
    with pytest.raises(ValueError,match="conflicting"):
        _brian_refresh(db,[_brian_opposite()],3)
    assert _brian_winners(db)==[(1,),(2,)]


def test_brian_dec10_result_only_invalidates_both_and_rollback(db, monkeypatch):
    _brian_refresh(db,[_fixture()])
    calls=[]
    monkeypatch.setattr(history_refresh,"_invalidate_model_checkpoint",lambda c,k:calls.append(k))
    _brian_refresh(db,[_brian_opposite()],4)
    assert sorted(calls)==["AGENT_2_HIERARCHICAL_MARKOV","AGENT_3_INTRANSITIVITY"]
    def fail(c,k):
        raise RuntimeError("synthetic invalidation failure")
    monkeypatch.setattr(history_refresh,"_invalidate_model_checkpoint",fail)
    with pytest.raises(RuntimeError,match="synthetic invalidation failure"):
        _brian_refresh(db,[_fixture()],5)
    assert _brian_winners(db)==[(1,),(2,)]


def test_brian_dec10_no_phantom_insert_count(db,monkeypatch):
    from sports_edge_tennis.data.repository import HistoricalRepository
    monkeypatch.setattr(HistoricalRepository,"insert_match_result",lambda self,**kwargs:False)
    result=_brian_refresh(db,[_fixture()])
    assert (result.results_inserted,result.results_unchanged)==(0,1)
    assert _brian_winners(db)==[]


def test_brian_dec10_identical_and_incidental_duplicates(db):
    original=_fixture()
    for rows in ([original,original.copy()], [original,dict(original,event_test_note="unrelated metadata")]):
        result=_brian_refresh(db,rows)
        assert result.results_inserted+result.results_unchanged==1
    assert _brian_winners(db)==[(1,)]
