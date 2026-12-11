from datetime import UTC, datetime
from itertools import product

import pytest

from sports_edge_tennis.validation.acquisition_cutoff_coverage import summarize, STATES
from sports_edge_tennis.validation.licensed_fixture_census import Reference

BOOKS = ("bet365", "1xbet")

def fixture(fid, tour="CHALLENGER", stage="MAIN"):
    return Reference(fid, tour, stage, "SINGLES", datetime(2026, 12, 9, 20, tzinfo=UTC), None)

def review(state, manager=False):
    cutoff = "2026-12-09T14:00:00Z" if manager else "2026-12-09T13:00:00Z"
    return dict(state=state, cutoff=cutoff, cutoff_reference="original-lock",
                actual_start="2026-12-09T20:00:00Z", start_reference="actual-start",
                reviewed=True, review_reference="synthetic-review", fixture_revision="r1",
                pair=dict(bookmaker="bet365", fixture_revision="r1", receipt_reference="receipt",
                          freshness_rule_reference="rule", both_sides_same_snapshot=True,
                          ordered_identity_verified=True, active=True, fresh=True,
                          commit_visibility_reviewed=True, authorised_market_reviewed=True,
                          observed_at="2026-12-09T12:55:00Z", visible_at="2026-12-09T12:56:00Z"),
                checked_books=list(BOOKS), exhaustive_absence_reviewed=True,
                absence_reference="all-books-reviewed", freshness_rule_reference="rule")

def run(refs, rows, complete=True):
    return summarize(refs, rows, approved_books=BOOKS, source_declares_complete_window=complete)

def test_all_nine_cells_and_per_tour_denominators():
    refs, rows = [], []
    for tour in ("ATP_MAIN", "CHALLENGER"):
        for a, b in product(STATES, repeat=2):
            fid = f"{tour}-{a}-{b}"
            refs.append(fixture(fid, tour))
            rows.append(dict(source_fixture_id=fid, first_forecast=review(a), manager_decision=review(b, True)))
    r = run(refs+[fixture("qual", stage="QUALIFYING")], rows)
    assert r["eligible_in_export"] == 18 and r["qualifying_excluded"] == 1
    for tour in r["tours"].values():
        assert tour["eligible_in_export"] == 9
        assert all(v == 1 for row in tour["matrix"].values() for v in row.values())
        assert tour["both"] == tour["first_only_confirmed"] == tour["manager_only_confirmed"] == tour["neither_confirmed"] == 1
        assert tour["first_bounds_conditional_on_export"] == [1/3, 2/3]
    assert not r["official_coverage_verified"]

def test_missing_clocks_and_unmapped_fixtures_remain_in_denominator():
    r = run([fixture("1"), fixture("2")], [dict(source_fixture_id="1", first_forecast=review("YES"))])
    t = r["tours"]["CHALLENGER"]
    assert t["eligible_in_export"] == 2
    assert t["matrix"]["YES"]["UNKNOWN"] == 1
    assert t["matrix"]["UNKNOWN"]["UNKNOWN"] == 1
    assert t["neither_confirmed"] == 0
    assert r["tours"]["ATP_MAIN"]["first_bounds_conditional_on_export"] is None

def test_later_pair_and_partial_book_absence_are_unknown():
    a, b = review("YES"), review("NO", True)
    a["pair"]["visible_at"] = a["cutoff"]
    b["checked_books"] = ["bet365"]
    r = run([fixture("1")], [dict(source_fixture_id="1", first_forecast=a, manager_decision=b)])
    assert r["tours"]["CHALLENGER"]["matrix"]["UNKNOWN"]["UNKNOWN"] == 1
    assert r["details"][0]["first_reason"] == "PAIR_PROVENANCE_INCOMPLETE"
    assert r["details"][0]["manager_reason"] == "ABSENCE_NOT_EXHAUSTIVELY_REVIEWED"

def test_conflicting_cutoff_order_invalidates_both():
    r = run([fixture("1")], [dict(source_fixture_id="1", first_forecast=review("YES", True), manager_decision=review("YES"))])
    assert r["details"][0]["first_reason"] == "CUTOFF_ORDER_CONFLICT"
    assert r["tours"]["CHALLENGER"]["matrix"]["UNKNOWN"]["UNKNOWN"] == 1

def test_incomplete_source_does_not_publish_coverage_bounds():
    r = run([fixture("1")], [], False)
    assert r["tours"]["CHALLENGER"]["first_bounds_conditional_on_export"] is None
    assert r["tours"]["CHALLENGER"]["eligible_in_export"] == 1

def test_duplicate_and_out_of_scope_review_rejected():
    with pytest.raises(ValueError):
        run([fixture("1"), fixture("1")], [])
    with pytest.raises(ValueError):
        run([fixture("1")], [dict(source_fixture_id="2")])
    with pytest.raises(ValueError):
        run([fixture("1")], [dict(source_fixture_id="1")]*2)
