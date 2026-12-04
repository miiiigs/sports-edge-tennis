from datetime import UTC, datetime

from sports_edge_tennis.live.operational_health import (
    DATASET_NAME,
    SOURCE_SYSTEM,
    evaluate_live_operational_health,
    persist_live_operational_health,
)


NOW = datetime(2026, 9, 18, 16, 5, tzinfo=UTC)
CYCLE_START = datetime(2026, 9, 18, 16, 0, tzinfo=UTC)


class _Cursor:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _Conn:
    def __init__(self, row=None):
        self.row = (*row, None) if row is not None and len(row) == 3 else row
        if self.row is not None and len(self.row) == 4:
            self.row = (*self.row, self.row[1])
        self.calls = []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if "WITH cycle_runs AS" in sql:
            return _Cursor(self.row)
        return _Cursor(None)


def test_live_failure_is_error_with_verified_empty_cycle():
    conn = _Conn((0, 0, None))

    health = evaluate_live_operational_health(
        conn,
        cycle_started_at=CYCLE_START,
        live_status=2,
    )

    assert health.status == "ERROR"
    assert health.freshness_state == "UNKNOWN"
    assert health.error_count == 1
    assert health.completed_runs == 0
    assert health.target_count == 0
    assert len(conn.calls) == 1
    assert conn.calls[0][1] == (CYCLE_START,)


def test_successful_nonempty_cycle_is_healthy():
    finalized = datetime(2026, 9, 18, 16, 3, tzinfo=UTC)
    conn = _Conn((2, 22, finalized))

    health = evaluate_live_operational_health(
        conn,
        cycle_started_at=CYCLE_START,
        live_status=0,
    )

    assert health.status == "HEALTHY"
    assert health.freshness_state == "FRESH"
    assert health.completed_runs == 2
    assert health.target_count == 22
    assert health.latest_finalized_at == finalized
    assert health.error_count == 0
    assert "zero_volume=0" in health.notes


def test_partial_successful_horizon_is_warning_with_failed_slate_count():
    finalized = datetime(2026, 9, 19, 2, 3, tzinfo=UTC)
    conn = _Conn((2, 90, finalized))

    health = evaluate_live_operational_health(
        conn,
        cycle_started_at=datetime(2026, 9, 19, 2, 0, tzinfo=UTC),
        live_status=0,
        failed_slates=1,
    )

    assert health.status == "WARNING"
    assert health.freshness_state == "FRESH"
    assert health.completed_runs == 2
    assert health.target_count == 90
    assert health.error_count == 1
    assert "failed_slates=1" in health.notes
    assert "partial_slate_failure=1" in health.notes


def test_successful_zero_target_cycle_is_warning_not_failure():
    finalized = datetime(2026, 9, 18, 16, 3, tzinfo=UTC)
    conn = _Conn((2, 0, finalized))

    health = evaluate_live_operational_health(
        conn,
        cycle_started_at=CYCLE_START,
        live_status=0,
    )

    assert health.status == "WARNING"
    assert health.freshness_state == "FRESH"
    assert health.completed_runs == 2
    assert health.target_count == 0
    assert health.error_count == 0
    assert "zero_volume=1" in health.notes


def test_success_without_completed_run_is_warning():
    conn = _Conn((0, 0, None))

    health = evaluate_live_operational_health(
        conn,
        cycle_started_at=CYCLE_START,
        live_status=0,
    )

    assert health.status == "WARNING"
    assert health.freshness_state == "UNKNOWN"
    assert health.latest_finalized_at is None
    assert "no completed production run" in health.notes


def test_persist_live_operational_health_appends_health_row():
    finalized = datetime(2026, 9, 18, 16, 3, tzinfo=UTC)
    conn = _Conn()
    health = evaluate_live_operational_health(
        _Conn((2, 22, finalized)),
        cycle_started_at=CYCLE_START,
        live_status=0,
    )

    persist_live_operational_health(
        conn,
        health=health,
        checked_at=NOW,
    )

    assert len(conn.calls) == 1
    sql, params = conn.calls[0]
    assert "INSERT INTO data_health_checks" in sql
    assert params[0] == SOURCE_SYSTEM
    assert params[1] == DATASET_NAME
    assert params[2] == NOW
    assert params[3] == finalized
    assert params[4] == "FRESH"
    assert params[5] == 0
    assert params[6] == "HEALTHY"


def test_failed_cycle_preserves_completed_forecast_evidence():
    finalized = datetime(2026, 9, 18, 16, 3, tzinfo=UTC)
    conn = _Conn((2, 22, finalized))
    health = evaluate_live_operational_health(
        conn, cycle_started_at=CYCLE_START, live_status=2, failed_slates=1
    )
    assert health.status == "ERROR"
    assert health.completed_runs == 2
    assert health.target_count == 22
    assert health.latest_finalized_at == finalized
    assert "live_batch_status=2" in health.notes


def test_failed_cycle_with_unavailable_evidence_does_not_manufacture_zero():
    import pytest
    with pytest.raises(RuntimeError, match="no row"):
        evaluate_live_operational_health(
            _Conn(None), cycle_started_at=CYCLE_START, live_status=2
        )


def test_intentional_halt_is_not_healthy():
    health = evaluate_live_operational_health(
        _Conn((1,25,NOW)), cycle_started_at=CYCLE_START,
        live_status=0, terminal_reason="HALTED_RECOVERY_ONLY")
    assert health.status == "WARNING"
    assert health.completed_runs == 1 and health.target_count == 25
    assert "HALTED_RECOVERY_ONLY" in health.notes


def test_terminal_settlement_failure_preserves_forecasts():
    health = evaluate_live_operational_health(
        _Conn((1,25,NOW)), cycle_started_at=CYCLE_START,
        live_status=2, terminal_reason="HALTED_SETTLEMENT_FAILED",
        failed_slates=1)
    assert health.status == "ERROR"
    assert health.completed_runs == 1 and health.target_count == 25
    assert "HALTED_SETTLEMENT_FAILED" in health.notes


def test_validation_only_not_healthy():
    health = evaluate_live_operational_health(
        _Conn((1,25,NOW)), cycle_started_at=CYCLE_START,
        live_status=0, terminal_reason="VALIDATION_ONLY")
    assert health.status == "WARNING"


def test_no_bet_cycle_with_active_global_halt_is_not_healthy():
    conn = _Conn((2, 29, NOW, "HALT"))
    health = evaluate_live_operational_health(
        conn, cycle_started_at=CYCLE_START, live_status=0,
        terminal_reason="NORMAL_RETURN",
    )
    assert health.status == "WARNING"
    assert health.completed_runs == 2 and health.target_count == 29
    assert "publication_control=HALT" in health.notes
    assert "terminal_reason=NORMAL_RETURN" in health.notes
    sql, params = conn.calls[0]
    assert "FROM publication_control_events" in sql
    assert "ORDER BY created_at DESC, publication_control_event_id DESC" in sql
    assert params == (CYCLE_START,)


def test_halt_does_not_mask_real_cycle_failure():
    health = evaluate_live_operational_health(
        _Conn((2, 29, NOW, "HALT")), cycle_started_at=CYCLE_START,
        live_status=2, failed_slates=1, terminal_reason="SETTLEMENT_FAILED",
    )
    assert health.status == "ERROR"
    assert health.completed_runs == 2 and health.target_count == 29
    assert health.error_count == 1
    assert "publication_control=HALT" in health.notes


def test_explicit_enable_with_completed_nonempty_cycle_is_healthy():
    health = evaluate_live_operational_health(
        _Conn((2, 29, NOW, "ENABLE")), cycle_started_at=CYCLE_START,
        live_status=0, terminal_reason="NORMAL_RETURN",
    )
    assert health.status == "HEALTHY"


def test_pending_refresh_unavailable_cannot_be_healthy():
    for reason in ("PENDING_REFRESH_UNAVAILABLE", "HALTED_PENDING_REFRESH_UNAVAILABLE"):
        health = evaluate_live_operational_health(
            _Conn((2,29,NOW,"ENABLE")), cycle_started_at=CYCLE_START,
            live_status=0, terminal_reason=reason)
        assert health.status == "WARNING"
        assert health.target_count == 29
        assert reason in health.notes


def test_exact_reported_run_ids_replace_window_and_missing_ids_warn():
    conn = _Conn((2,29,NOW,"ENABLE"))
    health = evaluate_live_operational_health(conn, cycle_started_at=CYCLE_START,
        live_status=0, prediction_run_ids=(60,61), require_exact_attribution=True)
    assert health.status == "HEALTHY"
    assert conn.calls[0][1] == ([60,61],)
    assert "prediction_run_id = ANY" in conn.calls[0][0]
    assert "started_at >= %s" not in conn.calls[0][0]
    assert "EXACT_REPORTED_IDS" in health.notes
    for ids in (None,(60,61,62)):
        health = evaluate_live_operational_health(_Conn((2,29,NOW,"ENABLE")),
            cycle_started_at=CYCLE_START, live_status=0, prediction_run_ids=ids,
            require_exact_attribution=True)
        assert health.status == "WARNING"
        assert "RUN_ATTRIBUTION_UNVERIFIED" in health.notes


def test_unique_fixture_accounting_on_every_terminal_path():
    for live_status,failed_slates,action in ((0,0,"ENABLE"),(0,1,"ENABLE"),
                                              (0,0,"HALT"),(2,1,"HALT")):
        conn = _Conn((7,114,NOW,action,37))
        health = evaluate_live_operational_health(
            conn,cycle_started_at=CYCLE_START,live_status=live_status,
            failed_slates=failed_slates,prediction_run_ids=tuple(range(2968,2975)))
        assert health.target_count == 114
        assert "unique_fixtures=37 repeated_evaluations=77" in health.notes
        assert "count(DISTINCT prt.match_id)" in conn.calls[0][0]
        assert "run_attribution=EXACT_REPORTED_IDS" in health.notes

def test_invalid_distinct_fixture_count_is_not_silently_accepted():
    import pytest
    with pytest.raises(RuntimeError,match="invalid fixture accounting"):
        evaluate_live_operational_health(_Conn((1,3,NOW,"HALT",4)),
            cycle_started_at=CYCLE_START,live_status=0)
