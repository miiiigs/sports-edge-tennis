from datetime import UTC,datetime,timedelta

import pytest

from sports_edge_tennis.validation.independent_market_sampling_plan import plan_cycle

NOW=datetime(2026,12,3,9,tzinfo=UTC)
END=NOW+timedelta(days=2)


def row(mid, tid, tour="CHALLENGER", verified=True, **extra):
    return dict(match_id=mid, provider_tournament_id=tid, tour=tour,
        scheduled_start_at=NOW+timedelta(hours=1),
        tournament_crosswalk_verified=verified, **extra)


def plan(rows, index=0, allowance=100):
    return plan_cycle(rows,cutoff=NOW,window_end=END,cycle_index=index,
        bookmaker_codes=["B","C","A","D"],remaining_attempts=allowance,
        population_reference="synthetic-frozen-census")


def test_manager_and_confidence_do_not_change_plan():
    a=plan([row(1,21,manager_status="NO_BET",confidence=.51),
            row(2,22,manager_status="CONSENSUS",confidence=.99)])
    b=plan([row(2,22,manager_status="NO_BET",confidence=.51),
            row(1,21,manager_status="CONSENSUS",confidence=.99)])
    assert a==b
    assert a["selected_match_ids"]==[1,2]
    assert a["planned_attempt_count"]==4
    assert not a["execution_authorized"] and a["provider_calls"]==0


def test_group_and_book_rotation_and_cap():
    rows=[row(i,i) for i in range(1,8)]+[row(20,20,"ATP_MAIN")]
    plans=[plan(rows,i) for i in range(3)]
    assert [p["selected_tour"] for p in plans]==["ATP_MAIN","CHALLENGER","CHALLENGER"]
    assert sorted(mid for p in plans for mid in p["selected_match_ids"])==[1,2,3,4,5,6,7,20]
    assert all(len(p["planned_attempts"][0]["provider_tournament_ids"])<=5 for p in plans)
    assert plan(rows,3)["planned_attempts"][1]["bookmaker"]=="B"
    assert plan(rows,allowance=2)["planned_attempt_count"]==2


def test_unknown_budget_and_unverified_crosswalk_fail_closed():
    rows=[row(1,21,verified=False),row(2,22)]
    p=plan(rows,allowance=None)
    assert p["planned_attempt_count"]==0
    assert p["excluded"]==[{"match_id":1,"reason":"TOURNAMENT_CROSSWALK_UNVERIFIED"}]
    assert p["deferred_match_ids"]==[2]
    assert plan(rows,allowance=1)["planned_attempt_count"]==0


def test_duplicate_and_conflicting_tour_rejected():
    with pytest.raises(ValueError):
        plan([row(1,21),row(1,22)])
    with pytest.raises(ValueError):
        plan([row(1,21),row(2,21,"ATP_MAIN")])
