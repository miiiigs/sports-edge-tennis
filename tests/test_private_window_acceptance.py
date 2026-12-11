from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json

import pytest

from sports_edge_tennis.validation.private_window_acceptance import review_private_window


def example():
    start = datetime(2026,12,10,tzinfo=UTC)
    slots = [(start+timedelta(hours=i)).isoformat() for i in range(24)]
    scope = dict(build="synthetic-build", config="lab", policy="P1", witness="synthetic-only")
    due = [dict(slot=slots[6], fixture=f, version="v1", player1=f+"-L",
                player2=f+"-R", cutoff="2026-12-10T06:05:00Z") for f in "XY"]
    expected = dict(**scope,start=slots[0],slots=slots,due=deepcopy(due))
    observed = dict(**scope,
        hours=[dict(slot=s,state="COMPLETE",source="KNOWN",halt=True,public_sends=0) for s in slots],
        targets=deepcopy(due),
        agents=[dict(r,agent=a,outcome="ABSTAIN" if a=="A3" else "FORECAST",
                     reason="thin history" if a=="A3" else "") for r in due for a in ("A1","A2","A3")],
        manager=[dict(r,outcome="SELECT" if i==0 else "NO_BET",reason="" if i==0 else "spread")
                 for i,r in enumerate(due)])
    return expected,observed


def encode(x):
    return json.dumps(x,sort_keys=True).encode()


def review(e,o):
    raw=encode(e)
    return review_private_window(raw,encode(o),witnessed_expected_sha256=sha256(raw).hexdigest())


def test_exact_identity_pass_does_not_certify_independence_or_publication():
    e,o=example()
    o["hours"].reverse()
    report=review(e,o)
    assert report["status"]=="STRUCTURE_PASS"
    assert report["expected_targets"]==2
    assert report["reference_independence_verified"] is False
    assert report["publication_authorized"] is False


@pytest.mark.parametrize("group,index,change,fault",[
    ("hours",0,{"source":"UNKNOWN"},"INCOMPLETE_HOUR"),
    ("hours",0,{"state":"PARTIAL"},"INCOMPLETE_HOUR"),
    ("hours",0,{"public_sends":1},"PUBLICATION_UNVERIFIED"),
    ("hours",0,{"halt":False},"PUBLICATION_UNVERIFIED"),
    ("targets",1,{"version":"old"},"TARGETS_MEMBERSHIP"),
    ("targets",1,{"cutoff":"2026-12-10T06:06:00Z"},"TARGETS_MEMBERSHIP"),
    ("agents",1,{"agent":"A1"},"AGENTS_MEMBERSHIP"),
    ("manager",0,{"player1":"X-R","player2":"X-L"},"MANAGER_MEMBERSHIP"),
    ("manager",1,{"reason":""},"INVALID_OUTCOME"),
])
def test_individual_faults(group,index,change,fault):
    e,o=example()
    o[group][index].update(change)
    report=review(e,o)
    assert report["status"]=="INCOMPLETE"
    assert fault in report["faults"]


def test_equal_counts_cannot_conceal_substituted_fixture_or_hour():
    e,o=example()
    for group,n in (("targets",1),("agents",3),("manager",1)):
        o[group][n:]=deepcopy(o[group][:n])
    o["hours"][1]=deepcopy(o["hours"][0])
    report=review(e,o)
    assert set(report["faults"])=={"HOURS_MEMBERSHIP","TARGETS_MEMBERSHIP",
                                  "AGENTS_MEMBERSHIP","MANAGER_MEMBERSHIP"}
    assert report["differences"]["targets"]["missing"][0]["identity"][1]=="Y"
    assert report["differences"]["targets"]["unexpected"][0]["identity"][1]=="X"
    assert report["observed_target_rows"]==report["expected_targets"]==2


def test_manifest_bytes_must_match_external_witness_and_quiet_day_is_not_pass():
    e,o=example()
    raw=encode(e)
    with pytest.raises(ValueError,match="digest mismatch"):
        review_private_window(raw+b" ",encode(o),witnessed_expected_sha256=sha256(raw).hexdigest())
    e["due"]=[]
    for group in ("targets","agents","manager"):
        o[group]=[]
    assert review(e,o)["faults"]==["NO_EXERCISED_TARGET"]


def test_reference_rejects_multiple_versions_for_same_slot_fixture():
    e,o=example()
    e["due"].append(dict(e["due"][0],version="v2"))
    with pytest.raises(ValueError,match="ambiguous"):
        review(e,o)
