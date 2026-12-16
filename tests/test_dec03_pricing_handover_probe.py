"""Exact PR417 component challenge; synthetic adaptation of Dec3 reviewer tape.

Regression assertions for the isolated correction candidate. This test reaches
the real merge, adapter and acquisition writer boundary; the DB reconciliation
and persistence sink are mocked in the last test. Existing PR415 PostgreSQL
reader test separately seeds raw rows directly. No claim of end-to-end safety.
"""
from copy import deepcopy
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from sports_edge_tennis.live.oddspapi import merge_oddspapi_odds_books
from sports_edge_tennis.live.oddspapi_odds import ingest_oddspapi_tennis_odds
from sports_edge_tennis.live.oddspapi_reconciliation import OddspapiEventResolution
from sports_edge_tennis.odds.providers.oddspapi_tennis import build_oddspapi_tennis_observation
from test_oddspapi_warm_cache import _board_payload, _install_fakes, _TxConn

AT = datetime(2026, 9, 24, 9, 6, 56, tzinfo=UTC)
BOOKS = ("bet365", "pinnacle+30")


def fixture_and_board(book):
    fixture = _board_payload()
    fixture.pop("bookmakerOdds")
    fixture["statusId"] = 0
    board = deepcopy(fixture)
    board["bookmakerOdds"] = {book: {
        "bookmakerIsActive": True, "suspended": False,
        "markets": {"121": {"marketActive": True, "outcomes": {
            "121": {"players": {"0": {"price": 1.69, "active": True}}},
            "122": {"players": {"0": {"price": 2.02, "active": True}}},
        }}},
    }}
    return fixture, board


def open_pairs(fixture, boards, book):
    rows = merge_oddspapi_odds_books([fixture], boards)
    obs = [build_oddspapi_tennis_observation(
        event_payload=r, received_at=AT, response_id="synthetic",
        allowed_bookmakers=(book,)) for r in rows]
    return [(s.provider_player_id, s.decimal_price)
            for o in obs for m in o.markets if m.market_status=="OPEN"
            for s in m.selections]


@pytest.mark.parametrize("book", BOOKS)
def test_positive_and_key_reordering_keep_owner(book):
    fixture, board = fixture_and_board(book)
    expected = [(str(fixture["participant1Id"]), Decimal("1.69")),
                (str(fixture["participant2Id"]), Decimal("2.02"))]
    assert open_pairs(fixture, [board], book) == expected
    outcomes = board["bookmakerOdds"][book]["markets"]["121"]["outcomes"]
    board["bookmakerOdds"][book]["markets"]["121"]["outcomes"] = dict(
        reversed(list(outcomes.items())))
    assert open_pairs(fixture, [board], book) == expected


@pytest.mark.parametrize("book", BOOKS)
@pytest.mark.parametrize("case", ["reversed_roster", "replacement", "duplicate_open_last"])
def test_conflicting_board_must_not_emit_open_pair(book, case):
    fixture, board = fixture_and_board(book)
    boards = [board]
    if case=="reversed_roster":
        for k in ("Id","Name"):
            a,b="participant1"+k,"participant2"+k
            board[a],board[b]=board[b],board[a]
        outcomes=board["bookmakerOdds"][book]["markets"]["121"]["outcomes"]
        outcomes["121"],outcomes["122"]=outcomes["122"],outcomes["121"]
    elif case=="replacement":
        board["participant2Id"]=999999
    else:
        suspended=deepcopy(board)
        suspended["bookmakerOdds"][book]["suspended"]=True
        boards=[suspended,board]
    assert open_pairs(fixture,boards,book)==[]


@pytest.mark.parametrize("book", BOOKS)
def test_missing_leg_suspension_must_reach_raw_storage_boundary(monkeypatch,book):
    fixture, board=fixture_and_board(book)
    captured,_=_install_fakes(monkeypatch,
        resolutions=OddspapiEventResolution("EXISTING",130870,None,1))
    from sports_edge_tennis.live import oddspapi_odds
    from sports_edge_tennis.odds.contracts import LiveOddsReconciliation
    def sink(conn, observation):
        captured.append(observation)
        return LiveOddsReconciliation(normalized_inserted=2 if observation.markets else 0)
    monkeypatch.setattr(oddspapi_odds,"ingest_provider_observation",sink)
    def ingest(b, suffix):
        return ingest_oddspapi_tennis_odds(_TxConn(),
            payload_rows=merge_oddspapi_odds_books([fixture],[b]),
            received_at=AT,candidate_match_ids=(130870,),response_id=suffix)
    ingest(board,"valid")
    # A writer that never emits any observation cannot pass this test.
    assert len(captured)==1 and len(captured[0].markets)==1
    captured.clear()
    board["bookmakerOdds"][book]["suspended"]=True
    board["bookmakerOdds"][book]["markets"]["121"]["outcomes"].pop("122")
    result=ingest(board,"negative")
    assert result.normalized_quotes==0
    assert len(captured)==1 and not captured[0].markets
    assert captured[0].payload["bookmakerOdds"][book]["_brazzy365_market_hold"]


@pytest.mark.parametrize("book",BOOKS)
def test_duplicate_conflict_is_held_in_both_orders(book):
    fixture,board=fixture_and_board(book)
    suspended=deepcopy(board)
    suspended["bookmakerOdds"][book]["suspended"]=True
    for boards in ([board,suspended],[suspended,board]):
        rows=merge_oddspapi_odds_books([fixture],boards)
        assert rows[0]["bookmakerOdds"][book]["_brazzy365_market_hold"]=="UNORDERED_BOOK_CONFLICT"
        assert not open_pairs(fixture,boards,book)


def test_equivalent_utc_offset_does_not_change_binding():
    fixture,board=fixture_and_board("bet365")
    board["startTime"]="2026-09-24T10:40:00+01:00"
    assert len(open_pairs(fixture,[board],"bet365"))==2


def test_local_hold_is_recognized_as_negative_state():
    from sports_edge_tennis.market.inactive_book_guard import _unavailable_book
    assert _unavailable_book({"_brazzy365_market_hold":"IDENTITY_CONFLICT"})
