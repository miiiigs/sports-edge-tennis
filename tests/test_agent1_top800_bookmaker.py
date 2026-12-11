"""Pure tests for the Agent 1 top-800 commercial evidence adapter."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sports_edge_tennis.validation.agent1_top800_bookmaker import (
    _preissue_pair,
    _quote_state,
    _retrospective_pair,
    coverage,
    summarize,
)

LOCK = datetime(2026, 11, 20, 12, 0, tzinfo=UTC)


def _quote(*, side="PLAYER_1", price=2.0, observed=None, ingested=None,
           status="OPEN", source="SHARP", bookmaker="PINNACLE", receipt=1, group="snapshot") -> dict:
    observed = observed or LOCK - timedelta(hours=1)
    return {
        "source": source, "bookmaker": bookmaker, "side": side,
        "price": price, "status": status, "observed": observed,
        "as_of": observed, "ingested": ingested or observed,
        "locked_at": LOCK,
        "created": ingested or observed, "received": ingested or observed,
        "raw_created": ingested or observed, "receipt_id": receipt, "snapshot_group": group,
    }


def _row(match_id: int, side: int, confidence: float, winner: int) -> dict:
    p1 = confidence if side == 1 else 1 - confidence
    return {
        "match_id": match_id, "selected_side": side, "confidence": confidence,
        "p1": p1, "winner": winner, "settled": True, "tour": "CHALLENGER",
        "start_at": LOCK + timedelta(hours=1), "tournament_id": 1,
    }


def test_quote_state_separates_preissue_late_backfilled_and_stale():
    assert _quote_state(_quote()) == "PREISSUE"
    assert _quote_state(_quote(observed=LOCK + timedelta(minutes=1))) == "LATE"
    assert _quote_state(_quote(
        observed=LOCK - timedelta(hours=10),
        ingested=LOCK + timedelta(hours=1))) == "BACKFILLED"
    assert _quote_state(_quote(observed=LOCK - timedelta(hours=10))) == "STALE"


def test_preissue_pair_requires_both_sides_open_and_synchronised():
    pair = _preissue_pair([
        _quote(side="PLAYER_1", price=1.8),
        _quote(side="PLAYER_2", price=2.0),
    ])
    assert pair is not None
    assert pair["p1"] == (1 / 1.8) / (1 / 1.8 + 1 / 2.0)
    assert _preissue_pair([_quote(side="PLAYER_1")]) is None
    assert _preissue_pair([
        _quote(side="PLAYER_1", price=1.8),
        _quote(side="PLAYER_2", price=2.0, observed=LOCK - timedelta(minutes=10)),
    ]) is None


def test_coverage_marks_unmatched_and_late_only():
    assert coverage(_row(1, 1, .7, 1), [])["unmatched"] is True
    late = coverage(_row(1, 1, .7, 1),
                    [_quote(observed=LOCK + timedelta(hours=1))])
    assert late["late_only"] is True
    assert late["preissue_two_sided"] is False


def test_retrospective_pair_is_classified_and_never_marked_preissue():
    pair = _retrospective_pair(_row(1, 1, .7, 1), [
        _quote(side="PLAYER_1", price=1.8, observed=LOCK + timedelta(minutes=5)),
        _quote(side="PLAYER_2", price=2.0, observed=LOCK + timedelta(minutes=5)),
    ])
    assert pair is not None
    assert pair["classification"] == ["LATE"]
    assert _retrospective_pair(_row(1, 1, .7, 1), [
        _quote(side="PLAYER_1", price=1.8),
        _quote(side="PLAYER_2", price=2.0),
    ]) is None


def test_summarize_reports_retrospective_separately_from_original_time():
    rows = [_row(i, 1, .70, 1 if i % 2 == 0 else 2) for i in range(25)]
    quotes = {
        i: [_quote(side="PLAYER_1", price=1.8, observed=LOCK + timedelta(minutes=5)),
            _quote(side="PLAYER_2", price=2.0, observed=LOCK + timedelta(minutes=5))]
        for i in range(25)
    }
    report = summarize("test", "synthetic", rows, quotes)
    assert report["bookmaker"]["priced"] == 0
    assert report["retrospective_bookmaker"]["priced"] == 25
    assert report["retrospective_bookmaker"]["state_counts"] == {"LATE": 25}
    assert report["market_vs_model"]["n"] == 25


def test_summarize_does_not_extrapolate_the_priced_subset():
    rows = [_row(1, 1, .70, 1), _row(2, 1, .65, 2)]
    quotes = {
        1: [_quote(side="PLAYER_1", price=1.8), _quote(side="PLAYER_2", price=2.0)],
        2: [_quote(side="PLAYER_1", observed=LOCK + timedelta(hours=1))],
    }
    report = summarize("test", "synthetic", rows, quotes)
    assert report["settled"] == 2
    assert report["actual_wins"] == 1
    assert report["model_expected_wins"] == 1.35
    assert report["bookmaker"]["priced"] == 1
    assert report["bookmaker"]["coverage"] == 0.5
    assert report["coverage"]["late_only"] == 1
    assert report["coverage"]["unmatched"] == 0
    assert "not projected" in report["bookmaker"]["no_extrapolation"]


def test_latest_visible_withdrawal_and_incomplete_refresh_cannot_reopen_old_pair():
    older = [_quote(side="PLAYER_1",receipt=1),_quote(side="PLAYER_2",receipt=1)]
    recent = LOCK-timedelta(minutes=5)
    for status in ("SUSPENDED","CLOSED","UNKNOWN","OPEN"):
        newest = _quote(side="PLAYER_1",observed=recent,receipt=2,status=status)
        assert _preissue_pair(older+[newest]) is None
        assert _preissue_pair([newest]+older) is None


def test_cross_receipt_or_unlinked_sides_do_not_create_pair():
    assert _preissue_pair([_quote(side="PLAYER_1",receipt=1),_quote(side="PLAYER_2",receipt=2)]) is None
    assert _preissue_pair([_quote(side="PLAYER_1",receipt=None),_quote(side="PLAYER_2",receipt=None)]) is None


def test_latest_coherent_book_selected_not_oldest_and_order_independent():
    older = [_quote(side="PLAYER_1"),_quote(side="PLAYER_2")]
    recent=LOCK-timedelta(minutes=10)
    newer=[_quote(side=side,observed=recent,receipt=2,bookmaker="OTHER")
           for side in ("PLAYER_1","PLAYER_2")]
    assert _preissue_pair(older+newer)["bookmaker"]=="OTHER"
    assert _preissue_pair(list(reversed(older+newer)))["bookmaker"]=="OTHER"


def test_delayed_older_open_receipt_cannot_override_newer_source_state():
    recent=LOCK-timedelta(minutes=10)
    old=LOCK-timedelta(hours=1)
    latest=[_quote(side=side,observed=recent,receipt=2,status="SUSPENDED")
            for side in ("PLAYER_1","PLAYER_2")]
    delayed=[_quote(side=side,observed=old,ingested=LOCK,receipt=3)
             for side in ("PLAYER_1","PLAYER_2")]
    assert _preissue_pair(latest+delayed) is None


def test_receipt_after_cutoff_is_not_original_time():
    items=[_quote(side=side) for side in ("PLAYER_1","PLAYER_2")]
    items[0]["raw_created"]=LOCK+timedelta(seconds=1)
    assert _preissue_pair(items) is None


def test_brian_dec09_tied_source_time_and_reversed_storage_order_require_review():
    # Independent receipts at 11 and 12, source time 10 for both;
    # as_of advances but cannot disambiguate the supplier's state order.
    base=LOCK-timedelta(minutes=5)
    def at(sec): return base+timedelta(seconds=sec)
    def pair(receipt,source,received,stored,status,as_of):
        rows=[]
        for side in ("PLAYER_1","PLAYER_2"):
            q=_quote(side=side,receipt=receipt,observed=at(source),
                     ingested=at(stored),status=status)
            q.update(received=at(received),raw_created=at(stored),as_of=at(as_of))
            rows.append(q)
        return rows
    for source1,source2,stored1,stored2,expected in [
        (9,10,13,14,True),
        (10,10,13,14,False),
        (9,10,15,14,False),
        (9,10,14,14,False),
    ]:
        rows=pair(1,source1,11,stored1,"SUSPENDED",11)+pair(2,source2,12,stored2,"OPEN",12)
        for order in (rows,list(reversed(rows))):
            result=_preissue_pair(order)
            assert (result is not None) is expected
            if result is not None:
                assert result["receipt_id"]==2 and result["availability_verified"] is False


def test_later_open_cannot_erase_earlier_order_ambiguity():
    base=LOCK-timedelta(minutes=5)
    def at(sec): return base+timedelta(seconds=sec)
    def pair(receipt,observed,received,stored,status):
        rows=[]
        for side in ("PLAYER_1","PLAYER_2"):
            q=_quote(side=side,receipt=receipt,observed=at(observed),
                     ingested=at(stored),status=status)
            q.update(received=at(received),raw_created=at(stored))
            rows.append(q)
        return rows
    final=pair(3,20,21,22,"OPEN")
    ordered=pair(1,9,11,13,"OPEN")+pair(2,10,12,14,"SUSPENDED")
    tied=pair(1,10,11,13,"OPEN")+pair(2,10,12,14,"SUSPENDED")
    reversed_storage=pair(1,9,11,15,"OPEN")+pair(2,10,12,14,"SUSPENDED")
    for history,expected in [(ordered,True),(tied,False),(reversed_storage,False)]:
        rows=history+final
        for order in (rows,list(reversed(rows))):
            actual=_preissue_pair(order)
            assert (actual is not None) is expected
            if actual is not None:
                assert actual["receipt_id"]==3 and not actual["availability_verified"]


def test_exact_cutoff_storage_is_not_verified_visible():
    rows=[_quote(side=side,ingested=LOCK) for side in ("PLAYER_1","PLAYER_2")]
    assert _preissue_pair(rows) is None
