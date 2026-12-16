from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import sports_edge_tennis.live.oddspapi_odds as oddspapi_odds
from sports_edge_tennis.live.oddspapi import (
    ODDSPAPI_PLAN_BOOKMAKERS,
    merge_oddspapi_odds_books,
)
from sports_edge_tennis.live.oddspapi_reconciliation import OddspapiEventResolution
from sports_edge_tennis.market.policy import is_fresh
from sports_edge_tennis.odds.contracts import LiveOddsReconciliation
from sports_edge_tennis.odds.normalizer import source_snapshot_id


FIXTURE_ID = "id1203477074753146"


class _TxConn:
    """Ingestion wraps each event's reconciliation in a transaction."""

    def transaction(self):
        return nullcontext()


def _price(price):
    return {"active": True, "price": price}


def _book(price_1, price_2):
    return {
        "suspended": False,
        "markets": {
            "121": {
                "marketActive": True,
                "outcomes": {
                    "121": {"players": {"0": _price(price_1)}},
                    "122": {"players": {"0": _price(price_2)}},
                },
            }
        },
    }


def _board_payload() -> dict:
    return {
        "fixtureId": FIXTURE_ID,
        "sportId": 12,
        "tournamentId": 34770,
        "participant1Id": 145122,
        "participant1Name": "M. Martineau",
        "participant2Id": 53483,
        "participant2Name": "D. Masur",
        "startTime": "2026-09-24T09:40:00Z",
        "bookmakerOdds": {
            "pinnacle+30": _book(2.02, 1.854),
            "1xbet": _book(1.89, 1.79),
            "unibet": _book(1.90, 1.86),
            "bet365": _book(1.87, 1.77),
        },
    }


def _install_fakes(monkeypatch, *, resolutions):
    captured = []
    calls = {"reconcile": 0}

    def fake_reconcile(conn, *, envelope, candidate_match_ids, as_of, persist=True, **_window):
        assert envelope.fixture_id == FIXTURE_ID
        # Count persisting reconciliations; ingestion also runs a read-only
        # preview pass to detect matches claimed by two fixtures.
        if persist:
            calls["reconcile"] += 1
        return resolutions

    def fake_ingest(conn, observation):
        captured.append(observation)
        return LiveOddsReconciliation(normalized_inserted=2)

    monkeypatch.setattr(oddspapi_odds, "reconcile_oddspapi_event", fake_reconcile)
    monkeypatch.setattr(oddspapi_odds, "ingest_provider_observation", fake_ingest)
    return captured, calls


def test_warm_cache_board_rows_produce_fresh_observations(monkeypatch):
    received_at = datetime(2026, 9, 24, 9, 6, 56, tzinfo=UTC)
    payload = _board_payload()
    merged = merge_oddspapi_odds_books(
        [],
        [payload],
        trusted_fixture_ids=(FIXTURE_ID,),
    )
    assert len(merged) == 1

    captured, _ = _install_fakes(
        monkeypatch,
        resolutions=OddspapiEventResolution("EXISTING", 130870, None, 1),
    )
    outcome = oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(),
        payload_rows=merged,
        received_at=received_at,
        candidate_match_ids=(130870,),
    )

    assert outcome.existing_events == 1
    assert {observation.markets[0].provider_bookmaker_key for observation in captured} == set(
        ODDSPAPI_PLAN_BOOKMAKERS
    )
    assert all(observation.provider_event_id == FIXTURE_ID for observation in captured)
    assert all(observation.observation_time == received_at for observation in captured)
    assert all(
        is_fresh(observation.observation_time, received_at, 15)
        for observation in captured
    )


def test_no_discovery_and_no_cache_fails_closed(monkeypatch):
    payload = _board_payload()
    merged = merge_oddspapi_odds_books([], [payload], trusted_fixture_ids=())
    assert merged == []

    captured, calls = _install_fakes(
        monkeypatch,
        resolutions=OddspapiEventResolution("UNMATCHED", None, None, 0),
    )
    outcome = oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(),
        payload_rows=merged,
        received_at=datetime(2026, 9, 24, 9, 6, 56, tzinfo=UTC),
        candidate_match_ids=(130870,),
    )
    assert captured == []
    assert calls["reconcile"] == 0
    assert outcome.normalized_quotes == 0


def test_cached_identity_mismatch_is_rejected(monkeypatch):
    payload = _board_payload()
    merged = merge_oddspapi_odds_books(
        [], [payload], trusted_fixture_ids=(FIXTURE_ID,)
    )
    captured, _ = _install_fakes(
        monkeypatch,
        resolutions=OddspapiEventResolution("CONFLICT", None, None, 1),
    )
    outcome = oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(),
        payload_rows=merged,
        received_at=datetime(2026, 9, 24, 9, 6, 56, tzinfo=UTC),
        candidate_match_ids=(999,),
    )
    assert captured == []
    assert outcome.conflict_events == 1
    assert outcome.normalized_quotes == 0


def test_replayed_board_snapshot_is_not_processed_twice(monkeypatch):
    received_at = datetime(2026, 9, 24, 9, 6, 56, tzinfo=UTC)
    payload = _board_payload()
    captured, calls = _install_fakes(
        monkeypatch,
        resolutions=OddspapiEventResolution("EXISTING", 130870, None, 1),
    )
    outcome = oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(),
        payload_rows=[payload, payload],
        received_at=received_at,
        candidate_match_ids=(130870,),
    )
    assert calls["reconcile"] == 1
    assert len(captured) == len(ODDSPAPI_PLAN_BOOKMAKERS)
    assert outcome.provider_events_seen == 1


def test_hourly_refresh_advances_market_observation(monkeypatch):
    first = datetime(2026, 9, 24, 8, 7, 40, tzinfo=UTC)
    second = first + timedelta(minutes=59)

    captured, _ = _install_fakes(
        monkeypatch,
        resolutions=OddspapiEventResolution("EXISTING", 130870, None, 1),
    )
    oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(),
        payload_rows=[_board_payload()],
        received_at=first,
        candidate_match_ids=(130870,),
    )
    first_observations = list(captured)
    captured.clear()
    oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(),
        payload_rows=[_board_payload()],
        received_at=second,
        candidate_match_ids=(130870,),
    )
    second_observations = list(captured)

    assert first_observations and second_observations
    assert first_observations[0].observation_time == first
    assert second_observations[0].observation_time == second
    assert (
        source_snapshot_id(
            observation=first_observations[0],
            market=first_observations[0].markets[0],
        )
        != source_snapshot_id(
            observation=second_observations[0],
            market=second_observations[0].markets[0],
        )
    )


def test_conflicting_fixture_states_cannot_be_overwritten_by_last_book():
    from itertools import product
    from sports_edge_tennis.odds.providers.oddspapi_tennis import extract_oddspapi_match_winner_prices
    base = _board_payload()
    base["statusId"] = 0
    discovery = {k:v for k,v in base.items() if k != "bookmakerOdds"}
    for a,b in product((0,1,2,3,None),repeat=2):
        rows = [dict(discovery,statusId=a,bookmakerOdds={"pinnacle+30":base["bookmakerOdds"]["pinnacle+30"]}),
                dict(discovery,statusId=b,bookmakerOdds={"bet365":base["bookmakerOdds"]["bet365"]})]
        for ordered in (rows,rows[::-1]):
            merged, = merge_oddspapi_odds_books([discovery],ordered)
            for book in ("pinnacle+30","bet365"):
                if a == b == 0:
                    assert extract_oddspapi_match_winner_prices(merged,bookmaker=book)
                else:
                    assert merged["bookmakerOdds"][book]["_brazzy365_market_hold"]=="FIXTURE_STATE_CONFLICT"
                    assert extract_oddspapi_match_winner_prices(merged,bookmaker=book) is None
                    assert "statusId" not in merged


def test_cached_fixture_state_conflicts_also_hold_both_books():
    base = _board_payload()
    rows=[dict(base,statusId=1,bookmakerOdds={"pinnacle+30":base["bookmakerOdds"]["pinnacle+30"]}),
          dict(base,statusId=0,bookmakerOdds={"bet365":base["bookmakerOdds"]["bet365"]})]
    for ordered in (rows,rows[::-1]):
        merged,=merge_oddspapi_odds_books([],ordered,trusted_fixture_ids=(FIXTURE_ID,))
        assert all(p["_brazzy365_market_hold"]=="FIXTURE_STATE_CONFLICT"
                   for p in merged["bookmakerOdds"].values())


def test_multi_request_receipts_survive_merge_and_ingestion(monkeypatch):
    from sports_edge_tennis.live import oddspapi
    start = datetime(2026, 12, 4, 6, tzinfo=UTC)
    later = start + timedelta(seconds=9)
    base = _board_payload()
    def fetch(*args, bookmaker, **kwargs):
        at = start if bookmaker == "pinnacle+30" else later
        return at, [dict(base, bookmakerOdds={bookmaker: base["bookmakerOdds"][bookmaker]})]
    monkeypatch.setattr(oddspapi, "fetch_oddspapi_tennis_odds_by_tournaments", fetch)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)
    aggregate, rows, used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "synthetic", tournament_ids=(34770,), bookmakers=("pinnacle+30","bet365"))
    assert aggregate == later and used == 2
    captured, _ = _install_fakes(monkeypatch, resolutions=OddspapiEventResolution("EXISTING",130870,None,1))
    for ordered in (rows,rows[::-1]):
        captured.clear()
        merged = merge_oddspapi_odds_books([],ordered,trusted_fixture_ids=(FIXTURE_ID,))
        oddspapi_odds.ingest_oddspapi_tennis_odds(_TxConn(),payload_rows=merged,
            received_at=aggregate,candidate_match_ids=(130870,))
        clocks = {o.markets[0].provider_bookmaker_key:o.received_at for o in captured}
        assert clocks == {"pinnacle+30":start,"bet365":later}
        boundary = start + timedelta(seconds=903)
        assert not is_fresh(clocks["pinnacle+30"],boundary,15)
        assert is_fresh(clocks["bet365"],boundary,15)


def test_duplicate_receipt_never_extends_earlier_clock():
    base = _board_payload()
    start = datetime(2026,12,4,6,tzinfo=UTC)
    rows = [dict(base, bookmakerOdds={"bet365":base["bookmakerOdds"]["bet365"]},
                 _brazzy365_request_receipts={"bet365":at.isoformat()})
            for at in (start,start+timedelta(seconds=9))]
    for ordered in (rows,rows[::-1]):
        merged, = merge_oddspapi_odds_books([],ordered,trusted_fixture_ids=(FIXTURE_ID,))
        assert merged["_brazzy365_book_receipts"]["bet365"] == start.isoformat()


def test_unexpected_book_in_tagged_response_is_held():
    row = dict(_board_payload(),_brazzy365_request_receipts={"bet365":"2026-12-04T06:00:00+00:00"})
    merged,=merge_oddspapi_odds_books([], [row],trusted_fixture_ids=(FIXTURE_ID,))
    assert merged["bookmakerOdds"]["pinnacle+30"]["_brazzy365_market_hold"]=="REQUEST_RECEIPT_UNPROVEN"
    assert "pinnacle+30" not in merged["_brazzy365_book_receipts"]
