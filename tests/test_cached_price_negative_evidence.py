"""Brian's four negative-evidence mechanisms, individually and with exact clocks."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from copy import deepcopy

from sports_edge_tennis.live import oddspapi, oddspapi_odds
from sports_edge_tennis.live.oddspapi_reconciliation import OddspapiEventResolution
from sports_edge_tennis.market.inactive_book_guard import raw_suspension_snapshot_ids
from sports_edge_tennis.odds.contracts import LiveOddsReconciliation
from sports_edge_tennis.odds.normalizer import source_snapshot_id
from sports_edge_tennis.odds.providers.oddspapi_tennis import (
    build_oddspapi_tennis_observation,
)

FIXTURE_ID = "id1204321177832914"
TOURNAMENT_ID = 43211
NOW = datetime(2026, 12, 14, 17, 0, tzinfo=UTC)


class _TxConn:
    def transaction(self):
        return nullcontext()


class _Response:
    def __init__(self, payload):
        self.status_code = 200
        self._payload = payload
        self.headers = {}
        self.text = ""

    def json(self):
        return self._payload


def _book(p1=2.10, p2=1.80):
    return {
        "bookmakerIsActive": True,
        "suspended": False,
        "markets": {"121": {"marketActive": True, "outcomes": {
            "121": {"players": {"0": {"active": True, "price": p1}}},
            "122": {"players": {"0": {"active": True, "price": p2}}},
        }}},
    }


def _identity():
    return {
        "fixtureId": FIXTURE_ID,
        "sportId": 12,
        "tournamentId": TOURNAMENT_ID,
        "participant1Id": "101",
        "participant1Name": "Player One",
        "participant2Id": "202",
        "participant2Name": "Player Two",
        "startTime": "2026-12-15T03:00:00Z",
    }


def _fetch_rows(monkeypatch, book_rows):
    def fake_get(url, params, timeout):
        return _Response(book_rows.get(params["bookmaker"], []))

    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda *_: None)


def _install_ingest_fakes(monkeypatch, resolution=None):
    captured = []
    resolution = resolution or OddspapiEventResolution("EXISTING", 130870, None, 1)

    def fake_reconcile(conn, *, envelope, candidate_match_ids, as_of, persist=True, **window):
        return resolution

    def fake_ingest(conn, observation):
        captured.append(observation)
        return LiveOddsReconciliation(
            normalized_inserted=2 if observation.markets else 0,
            raw_inserted=1,
        )

    monkeypatch.setattr(oddspapi_odds, "reconcile_oddspapi_event", fake_reconcile)
    monkeypatch.setattr(oddspapi_odds, "ingest_provider_observation", fake_ingest)
    return captured


def _usable_two_sided_observation(monkeypatch, *, payload, received, book, response):
    captured = _install_ingest_fakes(monkeypatch)
    oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(), payload_rows=[payload], received_at=received,
        candidate_match_ids=(130870,), response_id=response,
    )
    return captured


def _assert_negative_blocks_cached_quote(observation, fixture, book):
    cached = build_oddspapi_tennis_observation(
        event_payload={**fixture, "bookmakerOdds": {book: _book()}},
        received_at=NOW - timedelta(minutes=5), response_id="cached",
        allowed_bookmakers=(book,),
    )
    market = cached.markets[0]
    snapshot = source_snapshot_id(observation=cached, market=market)
    lineage = [(
        snapshot, cached.payload, cached.provider_event_id,
        cached.provider_observation_key, cached.observation_time,
        cached.received_at, 1, 10,
    )]
    negative = (
        observation.payload, observation.provider_event_id,
        observation.received_at, 2,
    )
    assert raw_suspension_snapshot_ids(lineage, [negative]) == {10}


def test_requested_book_absence_from_returned_fixture_uses_exact_scope_and_clock(monkeypatch):
    fixture = _identity()
    other_fixture = {**fixture, "fixtureId": "id-other-fixture"}
    bet365_row = {**fixture, "bookmakerOdds": {"bet365": _book()}}
    receipts = {
        "pinnacle+30": NOW - timedelta(seconds=7),
        "bet365": NOW,
    }

    def fake_fetch(api_key, **kwargs):
        book = kwargs["bookmaker"]
        rows = ([other_fixture] if book == "pinnacle+30"
                else [bet365_row] if book == "bet365" else [])
        receipt = receipts.get(book, NOW)
        return receipt, rows

    monkeypatch.setattr(oddspapi, "fetch_oddspapi_tennis_odds_by_tournaments", fake_fetch)
    meta = {}
    received, rows, used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "synthetic", tournament_ids=(TOURNAMENT_ID,),
        bookmakers=("pinnacle+30", "bet365"), clock=lambda: NOW,
        metadata_out=meta,
    )
    assert used == 2 and received == NOW
    merged = oddspapi.merge_oddspapi_odds_books(
        [fixture], rows,
        requested_bookmakers=meta["requested_bookmakers"],
        successful_requests=meta["successful_requests"],
    )
    assert len(merged) == 1
    captured = _install_ingest_fakes(monkeypatch)
    oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(), payload_rows=merged, received_at=received,
        candidate_match_ids=(130870,), response_id="absence",
    )
    by_book = {obs.markets[0].provider_bookmaker_key if obs.markets else "pinnacle+30": obs
               for obs in captured}
    assert set(by_book) == {"pinnacle+30", "bet365"}
    absent = by_book["pinnacle+30"]
    assert absent.received_at == receipts["pinnacle+30"]
    assert not absent.markets
    assert absent.payload["bookmakerOdds"]["pinnacle+30"]["_brazzy365_market_hold"] == (
        "REQUESTED_BOOK_ABSENT"
    )
    assert set(absent.payload["bookmakerOdds"]) == {"pinnacle+30"}
    assert by_book["bet365"].received_at == receipts["bet365"]
    assert by_book["bet365"].markets[0].market_status == "OPEN"
    _assert_negative_blocks_cached_quote(absent, fixture, "pinnacle+30")


def test_empty_successful_response_is_unknown_not_invented(monkeypatch):
    fixture = _identity()
    _fetch_rows(monkeypatch, {"pinnacle+30": [], "bet365": []})
    meta = {}
    received, rows, used = oddspapi.fetch_oddspapi_tennis_odds_for_books(
        "synthetic", tournament_ids=(TOURNAMENT_ID,),
        bookmakers=("pinnacle+30", "bet365"), clock=lambda: NOW, metadata_out=meta,
    )
    assert rows == [] and used == 2
    merged = oddspapi.merge_oddspapi_odds_books(
        [fixture], rows,
        requested_bookmakers=meta["requested_bookmakers"],
        successful_requests=meta["successful_requests"],
    )
    assert merged == []
    captured = _install_ingest_fakes(monkeypatch)
    oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(), payload_rows=merged, received_at=received,
        candidate_match_ids=(130870,), response_id="empty",
    )
    assert captured == []


def test_malformed_represented_bookmaker_payload_persists_hold(monkeypatch):
    fixture = _identity()
    row = {
        **fixture,
        "_brazzy365_book_receipts": {"bet365": NOW.isoformat()},
        "bookmakerOdds": {"bet365": "not-a-mapping"},
    }
    captured = _install_ingest_fakes(monkeypatch)
    outcome = oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(), payload_rows=[row], received_at=NOW,
        candidate_match_ids=(130870,), response_id="malformed",
    )
    assert outcome.normalized_quotes == 0
    assert len(captured) == 1
    obs = captured[0]
    assert obs.received_at == NOW
    assert not obs.markets
    assert obs.payload["bookmakerOdds"]["bet365"]["_brazzy365_market_hold"] == (
        "MALFORMED_BOOKMAKER_PAYLOAD"
    )
    _assert_negative_blocks_cached_quote(obs, fixture, "bet365")


def test_third_book_event_identity_conflict_holds_all_three_with_exact_clocks(monkeypatch):
    fixture = _identity()
    clocks = {
        "pinnacle+30": NOW - timedelta(seconds=20),
        "1xbet": NOW - timedelta(seconds=10),
        "bet365": NOW,
    }
    rows = []
    for book in ("pinnacle+30", "1xbet", "bet365"):
        row = deepcopy(fixture)
        row["participant2Id"] = "999999" if book == "bet365" else "202"
        row["bookmakerOdds"] = {book: _book()}
        row["_brazzy365_request_receipts"] = {book: clocks[book].isoformat()}
        rows.append(row)
    merged = oddspapi.merge_oddspapi_odds_books([fixture], rows)
    assert len(merged) == 1
    assert all(
        merged[0]["bookmakerOdds"][book]["_brazzy365_market_hold"] == "IDENTITY_CONFLICT"
        for book in clocks
    )
    captured = _install_ingest_fakes(monkeypatch)
    oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(), payload_rows=merged, received_at=NOW,
        candidate_match_ids=(130870,), response_id="third-book",
    )
    assert len(captured) == 3
    for obs in captured:
        book = next(iter(obs.payload["bookmakerOdds"]))
        assert not obs.markets
        assert obs.received_at == clocks[book]
        assert obs.payload["bookmakerOdds"][book]["_brazzy365_market_hold"] == "IDENTITY_CONFLICT"
    # Exact event/book scope: another fixture's cached quote is not blocked.
    cached = build_oddspapi_tennis_observation(
        event_payload={**fixture, "fixtureId": "other",
                       "bookmakerOdds": {"bet365": _book()}},
        received_at=NOW - timedelta(minutes=5), response_id="other",
        allowed_bookmakers=("bet365",),
    )
    market = cached.markets[0]
    snap = source_snapshot_id(observation=cached, market=market)
    lineage = [(
        snap, cached.payload, cached.provider_event_id,
        cached.provider_observation_key, cached.observation_time,
        cached.received_at, 1, 10,
    )]
    assert raw_suspension_snapshot_ids(lineage, []) == set()
    # A new negative receipt on the exact event/book blocks its cached quote.
    cached_target = build_oddspapi_tennis_observation(
        event_payload={**fixture, "bookmakerOdds": {"bet365": _book()}},
        received_at=NOW - timedelta(minutes=5), response_id="cached",
        allowed_bookmakers=("bet365",),
    )
    target_market = cached_target.markets[0]
    target_snap = source_snapshot_id(observation=cached_target, market=target_market)
    lineage = [(
        target_snap, cached_target.payload, cached_target.provider_event_id,
        cached_target.provider_observation_key, cached_target.observation_time,
        cached_target.received_at, 1, 10,
    )]
    hold = next(obs for obs in captured if "bet365" in obs.payload["bookmakerOdds"])
    negative = (hold.payload, hold.provider_event_id, hold.received_at, 2)
    assert raw_suspension_snapshot_ids(lineage, [negative]) == {10}


def test_merge_preserves_malformed_container_and_represented_bookmaker(monkeypatch):
    fixture = _identity()
    clocks = {
        "pinnacle+30": NOW - timedelta(seconds=12),
        "1xbet": NOW - timedelta(seconds=20),
        "bet365": NOW - timedelta(seconds=4),
    }
    rows = [
        {
            **fixture,
            "bookmakerOdds": "broken-container",
            "_brazzy365_request_receipts": {
                "pinnacle+30": clocks["pinnacle+30"].isoformat()},
        },
        {
            **fixture,
            "bookmakerOdds": {"bet365": "broken-book"},
            "_brazzy365_request_receipts": {
                "bet365": clocks["bet365"].isoformat()},
        },
    ]
    scopes = [
        {"bookmaker": book, "tournament_ids": [TOURNAMENT_ID],
         "received_at": clocks[book].isoformat(), "row_count": 2}
        for book in clocks
    ]
    merged = oddspapi.merge_oddspapi_odds_books(
        [fixture], rows, requested_bookmakers=("pinnacle+30", "bet365", "1xbet"),
        successful_requests=scopes,
    )
    assert len(merged) == 1
    books = merged[0]["bookmakerOdds"]
    assert books["pinnacle+30"]["_brazzy365_market_hold"] == "MALFORMED_BOOKMAKER_PAYLOAD"
    assert books["bet365"]["_brazzy365_market_hold"] == "MALFORMED_BOOKMAKER_PAYLOAD"
    captured = _install_ingest_fakes(monkeypatch)
    oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(), payload_rows=merged, received_at=NOW,
        candidate_match_ids=(130870,), response_id="malformed-merge",
    )
    assert len(captured) == 3
    for obs in captured:
        book = next(iter(obs.payload["bookmakerOdds"]))
        assert not obs.markets
        assert obs.received_at == clocks.get(book, NOW)
        reason = obs.payload["bookmakerOdds"][book]["_brazzy365_market_hold"]
        assert reason in {"MALFORMED_BOOKMAKER_PAYLOAD", "REQUESTED_BOOK_ABSENT"}


def test_rejected_existing_canonical_mapping_persists_negative_hold(monkeypatch):
    fixture = _identity()
    row = {
        **fixture,
        "_brazzy365_book_receipts": {"bet365": NOW.isoformat()},
        "bookmakerOdds": {"bet365": _book()},
    }
    captured = _install_ingest_fakes(
        monkeypatch,
        resolution=OddspapiEventResolution(
            "CONFLICT", None, None, 1, "existing_mapping_evidence_conflict"),
    )
    outcome = oddspapi_odds.ingest_oddspapi_tennis_odds(
        _TxConn(), payload_rows=[row], received_at=NOW,
        candidate_match_ids=(130870,), response_id="rejected-map",
    )
    assert outcome.conflict_events == 1
    assert outcome.normalized_quotes == 0
    assert len(captured) == 1
    obs = captured[0]
    assert obs.received_at == NOW
    assert not obs.markets
    assert obs.payload["bookmakerOdds"]["bet365"]["_brazzy365_market_hold"] == (
        "REJECTED_EXISTING_CANONICAL_MAPPING"
    )
    _assert_negative_blocks_cached_quote(obs, fixture, "bet365")
