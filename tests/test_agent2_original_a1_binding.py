from dataclasses import replace
from decimal import Decimal
from datetime import timedelta
import pytest
from sports_edge_tennis.validation.agent2_original_a1_binding import OriginalA1,membership_digest,run_bound
from test_dec03_research_evidence_readiness import inputs

def run(target,evidence,a1,ids=(999,1000)):
    return run_bound([target],{88:evidence},{999:a1} if a1 else {},
        expected_fixture_ids=ids,expected_membership_sha256=membership_digest(ids),
        freeze_reference="synthetic-only")

def test_original_a1_binding_and_missing_target_denominator():
    t,e=inputs()
    a=OriginalA1(999,89,10,1,2,t.cutoff,t.original_created_at,Decimal(".6"),"model","features","synthetic")
    r=run(t,e,a)
    assert r["eligible"]==2 and r["paired_settled"]==1
    assert r["exclusions"]=={"MISSING_FIXTURE_ROW":1}
    assert not r["external_freeze_verified"] and not r["production_promotion"]
    for bad,reason in [(None,"MISSING_ORIGINAL_A1_RECORD"),
        (replace(a,player_1_id=2),"A1_ORIGINAL_RUN_OR_ORIENTATION_MISMATCH"),
        (replace(a,created_at=t.match_start),"A1_ORIGINAL_TIMING_UNVERIFIED"),
        (replace(a,p1=Decimal(".61")),"A1_ORIGINAL_PROBABILITY_MISMATCH")]:
        r=run(t,e,bad)
        assert r["paired_settled"]==0 and r["exclusions"][reason]==1

def test_frozen_membership_digest_cannot_be_substituted():
    t,e=inputs()
    with pytest.raises(ValueError,match="digest mismatch"):
        run_bound([t],{88:e},{},expected_fixture_ids=[999],
                  expected_membership_sha256=membership_digest([999,1000]),freeze_reference="synthetic")
