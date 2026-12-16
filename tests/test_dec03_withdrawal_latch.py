"""Component containment tests, not verified-generation reopening acceptance."""
from datetime import timedelta
from copy import deepcopy
import pytest

from sports_edge_tennis.live.oddspapi import merge_oddspapi_fixture_odds
from sports_edge_tennis.market.inactive_book_guard import raw_suspension_snapshot_ids
from sports_edge_tennis.odds.providers.oddspapi_tennis import build_oddspapi_tennis_observation
from sports_edge_tennis.odds.normalizer import source_snapshot_id
from test_dec03_pricing_handover_probe import AT, BOOKS, fixture_and_board


def lineage(board, book, stamp, rid, ids):
    obs=build_oddspapi_tennis_observation(
        event_payload=board, received_at=stamp, response_id=f"case-{rid}",
        allowed_bookmakers=(book,))
    market=obs.markets[0]
    snap=source_snapshot_id(observation=obs,market=market)
    return [(snap,obs.payload,obs.provider_event_id,obs.provider_observation_key,
             obs.observation_time,stamp,rid,oid) for oid in ids]


@pytest.mark.parametrize("book",BOOKS)
def test_receipt_only_cannot_reopen_withdrawal(book):
    _, board=fixture_and_board(book)
    first=lineage(board,book,AT,1,[10,11])
    assert raw_suspension_snapshot_ids(first,[]) == set()
    suspended=deepcopy(board)
    suspended["bookmakerOdds"][book]["suspended"]=True
    suspended["bookmakerOdds"][book]["markets"]={}
    neg=(suspended,board["fixtureId"],AT+timedelta(seconds=5),2)
    delayed=lineage(board,book,AT+timedelta(seconds=8),3,[30,31])
    assert raw_suspension_snapshot_ids(first+delayed,[neg])=={10,11,30,31}
    assert raw_suspension_snapshot_ids(first+delayed[:1],[neg])=={10,11,30}


@pytest.mark.parametrize("book",BOOKS)
def test_alternate_merge_cannot_erase_identity_conflict(book):
    fixture,board=fixture_and_board(book)
    board["participant2Id"]=999999
    result=merge_oddspapi_fixture_odds([fixture],[board])
    assert result[0]["bookmakerOdds"][book]["_brazzy365_market_hold"]=="IDENTITY_CONFLICT"


def test_hold_is_scoped_to_exact_book():
    _, a=fixture_and_board(BOOKS[0])
    _, b=fixture_and_board(BOOKS[1])
    rows=lineage(a,BOOKS[0],AT,1,[10,11])+lineage(b,BOOKS[1],AT,2,[20,21])
    bad=deepcopy(a)
    bad["bookmakerOdds"][BOOKS[0]]["suspended"]=True
    assert raw_suspension_snapshot_ids(rows,[(bad,a["fixtureId"],AT,3)])=={10,11}


@pytest.mark.parametrize("book", BOOKS)
@pytest.mark.parametrize("case", ["unknown_book", "unknown_market", "unknown_leg", "missing_leg", "invalid_price"])
def test_represented_unknown_or_incomplete_state_blocks_both_sides(book, case):
    _, board = fixture_and_board(book)
    first = lineage(board, book, AT, 1, [10, 11])
    positive = (board, board["fixtureId"], AT, 1)
    assert raw_suspension_snapshot_ids(first, [positive]) == set()

    bad = deepcopy(board)
    b = bad["bookmakerOdds"][book]
    market = b["markets"]["121"]
    outcomes = market["outcomes"]
    if case == "unknown_book":
        b.pop("bookmakerIsActive")
    elif case == "unknown_market":
        market.pop("marketActive")
    elif case == "unknown_leg":
        outcomes["122"]["players"]["0"].pop("active")
    elif case == "missing_leg":
        outcomes.pop("122")
    else:
        outcomes["122"]["players"]["0"]["price"] = "NaN"
    negative = (bad, board["fixtureId"], AT + timedelta(seconds=5), 2)
    delayed = lineage(board, book, AT + timedelta(seconds=8), 3, [30, 31])
    assert raw_suspension_snapshot_ids(first + delayed, [positive, negative]) == {10, 11, 30, 31}
