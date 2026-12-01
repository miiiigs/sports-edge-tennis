from dataclasses import replace
import pytest
from sports_edge_tennis.validation.agent2_paired_experiment import PairedFixture, evaluate

def row(mid=1, **changes):
    return replace(PairedFixture(mid, "CHALLENGER", "HARD", 1, .6, .55, .7, "PIT_REVIEWED"), **changes)

def test_matched_arms_have_identical_denominator_and_fixed_blend():
    r=evaluate([row(), row(2, winner=2, a1_p1=.4, a2_control_p1=.45,
                           a2_adjusted_p1=.3)], expected_fixture_ids=[1,2])
    assert r["paired_settled"] == 2
    assert {x["n"] for x in r["arms"].values()} == {2}
    assert r["arms"]["A1_PLUS_ADJUSTED"]["brier"] == pytest.approx(.35**2)
    assert r["paired_deltas"]["A2_ADJUSTED_VS_A2_CONTROL"]["brier"] < 0
    assert not r["production_promotion"]

def test_eligible_census_does_not_silently_drop_missing_or_unsettled():
    r=evaluate([row(), row(2,winner=None), row(3,evidence_status="UNVERIFIED",
               exclusion_reason="LATE_CONTEXT"), row(4,a2_adjusted_p1=None)],
               expected_fixture_ids=[1,2,3,4,5])
    assert r["eligible"] == 5 and r["paired_settled"] == 1
    assert r["exclusions"] == {"UNSETTLED_OR_VOID":1,"LATE_CONTEXT":1,
                              "INCOMPLETE_COMMON_SUPPORT":1,"MISSING_FIXTURE_ROW":1}

def test_control_abstention_cannot_be_overridden():
    with pytest.raises(ValueError,match="expand control support"):
        evaluate([row(a2_control_p1=None)],expected_fixture_ids=[1])

@pytest.mark.parametrize("ids,rows", [([1,1],[row()]),([1],[row(),row()]),([2],[row()])])
def test_duplicate_and_unregistered_targets_rejected(ids, rows):
    with pytest.raises(ValueError):
        evaluate(rows,expected_fixture_ids=ids)

def test_ties_not_counted_as_correct_and_nan_excluded():
    r=evaluate([row(a1_p1=.5),row(2,a2_adjusted_p1=float("nan"))],
               expected_fixture_ids=[1,2])
    assert r["arms"]["A1"]["accuracy"] == 0
    assert r["arms"]["A1"]["ties"] == 1
    assert r["exclusions"]["INCOMPLETE_COMMON_SUPPORT"] == 1

def test_empty_common_support_is_unknown_not_zero_accuracy():
    r=evaluate([],expected_fixture_ids=[1])
    assert r["arms"]["A1"]["accuracy"] is None
    assert r["paired_deltas"]["A2_ADJUSTED_VS_A2_CONTROL"]["brier"] is None
