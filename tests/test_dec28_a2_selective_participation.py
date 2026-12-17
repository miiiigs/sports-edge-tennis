"""Synthetic tests for research-only selective Agent 2 participation."""
from __future__ import annotations

from decimal import Decimal

from sports_edge_tennis.validation.agent2_selective_participation import (
    A2ParticipationPolicy,
    A2Support,
    extract_support,
    participation_decision,
    policy_grid,
)


def result(p1="0.62", side=1, confidence="0.62", status="PREDICTED"):
    return {"status": status, "player_1_probability": p1,
            "selection_side": side, "win_probability": confidence}


def test_policy_grid_is_limited_and_predeclared():
    grid = policy_grid()
    assert len(grid) == 48
    assert len(set((p.min_matches, p.min_service_points, p.min_confidence,
                    p.max_spread, p.require_a1_agreement) for p in grid)) == 48


def test_support_gates_fail_closed():
    policy = A2ParticipationPolicy(min_matches=2, min_service_points=100,
                                   min_return_points=100)
    support = A2Support(1, 200, 200)
    decision = participation_decision(
        a1_p1=Decimal("0.70"), a2_result=result(), support=support, policy=policy)
    assert decision["participate"] is False
    assert decision["reason"] == "BELOW_MATCH_SUPPORT"
    support = A2Support(2, 99, 200)
    assert participation_decision(
        a1_p1=Decimal("0.70"), a2_result=result(), support=support,
        policy=policy)["reason"] == "BELOW_SERVICE_POINT_SUPPORT"
    support = A2Support(2, 200, 99)
    assert participation_decision(
        a1_p1=Decimal("0.70"), a2_result=result(), support=support,
        policy=policy)["reason"] == "BELOW_RETURN_POINT_SUPPORT"


def test_confidence_spread_and_agreement_gates():
    support = A2Support(5, 500, 500)
    assert participation_decision(
        a1_p1=Decimal("0.70"), a2_result=result(confidence="0.54"),
        support=support,
        policy=A2ParticipationPolicy(min_confidence=0.55))["reason"] == "BELOW_CONFIDENCE_GATE"
    assert participation_decision(
        a1_p1=Decimal("0.70"), a2_result=result(p1="0.55", confidence="0.55"),
        support=support,
        policy=A2ParticipationPolicy(max_spread=0.10))["reason"] == "SPREAD_EXCEEDS_GATE"
    assert participation_decision(
        a1_p1=Decimal("0.70"), a2_result=result(p1="0.40", side=2, confidence="0.60"),
        support=support,
        policy=A2ParticipationPolicy(require_a1_agreement=True))["reason"] == "DISAGREES_WITH_A1"
    passed = participation_decision(
        a1_p1=Decimal("0.70"), a2_result=result(p1="0.62", confidence="0.62"),
        support=support,
        policy=A2ParticipationPolicy(min_confidence=0.55, max_spread=0.10,
                                     require_a1_agreement=True))
    assert passed["participate"] is True
    assert passed["reason"] == "PASSED_RESEARCH_PARTICIPATION_GATES"


def test_abstained_or_incomplete_results_never_participate():
    support = A2Support(5, 500, 500)
    policy = A2ParticipationPolicy()
    assert participation_decision(
        a1_p1=Decimal("0.7"), a2_result={"status": "ABSTAINED"},
        support=support, policy=policy)["reason"] == "A2_NOT_PREDICTED"
    assert participation_decision(
        a1_p1=Decimal("0.7"), a2_result=result(p1=None),
        support=support, policy=policy)["reason"] == "INCOMPLETE_A2_RESULT"
    assert participation_decision(
        a1_p1=Decimal("0.5"), a2_result=result(),
        support=support, policy=policy)["reason"] == "A1_TIE_UNRESOLVED"


def test_extract_support_uses_minimum_across_both_players():
    class Player:
        def __init__(self, m, s, r):
            self.prior_usable_matches = m
            self.overall_serve_points_played = s
            self.overall_return_points_played = r

    class Request:
        player_1_state = Player(8, 500, 300)
        player_2_state = Player(3, 800, 200)

    support = extract_support(Request())
    assert support == A2Support(3, 500, 200)
