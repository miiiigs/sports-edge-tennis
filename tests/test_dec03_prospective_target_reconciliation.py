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
