from hashlib import sha256
import json
import pytest
from sports_edge_tennis.validation.acquisition_archive_adapter import FIELDS,DENOMINATOR,adapt_census

def fixture():
    r={k:True for k in FIELDS}
    r.update(match_id=10,tournament_crosswalk_present=False,complete_edition_window=False)
    return {"denominator":DENOMINATOR,"cutoff":"2026-12-01T04:00:00Z",
            "internal_eligible":1,"fixtures":[r],"counts":{k:int(r[k]) for k in FIELDS}}

def run(d):
    raw=json.dumps(d).encode()
    return adapt_census(d,expected_sha256=sha256(raw).hexdigest(),raw_bytes=raw)

def test_presence_is_not_book_specific_or_independent_verification():
    r=run(fixture())
    assert r["internal_fixture_count"]==1 and r["presence_counts"]["persisted_valid_pair"]==1
    assert not r["bookmaker_specific_evidence"] and not r["ordered_identity_verified"]
    assert not r["freshness_verified"] and not r["execution_authorized"]

def test_aggregate_disagreement_and_digest_fail_closed():
    d=fixture()
    d["counts"]["persisted_valid_pair"]=0
    with pytest.raises(ValueError,match="aggregate mismatch"):
        run(d)
    with pytest.raises(ValueError,match="digest mismatch"):
        adapt_census(d,expected_sha256="0"*64,raw_bytes=json.dumps(d).encode())

def test_summary_without_membership_is_not_a_register():
    d=fixture()
    d.pop("fixtures")
    with pytest.raises(KeyError):
        run(d)
