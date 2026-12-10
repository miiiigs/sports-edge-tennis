from datetime import UTC, datetime, timedelta

from sports_edge_tennis.live.prospective_target_reconciliation import classify_targets

START = datetime(2026, 12, 3, 8, 30, tzinfo=UTC)
DEADLINE = START - timedelta(minutes=30)
ISSUED = DEADLINE - timedelta(seconds=2)


def test_observer_one_second_gap_is_explicit_without_admitting_late_record():
    row = (1, 2, ISSUED, START, "CHALLENGER", 10, 2)
    on_time = classify_targets([row], captured_at=DEADLINE,
        end=START+timedelta(days=4), observed_keys={(1,2)})
    late = classify_targets([row], captured_at=DEADLINE+timedelta(seconds=1),
        end=START+timedelta(days=4), observed_keys=set())
    assert on_time["counts"] == {"OBSERVED":1}
    assert late["counts"] == {"OBSERVATION_AFTER_DEADLINE":1}
    assert late["completed_run_targets"] == 1
    assert late["independent_archive_verified"] is False


def test_repeat_late_finalization_and_unexplained_are_distinct():
    rows = [
        (1,2,ISSUED,START,"CHALLENGER",10,1),
        (2,2,DEADLINE+timedelta(seconds=1),START,"CHALLENGER",10,2),
        (3,2,ISSUED,START+timedelta(hours=1),"ATP_MAIN",10,2),
    ]
    report=classify_targets(rows,captured_at=DEADLINE+timedelta(seconds=2),
        end=START+timedelta(days=4),observed_keys=set())
    assert report["counts"] == {"FINALIZED_AFTER_DEADLINE":1,
        "NOT_OBSERVED_OTHER_REASON":1,"SUBSEQUENT_RUN":1}
    assert sum(report["counts"].values()) == report["completed_run_targets"]


def test_unmatched_observed_record_is_not_reconciled():
    report=classify_targets([],captured_at=DEADLINE,
        end=START+timedelta(days=4),observed_keys={(1,2)})
    assert report["status"] == "INCOMPLETE"

def test_unknown_tour_and_unexplained_target_are_incomplete():
    rows=[(1,2,ISSUED,START,None,10,2),
          (2,2,ISSUED,START,"CHALLENGER",10,2)]
    result=classify_targets(rows,captured_at=DEADLINE,end=START+timedelta(days=4),
                            observed_keys=set())
    assert result["status"]=="INCOMPLETE"
    assert result["unresolved_target_count"]==2
    assert result["counts"]=={"TOUR_SCOPE_UNRESOLVED":1,"NOT_OBSERVED_OTHER_REASON":1}



def test_observed_reissue_and_late_capture_are_never_reconciled():
    rows = [
        (1,2,ISSUED,START,"CHALLENGER",10,1),
        (2,2,ISSUED,START,"ATP_MAIN",10,2),
        (3,2,ISSUED,START+timedelta(hours=1),"ATP_MAIN",10,2),
    ]
    report=classify_targets(rows,captured_at=DEADLINE+timedelta(seconds=1),
        end=START+timedelta(days=4),observed_keys={(1,2),(2,2),(3,2)})
    assert report["counts"]=={"SUBSEQUENT_RUN":1,"OBSERVATION_AFTER_DEADLINE":1,"OBSERVED":1}
    assert report["status"]=="INCOMPLETE"
    assert report["contradictory_observed_count"]==2
    assert report["contradictory_observed_records"]==[
        {"match_id":1,"run_id":2,"reason":"SUBSEQUENT_RUN"},
        {"match_id":2,"run_id":2,"reason":"OBSERVATION_AFTER_DEADLINE"},
    ]
    assert report["independent_archive_verified"] is False


def test_observed_unavailable_original_identity_is_not_reconciled():
    rows=[(1,2,ISSUED,None,"CHALLENGER",10,2),
          (2,2,ISSUED,START,"CHALLENGER",10,None)]
    report=classify_targets(rows,captured_at=DEADLINE,
        end=START+timedelta(days=4),observed_keys={(1,2),(2,2)})
    assert report["status"]=="INCOMPLETE"
    assert report["contradictory_observed_count"]==2
    assert report["unresolved_target_count"]==2
    assert report["counts"]=={"FIRST_RUN_UNRESOLVED":1,"INCOMPLETE_ORIGINAL_MATCH_EVIDENCE":1}


def test_observed_outside_horizon_or_scope_is_not_reconciled():
    end=START+timedelta(days=4)
    rows=[(1,2,ISSUED,START,"ITF",10,2),
          (2,2,ISSUED,end,"CHALLENGER",10,2)]
    report=classify_targets(rows,captured_at=DEADLINE,end=end,observed_keys={(1,2),(2,2)})
    assert report["status"]=="INCOMPLETE"
    assert report["contradictory_observed_count"]==2
    assert report["counts"]=={"OUT_OF_SCOPE":1,"BEYOND_OBSERVATION_HORIZON":1}
