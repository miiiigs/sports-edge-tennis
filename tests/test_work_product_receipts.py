"""Work-product receipt publisher: fail-closed logic and PostgreSQL SQL."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import json

import pytest

from sports_edge_tennis.ops.work_product_receipts import (
    STATUS_EMPTY_ACKNOWLEDGED,
    STATUS_PARTIAL,
    STATUS_UNVERIFIED,
    ReceiptScope,
    WorkProductReceiptPublisher,
)

SLOT = datetime(2026, 8, 26, 0, 0, tzinfo=UTC)
WINDOW_START = datetime(2026, 8, 23, 0, 0, tzinfo=UTC)
WINDOW_END = datetime(2026, 8, 26, 0, 0, tzinfo=UTC)


class _Cursor:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        if isinstance(self._row, list):
            return self._row[0] if self._row else None
        return self._row

    def fetchall(self):
        if isinstance(self._row, list):
            return self._row
        return [] if self._row is None else [self._row]


class _FakeConnection:
    autocommit = True

    def __init__(self, *, discovery, forecast, bookmaker, archive,
                 settlement, bookmaker_settlement=(0, 0), candidate=(1, 1)):
        self._responses = {
            "ingest_runs ir": discovery,
            "SELECT run_status, as_of, prediction_finalized_at": forecast[0],
            "SELECT match_id FROM prediction_run_targets": forecast[1],
            "SELECT match_start_at FROM match_versions": forecast[2],
            "SELECT COUNT(DISTINCT agent_code) FROM predictions": forecast[3],
            "decision_odds_snapshots": bookmaker,
            "forward_delivery_events": archive,
            "WITH bet AS": settlement,
            "forward_settlement_events": bookmaker_settlement,
            "forward_fixture_expectations": candidate,
        }
        self.seen: list[str] = []

    def execute(self, sql, params=None):
        self.seen.append(sql)
        if "to_regclass" in sql:
            return _Cursor(("public.table",))
        for marker, row in self._responses.items():
            if marker in sql:
                return _Cursor(row)
        raise AssertionError(f"unexpected SQL: {sql[:120]}")


def _scope(**overrides):
    base = dict(
        slot=SLOT,
        window_start=WINDOW_START,
        window_end=WINDOW_END,
        prediction_run_id=7,
        experiment_id="EXP-1",
        cutoff=WINDOW_END,
    )
    base.update(overrides)
    return ReceiptScope(**base)


def _publisher(conn):
    return WorkProductReceiptPublisher(conn, clock=lambda: WINDOW_END)


def _forecast_rows(expected: int = 1, persisted: int = 1):
    start = WINDOW_END + timedelta(days=1)
    target_rows = [(index + 1,) for index in range(expected)]
    return (
        ("COMPLETED", WINDOW_END - timedelta(hours=3),
         WINDOW_END - timedelta(hours=2), "EXP-1"),
        target_rows,
        (start,),
        (3 if persisted else 2,),
    )


def _healthy():
    return _FakeConnection(
        discovery=(1, 1, 0, 1, 0),
        forecast=_forecast_rows(1, 1),
        bookmaker=(1, 1),
        archive=(1, 1),
        settlement=(1, 1, 0),
        candidate=(1, 1),
    )


def test_all_seven_stages_verified_produces_a_successful_receipt():
    collected = _publisher(_healthy()).collect(_scope())
    assert collected["success"] is True
    assert collected["missing_stages"] == ()
    checks = {check["stage"]: check for check in collected["checks"]}
    assert len(checks) == 7
    assert all(check["durable"] for check in checks.values())
    assert collected["receipt"].record.eligible_fixture_count == 1
    assert collected["receipt"].record.reconciliation_completed is True


def test_partial_forecast_never_produces_success():
    healthy = _healthy()
    healthy._responses["SELECT match_id FROM prediction_run_targets"] = [(1,)]
    healthy._responses["SELECT COUNT(DISTINCT agent_code) FROM predictions"] = (2,)
    collected = _publisher(healthy).collect(_scope())
    assert collected["success"] is False
    assert "FORECAST_GENERATION" in collected["missing_stages"]
    checks = {check["stage"]: check for check in collected["checks"]}
    assert checks["FORECAST_GENERATION"]["status"] == STATUS_PARTIAL


def test_partial_discovery_never_produces_success():
    healthy = _healthy()
    healthy._responses["ingest_runs ir"] = (5, 3, 1, 1, 2)
    collected = _publisher(healthy).collect(_scope())
    assert collected["success"] is False
    assert "FIXTURE_DISCOVERY" in collected["missing_stages"]


def test_zero_discovery_requires_an_explicit_acknowledgement():
    zero = _FakeConnection(
        discovery=(0, 0, 0, 1, 0),
        forecast=_forecast_rows(0, 0),
        bookmaker=(0, 0),
        archive=(0, 0),
        settlement=(0, 0, 0),
        candidate=(0, 0),
    )
    refused = _publisher(zero).collect(_scope())
    assert refused["success"] is False
    assert "FIXTURE_DISCOVERY" in refused["missing_stages"]

    acknowledged = _publisher(zero).collect(
        _scope(acknowledge_empty_discovery=True)
    )
    assert acknowledged["success"] is True
    checks = {check["stage"]: check for check in acknowledged["checks"]}
    assert checks["FIXTURE_DISCOVERY"]["status"] == STATUS_EMPTY_ACKNOWLEDGED
    assert checks["FORECAST_GENERATION"]["status"] == STATUS_EMPTY_ACKNOWLEDGED
    assert acknowledged["receipt"].record.eligible_fixture_count == 0


def test_archive_acknowledgement_mismatch_is_partial():
    healthy = _healthy()
    healthy._responses["forward_delivery_events"] = (2, 1)
    collected = _publisher(healthy).collect(_scope())
    assert "INDEPENDENT_ARCHIVAL" in collected["missing_stages"]
    checks = {check["stage"]: check for check in collected["checks"]}
    assert checks["INDEPENDENT_ARCHIVAL"]["status"] == STATUS_PARTIAL


def test_stale_official_result_is_partial():
    healthy = _healthy()
    healthy._responses["WITH bet AS"] = (1, 1, 1)
    collected = _publisher(healthy).collect(_scope())
    assert "OFFICIAL_SETTLEMENT" in collected["missing_stages"]
    checks = {check["stage"]: check for check in collected["checks"]}
    assert checks["OFFICIAL_SETTLEMENT"]["detail"] == (
        "SETTLEMENT_BOUND_TO_STALE_RESULT_OBSERVATION"
    )


def test_no_approved_bookmaker_rules_is_acknowledged_empty_not_inferred():
    healthy = _healthy()
    collected = _publisher(healthy).collect(_scope())
    checks = {check["stage"]: check for check in collected["checks"]}
    check = checks["BOOKMAKER_SETTLEMENT"]
    assert check["status"] == STATUS_EMPTY_ACKNOWLEDGED
    assert check["acknowledges_empty"] is True
    assert "NO_APPROVED_BOOKMAKER_RULES" in check["verification"]


def test_approved_rules_without_a_graded_ledger_is_partial():
    healthy = _healthy()
    healthy._responses["forward_settlement_events"] = (1, 0)
    collected = _publisher(healthy).collect(
        _scope(approved_bookmaker_rules={("book-a", "rule-v1"): "ref-1"})
    )
    assert "BOOKMAKER_SETTLEMENT" in collected["missing_stages"]


def test_missing_forward_tables_are_unverified_not_zero():
    class NoTables(_FakeConnection):
        def execute(self, sql, params=None):
            if "to_regclass" in sql:
                return _Cursor((None,))
            return super().execute(sql, params)

    conn = NoTables(
        discovery=(1, 1, 0, 1, 0),
        forecast=_forecast_rows(1, 1),
        bookmaker=(1, 1),
        archive=(0, 0),
        settlement=(1, 1, 0),
    )
    collected = _publisher(conn).collect(_scope())
    checks = {check["stage"]: check for check in collected["checks"]}
    assert checks["INDEPENDENT_ARCHIVAL"]["status"] == STATUS_UNVERIFIED
    assert checks["PROSPECTIVE_CANDIDATE_EXECUTION"]["status"] == STATUS_UNVERIFIED
    assert collected["success"] is False


def test_scope_rejects_naive_time_and_out_of_window_slot():
    with pytest.raises(ValueError):
        ReceiptScope(
            slot=datetime(2026, 8, 26),
            window_start=WINDOW_START,
            window_end=WINDOW_END,
        )
    with pytest.raises(ValueError):
        ReceiptScope(
            slot=datetime(2026, 8, 30, tzinfo=UTC),
            window_start=WINDOW_START,
            window_end=WINDOW_END,
        )


def test_publish_writes_the_monitoring_receipt(tmp_path):
    path = tmp_path / "receipt.json"
    result = _publisher(_healthy()).publish(_scope(), receipt_path=str(path))
    assert result["success"] is True
    assert path.exists()
    payload = path.read_text(encoding="utf-8")
    assert "TENNIS_MONITORING_RECEIPT_V1" in payload
    assert "ALL_REQUIRED" not in payload  # the receipt is evidence, not an assessment
    assert result["receipt_sha256"]


@pytest.mark.parametrize("wrong", [None, "EXP-OTHER"])
def test_monitoring_requires_exact_experiment_scope(wrong):
    collected = _publisher(_healthy()).collect(_scope(experiment_id=wrong))
    check = next(item for item in collected["checks"]
                 if item["stage"] == "FORECAST_GENERATION")
    assert check["status"] == STATUS_UNVERIFIED
    assert check["detail"] == "SCOPE_EXPERIMENT_DOES_NOT_MATCH_RUN"
    assert collected["success"] is False


def test_rejected_discovery_rows_cannot_be_hidden_by_matching_insert_counts():
    healthy = _healthy()
    healthy._responses["ingest_runs ir"] = (1, 1, 0, 1, 1)
    collected = _publisher(healthy).collect(_scope())
    assert collected["success"] is False
    check = next(c for c in collected["checks"] if c["stage"] == "FIXTURE_DISCOVERY")
    assert check["detail"] == "DISCOVERY_REJECTED_ROWS_REQUIRE_RECONCILIATION"


def _a1_only_fixture():
    conn = _healthy()
    code = "AGENT_1_SURFACE_ELO"
    config_json = '{"agent_code":"AGENT_1_SURFACE_ELO"}'
    frozen = {
        "candidate":"ORIGINAL_AGENT1",
        "selection_policy":"agent1_only_research_v1",
        "eligibility_policy":"atp_challenger_main_draw_30m_v1",
        "model_versions":{code:"v1"},
        "configuration_versions":{code:"c1"},
        "configuration_sha256":{code:hashlib.sha256(config_json.encode()).hexdigest()},
    }
    data = json.dumps(frozen).encode()
    conn._responses["SELECT freeze_bytes, freeze_sha256"] = (data,hashlib.sha256(data).hexdigest())
    conn._responses["SELECT p.agent_code::text, p.model_version"] = [(code,"v1","c1",config_json)]
    return conn

def test_agent1_only_requires_frozen_research_scope():
    with pytest.raises(ValueError, match="explicit experiment"):
        _scope(experiment_id=None, forecast_policy="AGENT1_ONLY_RESEARCH")
    with pytest.raises(ValueError, match="explicit experiment"):
        _scope(prediction_run_id=None, forecast_policy="AGENT1_ONLY_RESEARCH")
    conn = _a1_only_fixture()
    assert _publisher(conn)._forecast(_scope(forecast_policy="AGENT1_ONLY_RESEARCH")).durable
    assert _publisher(conn)._forecast(_scope()).durable

@pytest.mark.parametrize("failure", ["missing_freeze","bad_digest","wrong_config","no_rows","extra_agent"])
def test_agent1_research_monitor_fails_closed(failure):
    conn = _a1_only_fixture()
    marker = "SELECT freeze_bytes, freeze_sha256"
    rows = "SELECT p.agent_code::text, p.model_version"
    if failure == "missing_freeze":
        conn._responses[marker] = None
    elif failure == "bad_digest":
        conn._responses[marker] = (conn._responses[marker][0],"bad")
    elif failure == "wrong_config":
        conn._responses[rows] = [("AGENT_1_SURFACE_ELO","v1","wrong","{}")]
    elif failure == "no_rows":
        conn._responses[rows] = []
    else:
        conn._responses[rows].append(("AGENT_2_HIERARCHICAL_MARKOV","v1","c1","{}"))
    assert not _publisher(conn)._forecast(_scope(forecast_policy="AGENT1_ONLY_RESEARCH")).durable
