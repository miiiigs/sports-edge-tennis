from dataclasses import replace
from datetime import UTC,datetime,timedelta
from decimal import Decimal

import pytest

from sports_edge_tennis.agents.agent2_hierarchical_markov import (
    PlayerServeReturnState,PopulationPriorState,PredictionRequest,ScoringRuleVersion,
)
from sports_edge_tennis.validation.agent2_opponent_context_shadow import OpponentHistory,compare_request

NOW=datetime(2026,11,30,tzinfo=UTC)

def history(player,start_id,opponent_return=.38):
    return [OpponentHistory(start_id+i,player,100+i,"HARD",NOW-timedelta(days=i+2),
        NOW-timedelta(days=i+4),NOW-timedelta(days=i+3),
        NOW-timedelta(days=i+1),65,100,35,100,.62,opponent_return,.62,
        "synthetic-strength","synthetic-stat","synthetic-rights") for i in range(5)]

def request():
    return PredictionRequest(1,2,"HARD","ATP_MAIN","ATP_250",3,
        ScoringRuleVersion.BO3_TB7_ALL_SETS,
        PlayerServeReturnState(1,5,325,500,175,500,325,500,175,500),
        PlayerServeReturnState(2,5,325,500,175,500,325,500,175,500),
        PopulationPriorState(620,1000,620,1000,620,1000),NOW)

def compare(a,b,req=None):
    return compare_request(req or request(),a,b,player_1_expected_ids=range(1,6),
                           player_2_expected_ids=range(11,16))

def test_neutral_opponents_reproduce_frozen_control():
    r=compare(history(1,1),history(2,11))
    assert r["control_p1"]==r["candidate_p1"]==Decimal("0.500000")
    assert not r["production_promotion"]

def test_same_results_against_stronger_returners_improve_neutral_serve():
    r=compare(history(1,1,.45),history(2,11,.38))
    assert r["candidate_p1"]>r["control_p1"]
    assert r["adjusted_surface_serve"][0]>r["adjusted_surface_serve"][1]

def test_swapping_player_strength_context_reverses_candidate():
    a=compare(history(1,1,.45),history(2,11,.38))
    b=compare(history(1,1,.38),history(2,11,.45))
    assert a["candidate_p1"]+b["candidate_p1"]==Decimal("1.000000")

@pytest.mark.parametrize("change",[
    {"strength_available_at":NOW},{"stats_available_at":NOW+timedelta(seconds=1)},
    {"rights_reference":""},{"opponent_return":float("nan")},{"opponent_id":1},
])
def test_reject_unusable_context(change):
    a=history(1,1);a[0]=replace(a[0],**change)
    with pytest.raises(ValueError):
        compare(a,history(2,11))

def test_reject_history_drift():
    a=history(1,1);a[0]=replace(a[0],serve_won=64)
    with pytest.raises(ValueError,match="control history counts"):
        compare(a,history(2,11))

def test_reject_wrong_historical_id():
    a=history(1,1);a[0]=replace(a[0],match_id=999)
    with pytest.raises(ValueError,match="history IDs"):
        compare(a,history(2,11))

def test_abstaining_control_never_widens_coverage():
    req=replace(request(),surface=None)
    r=compare([],[],req)
    assert r["status"]=="CONTROL_ABSTAINED" and r["candidate_p1"] is None


def shared_history_inputs():
    a,b=history(1,1),history(2,11)
    a[0]=replace(a[0],opponent_id=2)
    b[0]=replace(b[0],match_id=a[0].match_id,opponent_id=1)
    return a,b


def compare_shared(a,b):
    return compare_request(request(),a,b,
        player_1_expected_ids=[r.match_id for r in a],
        player_2_expected_ids=[r.match_id for r in b])


def test_consistent_shared_match_preserves_fixed_support():
    a,b=shared_history_inputs()
    r=compare_shared(a,b)
    assert r["status"]=="RESEARCH_PAIR"
    assert r["control_p1"]==r["candidate_p1"]==Decimal("0.500000")


@pytest.mark.parametrize("change,reason",[
    ({"opponent_id":100},"identity mismatch"),
    ({"match_start":NOW-timedelta(days=2,hours=1)},"metadata mismatch"),
])
def test_reject_conflicting_shared_history_even_when_marginal_counts_match(change,reason):
    a,b=shared_history_inputs()
    b[0]=replace(b[0],**change)
    with pytest.raises(ValueError,match=reason):
        compare_shared(a,b)


def test_reject_reciprocal_point_conflict_hidden_by_matching_marginal_totals():
    a,b=shared_history_inputs()
    # Preserve all original overall and surface point counts. Only the
    # match-specific allocation is inconsistent with the opponent's record.
    b[0]=replace(b[0],return_won=36)
    b[1]=replace(b[1],return_won=34)
    with pytest.raises(ValueError,match="reciprocal point totals"):
        compare_shared(a,b)
