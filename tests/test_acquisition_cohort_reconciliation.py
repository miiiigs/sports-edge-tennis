import pytest
from sports_edge_tennis.validation.acquisition_cohort_reconciliation import compare_censuses


def report(day, rows):
    return {"cutoff":f"2026-12-{day:02d}T00:00:00+00:00",
        "denominator":"INTERNAL_CANONICAL_SCHEDULED_MAIN_DRAW_AS_OF_CUTOFF",
        "internal_eligible":len(rows),"fixtures":[
            {"match_id":i,"persisted_valid_pair":p,"oddspapi_mapped":p,
             "raw_observation_present":p} for i,p in rows]}


def test_equal_headline_count_can_hide_turnover():
    a=report(1,[(1,True),(2,False),(3,True),(4,False)])
    b=report(2,[(1,False),(2,True),(4,False),(5,True)])
    r=compare_censuses(a,b)
    assert r["retained_ids"] == [1,2,4]
    assert r["exited_ids"] == [3] and r["entered_ids"] == [5]
    assert r["retained_pair_transitions"] == {"GAINED_EVIDENCE":1,
        "NO_LONGER_EVIDENCED":1,"NOT_EVIDENCED_IN_EITHER":1}
    assert r["entered_pair_presence"]["present"] == 1
    assert r["exited_pair_presence"]["present"] == 1
    assert not r["provider_market_availability_verified"]


def test_unknown_evidence_is_not_false():
    r=compare_censuses(report(1,[(1,None)]),report(2,[(1,True)]))
    assert r["retained_pair_transitions"] == {"UNKNOWN":1}


def test_population_and_order_reconcile():
    with pytest.raises(ValueError):
        compare_censuses(report(2,[(1,False)]),report(1,[(1,True)]))
    with pytest.raises(ValueError):
        compare_censuses(report(1,[(1,False),(1,True)]),report(2,[(1,True)]))
