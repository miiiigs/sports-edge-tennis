import pytest
from sports_edge_tennis.validation.acquisition_evidence_waterfall import STAGES,classify

def row(mid,book,stages):
    return {"match_id":mid,"bookmaker":book,"stages":stages}

def status(s):
    return {"status":s,"reference":"synthetic-only"}

def test_separate_books_and_missing_stage_preserve_denominator():
    keys=[(1,"offered"),(1,"reference"),(2,"offered")]
    stages={s:status("PASS") for s in STAGES}
    stages["complete_active_pair"]=status("FAIL")
    result=classify([row(1,"offered",stages),row(1,"reference",{"canonical_inventory":status("PASS")})],expected_keys=keys)
    assert result["expected_fixture_book_keys"]==3 and result["submitted_keys"]==2
    assert result["first_stage_counts"]=={"canonical_inventory:UNKNOWN":1,"complete_active_pair:FAIL":1,"discovery_scope_and_response:UNKNOWN":1}
    assert not result["supplier_absence_verified"]

def test_unreferenced_and_not_applicable_not_treated_as_pass():
    stages={s:status("PASS") for s in STAGES}
    stages["ordered_identity"]={"status":"PASS"}
    result=classify([row(1,"ref",stages)],expected_keys=[(1,"ref")])
    assert result["rows"][0]["first_unresolved_stage"]=="ordered_identity"
    stages["ordered_identity"]=status("NOT_APPLICABLE")
    assert classify([row(1,"ref",stages)],expected_keys=[(1,"ref")])["rows"][0]["first_state"]=="NOT_APPLICABLE"

def test_all_submitted_pass_is_not_independent_certification():
    r=classify([row(1,"ref",{s:status("PASS") for s in STAGES})],expected_keys=[(1,"ref")])
    assert r["first_stage_counts"]=={"ALL_SUBMITTED_PASS:PASS":1}
    assert not r["independent_references_verified"] and not r["execution_authorized"]

def test_duplicate_or_unregistered_key_rejected():
    with pytest.raises(ValueError):
        classify([row(1,"ref",{}),row(1,"ref",{})],expected_keys=[(1,"ref")])
    with pytest.raises(ValueError):
        classify([row(2,"ref",{})],expected_keys=[(1,"ref")])
