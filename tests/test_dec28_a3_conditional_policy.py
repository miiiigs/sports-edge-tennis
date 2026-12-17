"""Synthetic tests for conditional A3 contribution and count reconciliation."""
from __future__ import annotations

from sports_edge_tennis.validation.agent3_conditional_policy import (
    A3ConditionalPolicy,
    PREDECLARED_POLICIES,
    conditional_a3_contribution,
    conditional_a3_weight,
    reconcile_a3_reason_counts,
)


def test_predeclared_policies_are_fixed_and_small():
    assert len(PREDECLARED_POLICIES) == 3
    assert all(policy.require_a1_agreement for policy in PREDECLARED_POLICIES)
    assert all(policy.max_weight == 0.5 for policy in PREDECLARED_POLICIES)


def test_disagreement_and_abstention_abstain():
    policy = PREDECLARED_POLICIES[0]
    result = conditional_a3_contribution(
        a1_p1=0.70, a3_calibrated_p1=0.40, a3_side=2, a3_confidence=0.60,
        kish_ess=2.0, policy=policy)
    assert result["used"] is False
    assert result["reason"] == "DISAGREES_WITH_A1"
    assert result["blended_p1"] == 0.70
    absent = conditional_a3_contribution(
        a1_p1=0.70, a3_calibrated_p1=None, a3_side=None, a3_confidence=None,
        kish_ess=2.0, policy=policy)
    assert absent["reason"] == "A3_ABSTAINED"


def test_ess_shrinkage_weight_and_blend():
    policy = A3ConditionalPolicy(name="test", prior_weight=8.0)
    assert conditional_a3_weight(kish_ess=8.0, policy=policy) == 0.5
    assert conditional_a3_weight(kish_ess=2.0, policy=policy) == 0.2
    result = conditional_a3_contribution(
        a1_p1=0.60, a3_calibrated_p1=0.70, a3_side=1, a3_confidence=0.70,
        kish_ess=2.0, policy=policy)
    assert result["used"] is True
    assert result["weight"] == 0.2
    assert abs(result["blended_p1"] - 0.62) < 1e-7


def test_invalid_probability_or_a1_tie_fails_closed():
    policy = PREDECLARED_POLICIES[0]
    assert conditional_a3_contribution(
        a1_p1=0.5, a3_calibrated_p1=0.6, a3_side=1, a3_confidence=0.6,
        kish_ess=2.0, policy=policy)["reason"] == "A1_TIE_UNRESOLVED"
    assert conditional_a3_contribution(
        a1_p1=0.7, a3_calibrated_p1=0.0, a3_side=1, a3_confidence=0.6,
        kish_ess=2.0, policy=policy)["reason"] == "INVALID_PROBABILITY"
    assert conditional_a3_contribution(
        a1_p1=0.7, a3_calibrated_p1=0.6, a3_side=1, a3_confidence=0.55,
        kish_ess=2.0,
        policy=A3ConditionalPolicy(name="conf", min_calibrated_confidence=0.6)
    )["reason"] == "BELOW_CONFIDENCE_GATE"


def test_reason_count_reconciliation_explains_607_vs_613():
    excluded = [{"reason": "INSUFFICIENT_MATCHUP_SUPPORT"} for _ in range(6)]
    result = reconcile_a3_reason_counts(
        full_roster_counts={"INSUFFICIENT_MATCHUP_SUPPORT": 613,
                            "UNKNOWN_SURFACE": 65, "WEAK_SIGNAL": 3},
        eligible_counts={"INSUFFICIENT_MATCHUP_SUPPORT": 607,
                         "UNKNOWN_SURFACE": 65, "WEAK_SIGNAL": 3},
        excluded_rows=excluded)
    assert result["difference_explained_by_eligible_denominator"] is True
    assert result["excluded_reason_counts"] == {"INSUFFICIENT_MATCHUP_SUPPORT": 6}
    assert result["checks"] == []
    bad = reconcile_a3_reason_counts(
        full_roster_counts={"INSUFFICIENT_MATCHUP_SUPPORT": 614},
        eligible_counts={"INSUFFICIENT_MATCHUP_SUPPORT": 607},
        excluded_rows=excluded)
    assert bad["checks"]
