from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import pytest
from sports_edge_tennis.validation.acquisition_three_slot_review import (
    VERSION, read_slots, run_review,
)

def inputs(tmp_path):
    csv=tmp_path/"roster.csv"
    csv.write_text("source_match_id,tour_scope,draw_stage,match_type,scheduled_start_utc,first_published_utc\n"
                   "A,ATP_MAIN,MAIN,SINGLES,2026-12-08T20:00:00Z,2026-12-08T10:00:00Z\n"
                   "B,CHALLENGER,MAIN,SINGLES,2026-12-08T21:00:00Z,\n"
                   "Q,ATP_MAIN,QUALIFYING,SINGLES,2026-12-08T21:00:00Z,2026-12-08T10:00:00Z\n")
    meta=tmp_path/"source.json"
    meta.write_text(json.dumps(dict(source_system="SYNTHETIC_REFERENCE",export_version="v1",
        licence_reference="synthetic-test-only",owner_approved_commercial_validation=True,
        provider_declares_complete_window=False,requested_window_start_utc="2026-12-08T00:00:00Z",
        requested_window_end_utc="2026-12-09T00:00:00Z",report_as_of_utc="2026-12-09T00:01:00Z",
        file_sha256=sha256(csv.read_bytes()).hexdigest())))
    obj=dict(version=VERSION,source_csv_sha256=sha256(csv.read_bytes()).hexdigest(),
             source_manifest_sha256=sha256(meta.read_bytes()).hexdigest(),
             books=["bet365","1xbet","pinnacle+30"],slots=[
                 dict(scheduled_at="2026-12-08T14:00:00Z",state="COMPLETED",cutoff="2026-12-08T14:06:00Z",
                      deployed_sha="a"*40,execution_reference="synthetic-log"),
                 dict(scheduled_at="2026-12-08T15:00:00Z",state="MISSED",cutoff=None,deployed_sha=None,execution_reference=None),
                 dict(scheduled_at="2026-12-08T16:00:00Z",state="FAILED",cutoff="2026-12-08T16:03:00Z",
                      deployed_sha="a"*40,execution_reference="synthetic-failure")])
    slots=tmp_path/"slots.json"
    slots.write_text(json.dumps(obj))
    return csv,meta,slots,obj

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

@pytest.mark.parametrize("mutation,reason",[
    ("gap","consecutive"),("invented","invent execution"),("duplicate_book","unique"),
    ("missing_sha","exact revision"),("outside_cutoff","outside scheduled"),
])
def test_reject_invalid_slot_declarations(tmp_path,mutation,reason):
    _,_,slots,obj=inputs(tmp_path)
    if mutation=="gap": obj["slots"][1]["scheduled_at"]="2026-12-08T17:00:00Z"
    elif mutation=="invented": obj["slots"][1]["cutoff"]="2026-12-08T15:01:00Z"
    elif mutation=="duplicate_book": obj["books"].append("1xbet")
    elif mutation=="missing_sha": obj["slots"][0]["deployed_sha"]=None
    else: obj["slots"][0]["cutoff"]="2026-12-08T15:00:00Z"
    slots.write_text(json.dumps(obj))
    with pytest.raises(ValueError,match=reason):
        read_slots(slots,digest(slots))

def test_three_slot_census_keeps_unmapped_and_missed_rows(db,tmp_path):
    csv,meta,slots,_=inputs(tmp_path)
    report=run_review(db,csv_path=csv,source_manifest_path=meta,slots_path=slots,
                      expected_slots_sha256=digest(slots))
    assert report["expected_rows"]==18 and report["qualifying_excluded"]==1
    assert len({(r["source_fixture_id"],r["bookmaker"],r["scheduled_slot"]) for r in report["rows"]})==18
    assert sum(r["first_unresolved_stage"]=="SLOT_EXECUTION" for r in report["rows"])==6
    assert sum(r["stored_identity_state"]=="NO_EXACT_STORED_MAPPING" for r in report["rows"])==12
    assert report["provider_calls"]==0 and not report["official_coverage_verified"]

def test_manifest_tampering_fails_before_database(tmp_path):
    csv,meta,slots,_=inputs(tmp_path)
    meta.write_text(meta.read_text()+" ")
    with pytest.raises(ValueError,match="source manifest SHA256"):
        run_review(None,csv_path=csv,source_manifest_path=meta,slots_path=slots,
                   expected_slots_sha256=digest(slots))
