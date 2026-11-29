from copy import deepcopy
import pytest
from ops.validation.oddspapi_history_direct_20261129 import plan,evaluate_response

ROW={"match_id":1,"tour":"ATP_MAIN","issued_at":"2026-11-20T09:00:00Z",
     "scheduled_start":"2026-11-20T10:00:00Z","provider_fixture_id":"id123",
     "provider_p1":"11","provider_p2":"22","orientation":"REVERSED","mapping_verified":True}
def payload():
    entry=lambda p:[{"createdAt":"2026-11-20T08:00:00Z","price":p,"active":True}]
    return {"fixtureId":"id123","bookmakers":{"pinnacle+30":{"markets":{"121":{"outcomes":{
        "121":{"players":{"0":entry(1.5)}},"122":{"players":{"0":entry(2.5)}}}}}}}}

def test_unmapped_retained_and_no_duplicate_provider():
    assert plan([ROW,{**ROW,"match_id":2,"provider_fixture_id":None}])["unmapped"]==1
    with pytest.raises(ValueError):
        plan([ROW,{**ROW,"match_id":2}])

def test_history_uses_verified_orientation_and_never_claims_original():
    result=evaluate_response(ROW,payload(),["pinnacle+30"])
    pair=result["provider_history_at_issue"][0]
    assert pair["prices_canonical_order"]==["2.5","1.5"]
    assert pair["market_status"]=="OPEN"

def test_invalid_active_and_ambiguous_timestamp_rejected():
    for active in ("false",False):
        p=deepcopy(payload())
        entries=p["bookmakers"]["pinnacle+30"]["markets"]["121"]["outcomes"]["121"]["players"]["0"]
        entries.append({**entries[0],"active":active})
        with pytest.raises(ValueError):
            evaluate_response(ROW,p,["pinnacle+30"])

def test_provider_identity_mismatch_rejected():
    with pytest.raises(ValueError):
        evaluate_response(ROW,{**payload(),"participant1Id":999},["pinnacle+30"])
