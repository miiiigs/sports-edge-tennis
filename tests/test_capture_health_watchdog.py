"""Regression tests for the independent capture-health watchdog."""
from datetime import UTC, datetime, timedelta

import pytest

from ops.validation import capture_health_watchdog as watchdog
from sports_edge_tennis.validation.fixture_lifecycle import (
    NOTIFY_INCIDENT,
    NOTIFY_NONE,
    NOTIFY_RECOVERY,
    decide_monitoring_notification,
    detect_capture_gaps,
    expected_execution_slots,
    reconcile_expected_executions,
)

# The real 12-16 November 2026 outage boundaries, read from data_health_checks.
LAST_BEFORE_GAP = datetime(2026, 11, 12, 23, 1, 16, tzinfo=UTC)
FIRST_AFTER_GAP = datetime(2026, 11, 16, 23, 5, 34, tzinfo=UTC)
RECOVERY_HEALTHY = datetime(2026, 11, 17, 0, 3, 28, tzinfo=UTC)
WINDOW_START = datetime(2026, 11, 12, 23, 0, tzinfo=UTC)
WINDOW_END = datetime(2026, 11, 17, 0, 0, tzinfo=UTC)


def test_expected_slots_are_derived_from_the_schedule_not_from_runs():
    slots = expected_execution_slots(WINDOW_START, WINDOW_END, timedelta(hours=1))
    assert len(slots) == 98  # 12 Nov 23:00 through 17 Nov 00:00 inclusive
    assert slots[0] == WINDOW_START
    assert slots[-1] == datetime(2026, 11, 17, 0, 0, tzinfo=UTC)


def test_production_gap_is_95_missed_hourly_executions():
    reconciliation = reconcile_expected_executions(
        [LAST_BEFORE_GAP, FIRST_AFTER_GAP, RECOVERY_HEALTHY],
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        expected_interval=timedelta(hours=1),
    )
    assert reconciliation.expected_slot_count == 98
    assert reconciliation.matched_slot_count == 3
    assert reconciliation.missing_count == 95
    assert reconciliation.missing_slots[0] == datetime(
        2026, 11, 13, 0, 0, tzinfo=UTC
    )
    assert reconciliation.missing_slots[-1] == datetime(
        2026, 11, 16, 22, 0, tzinfo=UTC
    )
    assert reconciliation.duplicate_count == 0


def test_duplicate_execution_in_one_slot_is_flagged_not_counted_as_two_runs():
    first = datetime(2026, 11, 12, 23, 1, tzinfo=UTC)
    second = datetime(2026, 11, 12, 23, 40, tzinfo=UTC)
    reconciliation = reconcile_expected_executions(
        [first, second],
        window_start=WINDOW_START,
        window_end=WINDOW_START + timedelta(hours=1),
        expected_interval=timedelta(hours=1),
    )
    assert reconciliation.matched_slot_count == 1
    assert reconciliation.missing_count == 1
    assert reconciliation.duplicate_count == 1
    assert reconciliation.duplicate_slots[0]["execution_count"] == 2


def test_execution_outside_the_window_is_reported_not_silently_dropped():
    outside = datetime(2026, 11, 17, 1, 3, 28, tzinfo=UTC)
    reconciliation = reconcile_expected_executions(
        [outside],
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        expected_interval=timedelta(hours=1),
    )
    assert reconciliation.unexpected_executions == (outside,)
    assert reconciliation.missing_count == 98


def test_silent_runner_is_detected_without_any_runner_written_rows():
    health = detect_capture_gaps(
        [],
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        expected_interval=timedelta(hours=1),
    )
    assert health.status == "NO_HEARTBEAT"
    assert health.heartbeat_count == 0


def _failure_report(*datasets):
    return {
        "status": "FAILED",
        "failed_datasets": list(datasets),
    }


def test_incident_notification_is_sent_once_and_recovery_is_sent_once():
    now = datetime(2026, 11, 16, 23, 5, tzinfo=UTC)
    first = decide_monitoring_notification(
        _failure_report("live_batch_health"), None, observed_at=now
    )
    assert first.action == NOTIFY_INCIDENT
    assert first.detail == "INCIDENT_STARTED"

    duplicate = decide_monitoring_notification(
        _failure_report("live_batch_health"), first.state, observed_at=now
    )
    assert duplicate.action == NOTIFY_NONE
    assert duplicate.detail == "DUPLICATE_INCIDENT_SUPPRESSED"

    changed = decide_monitoring_notification(
        _failure_report("live_batch_health", "fixture_ingestion"),
        first.state,
        observed_at=now,
    )
    assert changed.action == NOTIFY_INCIDENT
    assert changed.detail == "INCIDENT_CHANGED"

    recovered = decide_monitoring_notification(
        {"status": "HEALTHY", "failed_datasets": []},
        changed.state,
        observed_at=now,
    )
    assert recovered.action == NOTIFY_RECOVERY
    assert recovered.state["active_fingerprint"] is None

    quiet = decide_monitoring_notification(
        {"status": "HEALTHY", "failed_datasets": []},
        recovered.state,
        observed_at=now,
    )
    assert quiet.action == NOTIFY_NONE
    assert quiet.detail == "HEALTHY_NO_CHANGE"


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeConnection:
    def __init__(self, rows_by_dataset):
        self._rows = rows_by_dataset

    def execute(self, sql, params=None):
        if "WITH candidate_matches" in sql:
            return _FakeResult([])
        for dataset, rows in self._rows.items():
            if dataset in sql:
                return _FakeResult([(row,) for row in rows])
        return _FakeResult([])


def test_build_report_reconciles_missing_slots_and_preserves_datasets():
    conn = _FakeConnection(
        {
            "api_tennis_scheduled_fixtures": [
                LAST_BEFORE_GAP,
                FIRST_AFTER_GAP,
                RECOVERY_HEALTHY,
            ],
            "LIVE_BATCH_RUNTIME": [
                LAST_BEFORE_GAP,
                FIRST_AFTER_GAP,
                RECOVERY_HEALTHY,
            ],
            "prediction_runs": [
                LAST_BEFORE_GAP,
                FIRST_AFTER_GAP,
                RECOVERY_HEALTHY,
            ],
        }
    )
    report = watchdog.build_report(
        conn,
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        expected_interval=timedelta(hours=1),
    )
    assert report["status"] == "FAILED"
    assert report["total_missing_execution_slots"] == 3 * 95
    dataset = report["datasets"]["live_batch_health"]
    assert dataset["missing_execution_count"] == 95
    assert dataset["matched_execution_count"] == 3
    assert dataset["missing_execution_slots"][0].startswith("2026-11-13T00:00")
    assert dataset["missing_execution_slots_truncated"] is True


def test_prediction_runner_outage_does_not_stop_other_monitoring():
    """The watchdog is independent: missing prediction-run rows are data, not a crash."""
    conn = _FakeConnection(
        {
            "api_tennis_scheduled_fixtures": [
                LAST_BEFORE_GAP,
                FIRST_AFTER_GAP,
            ],
            "LIVE_BATCH_RUNTIME": [
                LAST_BEFORE_GAP,
                FIRST_AFTER_GAP,
            ],
            # The prediction runner is unavailable: zero rows in its stream.
            "prediction_runs": [],
        }
    )
    report = watchdog.build_report(
        conn,
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        expected_interval=timedelta(hours=1),
    )
    assert report["status"] == "FAILED"
    assert "completed_prediction_runs" in report["failed_datasets"]
    assert report["datasets"]["completed_prediction_runs"]["status"] == "NO_HEARTBEAT"
    # The other streams were still measured and reconciled.
    assert report["datasets"]["live_batch_health"]["heartbeat_count"] == 2
    assert report["datasets"]["fixture_ingestion"]["heartbeat_count"] == 2
    assert report["total_missing_execution_slots"] > 0


def test_state_round_trip_suppresses_duplicate_notifications(tmp_path):
    state_path = tmp_path / "watchdog-state.json"
    now = datetime(2026, 11, 16, 23, 5, tzinfo=UTC)
    decision = decide_monitoring_notification(
        _failure_report("live_batch_health"), None, observed_at=now
    )
    watchdog._write_state(str(state_path), decision.state)
    assert watchdog._load_state(str(state_path))["active_fingerprint"] == (
        "live_batch_health"
    )
    assert watchdog._load_state(str(tmp_path / "absent.json")) is None


class _ConnectionContext:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, *args, **kwargs):
        return None


def test_webhook_failure_returns_distinct_exit_code(monkeypatch, tmp_path):
    report = {
        "version": "test",
        "status": "FAILED",
        "failed_datasets": ["live_batch_health"],
        "total_missing_execution_slots": 95,
        "window_start": WINDOW_START.isoformat(),
        "window_end": WINDOW_END.isoformat(),
    }
    monkeypatch.setenv("TENNIS_DATABASE_URL", "postgresql://unused")
    monkeypatch.setattr(watchdog.psycopg, "connect", lambda *a, **k: _ConnectionContext())
    monkeypatch.setattr(watchdog, "build_report", lambda *a, **k: dict(report))

    def failing_post(url, payload):
        raise RuntimeError("notifier unavailable")

    monkeypatch.setattr(watchdog, "_post_webhook", failing_post)
    exit_code = watchdog.main(
        [
            "--as-of",
            "2026-11-17T00:00:00Z",
            "--webhook-url",
            "https://notifier.invalid/hook",
            "--state-path",
            str(tmp_path / "state.json"),
        ]
    )
    assert exit_code == 2
    state = watchdog._load_state(str(tmp_path / "state.json"))
    # A failed delivery must not suppress the retry.
    assert state["active_fingerprint"] is None
    assert state["last_action"] == "DELIVERY_FAILED"
    assert state["last_delivery_error"] == "notifier unavailable"


def test_notifier_failure_does_not_advance_an_existing_incident():
    now = datetime(2026, 11, 16, 23, 5, tzinfo=UTC)
    first = decide_monitoring_notification(
        _failure_report("live_batch_health"), None, observed_at=now
    )
    # Simulate a prior delivered incident, then a failed recovery delivery.
    previous = dict(first.state)
    recovery = decide_monitoring_notification(
        {"status": "HEALTHY", "failed_datasets": []}, previous, observed_at=now
    )
    assert recovery.action == NOTIFY_RECOVERY
    failed_state = watchdog._next_state(
        previous,
        recovery,
        notification_failed=True,
        observed_at=now,
        error="notifier unavailable",
    )
    assert failed_state["active_fingerprint"] == "live_batch_health"
    retry = decide_monitoring_notification(
        {"status": "HEALTHY", "failed_datasets": []}, failed_state, observed_at=now
    )
    assert retry.action == NOTIFY_RECOVERY  # not silently suppressed


def test_successful_delivery_advances_deduplication_state():
    now = datetime(2026, 11, 16, 23, 5, tzinfo=UTC)
    decision = decide_monitoring_notification(
        _failure_report("live_batch_health"), None, observed_at=now
    )
    state = watchdog._next_state(
        None,
        decision,
        notification_failed=False,
        observed_at=now,
        error=None,
    )
    assert state["active_fingerprint"] == "live_batch_health"
    duplicate = decide_monitoring_notification(
        _failure_report("live_batch_health"), state, observed_at=now
    )
    assert duplicate.action == NOTIFY_NONE


def test_overdue_bounds_use_the_prediction_deadline_and_lookback():
    as_of = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)
    missed_start, overdue_end = watchdog.overdue_bounds(
        as_of,
        prediction_lead=timedelta(minutes=30),
        missed_lookback=timedelta(hours=2),
    )
    assert missed_start == datetime(2026, 11, 17, 10, 0, tzinfo=UTC)
    assert overdue_end == datetime(2026, 11, 17, 12, 30, tzinfo=UTC)
    with pytest.raises(ValueError):
        watchdog.overdue_bounds(
            as_of,
            prediction_lead=timedelta(0),
            missed_lookback=timedelta(hours=2),
        )


class _OverdueConnection:
    def __init__(self, overdue_rows):
        self._overdue_rows = overdue_rows

    def execute(self, sql, params=None):
        if "WITH candidate_matches" in sql:
            return _FakeResult(self._overdue_rows)
        return _FakeResult([])


def test_overdue_upcoming_fixture_without_an_on_time_target_fails_monitoring():
    as_of = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)
    conn = _OverdueConnection(
        [
            (9001, datetime(2026, 11, 17, 12, 20, tzinfo=UTC), "OVERDUE"),
            (9002, datetime(2026, 11, 17, 11, 30, tzinfo=UTC), "MISSED"),
        ]
    )
    report = watchdog.build_overdue_report(
        conn,
        as_of=as_of,
        prediction_lead=timedelta(minutes=30),
        missed_lookback=timedelta(hours=2),
    )
    assert report["status"] == "FAILED"
    assert report["overdue_count"] == 1
    assert report["missed_count"] == 1
    assert report["overdue"][0]["match_id"] == 9001
    assert report["missed"][0]["classification"] == "MISSED"
    assert report["backdated"] is False


def test_overdue_report_is_healthy_when_every_upcoming_fixture_has_a_target():
    report = watchdog.build_overdue_report(
        _OverdueConnection([]),
        as_of=datetime(2026, 11, 17, 12, 0, tzinfo=UTC),
    )
    assert report["status"] == "HEALTHY"
    assert report["overdue_count"] == 0
    assert report["missed_count"] == 0


class _MixedConnection:
    def __init__(self, heartbeat, overdue_rows):
        self._heartbeat = heartbeat
        self._overdue_rows = overdue_rows

    def execute(self, sql, params=None):
        if "WITH candidate_matches" in sql:
            return _FakeResult(self._overdue_rows)
        return _FakeResult([(self._heartbeat,)])


def test_build_report_fails_on_overdue_predictions_even_when_runs_are_healthy():
    """Service uptime is not enough: the work product itself is checked."""
    now = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)
    conn = _MixedConnection(
        now - timedelta(minutes=5),
        [(9001, now + timedelta(minutes=20), "OVERDUE")],
    )
    report = watchdog.build_report(
        conn,
        window_start=now - timedelta(hours=1),
        window_end=now,
        expected_interval=timedelta(hours=1),
    )
    assert report["status"] == "FAILED"
    assert "overdue_predictions" in report["failed_datasets"]
    assert report["overdue_predictions"]["overdue_count"] == 1


def test_overdue_prediction_alert_is_deduplicated_and_recovers():
    now = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)
    first = decide_monitoring_notification(
        _failure_report("overdue_predictions"), None, observed_at=now
    )
    assert first.action == NOTIFY_INCIDENT
    duplicate = decide_monitoring_notification(
        _failure_report("overdue_predictions"), first.state, observed_at=now
    )
    assert duplicate.action == NOTIFY_NONE
    recovered = decide_monitoring_notification(
        {"status": "HEALTHY", "failed_datasets": []},
        first.state,
        observed_at=now,
    )
    assert recovered.action == NOTIFY_RECOVERY


def test_missing_destination_does_not_consume_incident(monkeypatch, tmp_path):
    report = {
        "version":"test", "status":"FAILED", "failed_datasets":["live_batch_health"],
        "total_missing_execution_slots":1, "window_start":WINDOW_START.isoformat(),
        "window_end":WINDOW_END.isoformat(),
    }
    monkeypatch.setenv("TENNIS_DATABASE_URL", "postgresql://unused")
    monkeypatch.delenv("TENNIS_CAPTURE_WATCHDOG_WEBHOOK_URL", raising=False)
    monkeypatch.setattr(watchdog.psycopg, "connect", lambda *a, **k: _ConnectionContext())
    monkeypatch.setattr(watchdog, "build_report", lambda *a, **k: dict(report))
    state_path = str(tmp_path / "state.json")
    args = ["--as-of","2026-11-17T00:00:00Z","--state-path",state_path]
    assert watchdog.main(args) == 2
    assert watchdog._load_state(state_path)["active_fingerprint"] is None
    sent = []
    monkeypatch.setattr(watchdog, "_post_webhook", lambda url,payload: sent.append(payload))
    assert watchdog.main(args + ["--webhook-url","https://notifier.invalid/hook"]) == 1
    assert len(sent) == 1
    assert watchdog.main(args + ["--webhook-url","https://notifier.invalid/hook"]) == 1
    assert len(sent) == 1


def test_database_connection_failure_reaches_notifier(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("TENNIS_DATABASE_URL","postgresql://unused")
    def unavailable(*args, **kwargs):
        raise watchdog.psycopg.OperationalError("DO_NOT_EXPOSE_DSN")
    monkeypatch.setattr(watchdog.psycopg, "connect", unavailable)
    sent = []
    monkeypatch.setattr(watchdog,"_post_webhook",lambda url,payload:sent.append(payload))
    assert watchdog.main(["--as-of","2026-11-17T00:00:00Z",
        "--state-path",str(tmp_path/"state.json"),
        "--webhook-url","https://notifier.invalid/hook"]) == 1
    assert sent[0]["failed_datasets"] == ["database_evidence_unavailable"]
    assert sent[0]["total_missing_execution_slots"] is None
    assert "DO_NOT_EXPOSE_DSN" not in capsys.readouterr().out


def test_rehearsal_does_not_consume_incident_or_recovery(monkeypatch,tmp_path,capsys):
    import json
    monkeypatch.setenv("TENNIS_DATABASE_URL","postgresql://unused")
    monkeypatch.setattr(watchdog.psycopg,"connect",lambda *a,**k:_ConnectionContext())
    report={"version":"test","status":"FAILED","failed_datasets":["live_batch_health"],
            "total_missing_execution_slots":1,"window_start":WINDOW_START.isoformat(),
            "window_end":WINDOW_END.isoformat()}
    monkeypatch.setattr(watchdog,"build_report",lambda *a,**k:dict(report))
    sent=[]
    monkeypatch.setattr(watchdog,"_post_webhook",lambda url,payload:sent.append(payload))
    state=tmp_path/"state.json"
    args=["--as-of","2026-11-17T00:00:00Z","--state-path",str(state),
          "--webhook-url","https://notifier.invalid/hook"]
    assert watchdog.main(args+["--no-notify"])==1
    rehearsal=json.loads(capsys.readouterr().out)
    assert not state.exists() and not sent
    assert rehearsal["notification"]["mode"]=="REHEARSAL"
    assert not rehearsal["notification"]["dedup_state_advanced"]
    assert watchdog.main(args)==1
    live=json.loads(capsys.readouterr().out)
    assert len(sent)==1 and live["notification"]["transport_accepted"]
    assert not live["notification"]["destination_receipt_verified"]
    before=state.read_bytes()
    report.update(status="HEALTHY",failed_datasets=[])
    assert watchdog.main(args+["--no-notify"])==0
    assert state.read_bytes()==before and len(sent)==1
    assert watchdog.main(args)==0
    assert len(sent)==2 and sent[-1]["action"]==NOTIFY_RECOVERY


def test_missing_dsn_is_not_healthy_or_zero_unknown_counts(monkeypatch,tmp_path,capsys):
    import json
    monkeypatch.delenv("TENNIS_DATABASE_URL",raising=False)
    sent=[]
    monkeypatch.setattr(watchdog,"_post_webhook",lambda url,payload:sent.append(payload))
    assert watchdog.main(["--as-of","2026-11-17T00:00:00Z",
        "--state-path",str(tmp_path/"state.json"),"--webhook-url","https://notifier.invalid/hook"])==1
    report=json.loads(capsys.readouterr().out)
    assert report["failed_datasets"]==["database_evidence_unavailable"]
    assert sent[0]["overdue_predictions"]["overdue_count"] is None
    assert sent[0]["overdue_predictions"]["missed_count"] is None
    assert not report["notification"]["destination_receipt_verified"]
