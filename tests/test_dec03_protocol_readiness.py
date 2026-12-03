from datetime import UTC, datetime, timedelta
from sports_edge_tennis.validation.dec03_protocol_readiness import (
    REQUIRED_PREREQUISITES, ZERO_COUNTS, assess_prerequisites, assess_week,
)

START = datetime(2026,12,7,tzinfo=UTC)

def rows():
    return [dict(hour=START+timedelta(hours=i), accounted=True,
                 evidence_ref="synthetic", eligible_originals=0, alert_required=False,
                 **{k:0 for k in ZERO_COUNTS}) for i in range(168)]

def test_missing_receipts_never_authorizes():
    result = assess_prerequisites({})
    assert result["status"] == "BLOCKED"
    assert len(result["missing"]) == len(REQUIRED_PREREQUISITES)
    assert not assess_prerequisites({k:"synthetic" for k in REQUIRED_PREREQUISITES})["activation_authorized"]

def test_empty_week_and_duplicate_hours_fail():
    r=rows()
    assert "NO_ELIGIBLE_COMPLETE_TRACE_PER_CLAIMED_ROUTE" in assess_week(start=START,slots=r,claimed_routes=["test"])["reasons"]
    r[-1]=r[0].copy()
    assert "NOT_EXACTLY_168_DISTINCT_HOURS" in assess_week(start=START,slots=r,claimed_routes=["test"])["reasons"]

def test_structural_week_cannot_certify_independent_evidence():
    r=rows()
    r[0].update(eligible_originals=1, route="test", retrieval_receipt="synthetic",
                alert_required=False, complete_trace_ref="synthetic")
    result=assess_week(start=START,slots=r,claimed_routes=["test"])
    assert result["status"]=="REQUIRES_INDEPENDENT_REVIEW"
    assert not result["external_receipts_verified"] and not result["confirmation_authorized"]
    assert "RESTART_WEEK_AFTER_MATERIAL_REPAIR" in assess_week(start=START,slots=r,claimed_routes=["test"],material_repair=True)["reasons"]
    r[1].pop("missed_eligible_originals")
    assert "MISSING_OR_NONZERO_INTEGRITY_COUNT" in assess_week(start=START,slots=r,claimed_routes=["test"])["reasons"]


def test_missing_alert_disposition_and_unaccounted_hour_are_not_counted_as_pass():
    r=rows()
    r[0]["accounted"]=False
    r[1].pop("alert_required")
    result=assess_week(start=START,slots=r,claimed_routes=["test"])
    assert result["hours_accounted"]==167
    assert "UNACCOUNTED_HOUR" in result["reasons"]
    assert "MISSING_ALERT_DISPOSITION" in result["reasons"]
