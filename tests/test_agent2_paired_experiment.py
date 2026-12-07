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


def test_calibration_uses_fixed_bins_and_same_paired_support():
    result=evaluate([row(a1_p1=.6),row(2,a1_p1=.65,winner=2)],
                    expected_fixture_ids=[1,2,3])
    bins=result["calibration"]["A1"]
    assert len(bins)==10
    assert sum(b["n"] for b in bins)==2
    assert bins[6]["mean_probability"]==pytest.approx(.625)
    assert bins[6]["observed_player1_win_rate"]==.5
    assert bins[0]["mean_probability"] is None

def test_missing_cluster_evidence_fails_closed_without_changing_scores():
    result=evaluate([row(uncertainty_block="ATP-HARD/day1"),row(2)],
                    expected_fixture_ids=[1,2])
    assert result["paired_settled"]==2
    assert result["paired_uncertainty"]["reason"]=="MISSING_BLOCK_LINEAGE"
    assert result["paired_uncertainty"]["intervals"]=={}

def test_single_cluster_no_independent_match_bootstrap():
    result=evaluate([row(uncertainty_block="same"),row(2,uncertainty_block="same")],
                    expected_fixture_ids=[1,2])
    assert result["paired_uncertainty"]["reason"]=="INSUFFICIENT_BLOCKS"

def test_paired_bootstrap_is_deterministic_and_preserves_identical_arms():
    rows=[row(uncertainty_block="first",a2_adjusted_p1=.55),
          row(2,uncertainty_block="second",a2_adjusted_p1=.55,winner=2)]
    result=evaluate(rows,expected_fixture_ids=[1,2])
    again=evaluate(list(reversed(rows)),expected_fixture_ids=[1,2])
    u=result["paired_uncertainty"]
    assert u==again["paired_uncertainty"]
    assert u["status"]=="EXPLORATORY_FEW_BLOCKS"
    assert u["blocks"]==2 and u["covered"]==2
    assert u["replicates"]==2000
    assert all(v=={"lower":0.0,"upper":0.0}
               for v in u["intervals"]["A2_ADJUSTED_VS_A2_CONTROL"].values())

def test_bootstrap_preserves_direction_for_identical_improvement_in_each_block():
    result=evaluate([row(uncertainty_block="one"),row(2,uncertainty_block="two")],
                    expected_fixture_ids=[1,2])
    b=result["paired_uncertainty"]["intervals"]["A2_ADJUSTED_VS_A2_CONTROL"]["brier"]
    assert b["lower"]==pytest.approx(.3**2-.45**2)
    assert b["upper"]==pytest.approx(b["lower"])


def test_forecast_support_distinct_from_settled_and_missing_strata():
    result = evaluate([
        row(), row(2, winner=None),
        row(3, tour="ATP_MAIN", evidence_status="UNVERIFIED", exclusion_reason="MISSING_REVIEWED_INPUT"),
        row(4, tour="ATP_MAIN", a2_adjusted_p1=None),
    ], expected_fixture_ids=[1,2,3,4,5])
    c = result["coverage"]
    assert c["denominator"] == 5
    assert c["known_fixture_rows"] == 4 and c["missing_fixture_rows"] == 1
    assert c["common_forecast_support"] == 2 and c["common_forecast_fraction"] == .4
    assert c["paired_settled"] == 1 and c["paired_settled_fraction"] == .2
    assert c["supported_unsettled_or_void"] == 1
    assert c["unverified_rows"] == c["incomplete_common_support"] == 1
    assert not c["stratum_denominators_complete"]
    strata = result["tour_surface_coverage"]
    assert strata["CHALLENGER/HARD"]["common_forecast_fraction"] == 1
    assert strata["CHALLENGER/HARD"]["paired_settled_fraction"] == .5
    assert strata["ATP_MAIN/HARD"]["common_forecast_fraction"] == 0
    assert strata["ATP_MAIN/HARD"]["denominator_scope"] == "KNOWN_FIXTURE_ROWS"
    assert "ATP_MAIN/HARD" not in result["tour_surface"]
    assert sum(result["exclusions"].values()) + c["paired_settled"] == c["denominator"]


def test_complete_and_empty_coverage_registers():
    complete = evaluate([row(winner=None)], expected_fixture_ids=[1])
    assert complete["coverage"]["stratum_denominators_complete"]
    assert complete["tour_surface_coverage"]["CHALLENGER/HARD"]["denominator_scope"] == "FROZEN_REGISTER_STRATUM"
    assert complete["arms"]["A1"]["accuracy"] is None
    empty = evaluate([], expected_fixture_ids=[])
    assert empty["coverage"]["common_forecast_fraction"] is None
    assert empty["coverage"]["paired_settled_fraction"] is None
    assert empty["tour_surface_coverage"] == {}
