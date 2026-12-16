"""Invented-boundary checks through actual collector, ledger and HTTP transport.

HTTP, database rows and fixture approvals are test doubles. These cases are not
new provider observations, production acceptance or authenticated membership.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

from sports_edge_tennis.live import approved_preissue_collection as collector
from sports_edge_tennis.live import acquisition_pending, oddspapi
from sports_edge_tennis.live.oddspapi_ledger import (
    OddspapiAttemptCap, OddspapiBudgetExceeded, OddspapiLedgerBinding, OddspapiLedgerConfig,
)
from sports_edge_tennis.live.transport import TransportError
from test_oddspapi_ledger import _LedgerConn

NOW = datetime(2026, 12, 15, 14, tzinfo=UTC)


class Response:
    headers = {}
    def __init__(self, status=200, rows=None):
        self.status_code, self.rows = status, [] if rows is None else rows
    def json(self):
        return self.rows


def context(book="pinnacle+30", ids=(303,)):
    return {
        "schema": "APPROVED_PREISSUE_REQUEST_MEMBERS_V1",
        "bookmaker": book, "oddspapi_tournament_ids": list(ids),
        "cohort_sha256": hashlib.sha256(b"invented approved cohort").hexdigest(),
        "collection_cutoff_at_utc": NOW.isoformat(),
        "request_members": [{"match_id": 3, "match_version_id": 2,
                             "oddspapi_fixture_id": "invented-3", "oddspapi_tournament_id": ids[0]}],
    }


def binding(sink, limit=5):
    conn, cap = _LedgerConn(), OddspapiAttemptCap(limit)
    ledger = OddspapiLedgerBinding(conn=conn, config=OddspapiLedgerConfig(),
        request_purpose="QUALIFICATION", classification="SHADOW", correlation_id="invented-report", 
        attempt_cap=cap, trace_sink=sink)
    return ledger, conn, cap


def fetch(ledger, **kwargs):
    return oddspapi.fetch_oddspapi_tennis_odds_by_tournaments(
        "INVENTED_TEST_KEY", tournament_ids=kwargs.pop("tournament_ids", (303,)),
        bookmaker=kwargs.pop("bookmaker", "pinnacle+30"), ledger=ledger,
        clock=lambda: NOW, **kwargs)


def starts(events):
    return [event for event in events if event["stage"] == "REQUEST_START"]


def test_legacy_trace_without_membership_is_unchanged():
    events = []
    ledger, _, _ = binding(events.append)
    ledger.trace_attempt(stage="REQUEST_START", ledger_id=10, endpoint="legacy", retry_sequence=0)
    assert events == [{"correlation_id": "invented-report", "request_purpose": "QUALIFICATION",
                      "stage": "REQUEST_START", "ledger_id": 10, "endpoint": "legacy", "retry_sequence": 0}]


def test_membership_is_frozen_and_emitted_before_http_outcome(monkeypatch):
    events, called = [], []
    ledger, conn, cap = binding(events.append)
    original = context()
    def http(url, **kwargs):
        called.append(kwargs)
        assert url == "https://api.oddspapi.io/v4/odds-by-tournaments"
        assert events[-1]["stage"] == "REQUEST_START"
        assert len(events) == 1
        assert events[-1]["request_membership"]["request_members"][0]["match_id"] == 3
        assert "INVENTED_TEST_KEY" not in json.dumps(events)
        return Response()
    monkeypatch.setattr(oddspapi.requests, "get", http)
    with ledger.request_membership(original):
        original["request_members"][0]["match_id"] = 999
        fetch(ledger, max_attempts=1)
    event = starts(events)[0]
    raw = json.dumps(event["request_membership"], sort_keys=True, separators=(",", ":")).encode()
    assert event["request_membership_sha256"] == hashlib.sha256(raw).hexdigest()
    assert len(called) == conn.inserts == cap.used == 1
    assert ledger._request_membership_json is None
    assert all("request_membership" not in e for e in events if e["stage"] != "REQUEST_START")


@pytest.mark.parametrize("book,ids,endpoint", [
    ("bet365", (303,), "oddspapi tournament odds"),
    ("pinnacle+30", (404,), "oddspapi tournament odds"),
    ("pinnacle+30", (303,), "oddspapi fixtures"),
])
def test_scope_mismatch_cannot_assert_membership_or_change_transport(monkeypatch, book, ids, endpoint):
    events, calls = [], []
    ledger, conn, cap = binding(events.append)
    monkeypatch.setattr(oddspapi.requests, "get", lambda *a, **k: calls.append(k) or Response())
    with ledger.request_membership(context()):
        if endpoint == "oddspapi fixtures":
            oddspapi.fetch_oddspapi_tennis_fixtures("INVENTED", from_at=NOW,
                to_at=NOW+timedelta(days=1), ledger=ledger, clock=lambda: NOW, max_attempts=1)
        else:
            fetch(ledger, bookmaker=book, tournament_ids=ids, max_attempts=1)
    event = starts(events)[0]
    assert "request_membership" not in event
    assert event["request_membership_unavailable_reason"] == "EMITTED_REQUEST_SCOPE_MISMATCH"
    assert len(calls) == conn.inserts == cap.used == 1


def test_physical_retries_have_distinct_ids_and_same_frozen_membership(monkeypatch):
    events, calls = [], []
    ledger, conn, cap = binding(events.append, limit=2)
    def http(*args, **kwargs):
        calls.append(kwargs)
        return Response(503 if len(calls) == 1 else 200)
    monkeypatch.setattr(oddspapi.requests, "get", http)
    monkeypatch.setattr(oddspapi.time, "sleep", lambda seconds: None)
    with ledger.request_membership(context()):
        fetch(ledger, max_attempts=2)
    requests = starts(events)
    assert [r["ledger_id"] for r in requests] == [1001, 1002]
    assert [r["retry_sequence"] for r in requests] == [0, 1]
    assert len({r["request_membership_sha256"] for r in requests}) == 1
    assert conn.inserts == cap.used == len(calls) == 2


def test_exhausted_cap_still_prevents_dispatch_and_clears_context(monkeypatch):
    events = []
    ledger, conn, cap = binding(events.append, limit=0)
    monkeypatch.setattr(oddspapi.requests, "get", lambda *a, **k: pytest.fail("HTTP forbidden"))
    with pytest.raises(OddspapiBudgetExceeded):
        with ledger.request_membership(context()):
            fetch(ledger, max_attempts=1)
    assert cap.used == conn.inserts == 0 and not events
    assert ledger._request_membership_json is None


def test_existing_trace_callback_failure_behavior_is_preserved(monkeypatch):
    def failed_sink(event):
        raise RuntimeError("invented receipt sink failure")
    ledger, conn, cap = binding(failed_sink)
    monkeypatch.setattr(oddspapi.requests, "get", lambda *a, **k: pytest.fail("HTTP forbidden"))
    with pytest.raises(RuntimeError, match="receipt sink failure"):
        with ledger.request_membership(context()):
            fetch(ledger, max_attempts=1)
    # Existing reservation-before-trace behavior remains: one uncertain reserved
    # attempt; no fabricated successful HTTP outcome and no retry is introduced.
    assert cap.used == conn.inserts == 1 and conn.updates == 0
    assert ledger._request_membership_json is None


def test_failed_fetch_does_not_leak_context_into_later_same_scope(monkeypatch):
    events, calls = [], []
    ledger, conn, cap = binding(events.append)
    def http(*a, **k):
        calls.append(k)
        return Response(503 if len(calls) == 1 else 200)
    monkeypatch.setattr(oddspapi.requests, "get", http)
    with pytest.raises(TransportError):
        with ledger.request_membership(context()):
            fetch(ledger, max_attempts=1)
    fetch(ledger, max_attempts=1)
    assert "request_membership" in starts(events)[0]
    assert "request_membership" not in starts(events)[1]
    assert conn.inserts == cap.used == len(calls) == 2


def approved_fixture(mid):
    return collector.ApprovedFixture(mid, mid+100, f"api-{mid}", f"op-{mid}",
        303 if mid == 3 else 404, str(100+2*mid), str(101+2*mid), "DIRECT", NOW+timedelta(hours=3),
        "INVENTED_APPROVAL_REFERENCE")


def provider_row(f):
    return {"fixtureId": f.oddspapi_id, "sportId": 12, "tournamentId": f.tournament_id,
            "participant1Id": f.provider_player_1, "participant2Id": f.provider_player_2,
            "participant1Name": "Invented One", "participant2Name": "Invented Two",
            "startTime": f.scheduled_start.isoformat(), "bookmakerOdds": {}}


class CollectorConn(_LedgerConn):
    autocommit = True
    def execute(self, sql, params=None):
        if "SELECT raw_odds_observation_id" in sql:
            return SimpleNamespace(fetchall=lambda: [(123,)])
        return super().execute(sql, params)


def collector_run(module, monkeypatch, *, recheck=False):
    events, http_calls, phase_calls = [], [], {}
    fixtures = [approved_fixture(3), approved_fixture(4)]
    def phase(conn, f, now):
        phase_calls[f.match_id] = phase_calls.get(f.match_id, 0) + 1
        if recheck and f.match_id == 4 and phase_calls[f.match_id] >= 3:
            return None
        return "ORIGINAL_PREISSUE"
    monkeypatch.setattr(module, "_collection_phase", phase)
    monkeypatch.setattr(module, "new_oddspapi_response_id", lambda **kw: "invented-response")
    monkeypatch.setattr(acquisition_pending, "record_pending", lambda *a, **k: SimpleNamespace(
        state="PENDING", last_reason=k["reason"], evidence_sha256=None,
        match_version_id=k.get("match_version_id")))
    monkeypatch.setattr("time.sleep", lambda *a: None)
    def http(url, **kwargs):
        assert events[-1]["stage"] == "REQUEST_START"
        book = kwargs["params"]["bookmaker"]
        http_calls.append(book)
        if recheck:
            return Response()
        return Response(rows=[] if book == "pinnacle+30" else
                        [provider_row(fixtures[0 if book == "1xbet" else 1])])
    monkeypatch.setattr(oddspapi.requests, "get", http)
    def traced_fetch(key, **kwargs):
        kwargs["ledger"].trace_sink = events.append
        return oddspapi.fetch_oddspapi_tennis_odds_by_tournaments(key, **kwargs)
    conn, cap = CollectorConn(), OddspapiAttemptCap(5)
    report = module.collect_approved_preissue(conn, (3, 4), NOW, fixtures=fixtures,
        api_key="INVENTED_TEST_KEY", authorization_reference="INVENTED_AUTH",
        retention_reference="INVENTED_RETENTION", entitlement_verified=True,
        verified_remaining=1000, ledger_config=OddspapiLedgerConfig(), attempt_cap=cap,
        clock=lambda: NOW, fetch=traced_fetch,
        persist=lambda *a, **k: SimpleNamespace(normalized_inserted=0, normalized_existing=0))
    return report, events, http_calls, cap


def test_actual_collector_membership_precedes_outcomes_and_preserves_report(monkeypatch):
    report, events, calls, cap = collector_run(collector, monkeypatch)
    requests = starts(events)
    assert len(requests) == len(calls) == cap.used == report["provider_calls"] == 3
    assert len({r["request_membership"]["cohort_sha256"] for r in requests}) == 1
    for event in requests:
        ctx = event["request_membership"]
        assert ctx["fixture_id_scope"] == "COLLECTOR_DATABASE_LOCAL"
        assert ctx["ledger_id_scope"] == "EXISTING_REPORT_DATABASE_AND_CORRELATION"
        assert ctx["source_production_fixture_binding"] == "NOT_ASSERTED_JOIN_EXISTING_MANIFEST"
        assert ctx["cohort_match_versions"] == [[3, 103], [4, 104]]
        assert [m["match_id"] for m in ctx["request_members"]] == [3, 4]
        assert all(m["acquisition_phase"] == "ORIGINAL_PREISSUE" for m in ctx["request_members"])
        assert "INVENTED_APPROVAL_REFERENCE" not in json.dumps(event)
        assert all("status" not in m and "price" not in m for m in ctx["request_members"])
    assert report["fixtures"][3]["books"]["1xbet"]["status"] == "STORED_UNQUALIFIED"
    assert report["fixtures"][3]["books"]["bet365"]["status"] == "REQUESTED_BOOK_ABSENT"
    assert report["fixtures"][4]["books"]["1xbet"]["status"] == "REQUESTED_BOOK_ABSENT"
    assert report["fixtures"][4]["books"]["bet365"]["status"] == "STORED_UNQUALIFIED"
    assert report["qualified"] == 0
    reviewed_root = os.environ.get("MEMBERSHIP_REVIEWED_SOURCE_ROOT")
    source = (
        Path(reviewed_root)
        / "src/sports_edge_tennis/live/approved_preissue_collection.py"
        if reviewed_root
        else Path(__file__).with_name("fixtures")
        / "reviewed_pre_membership_approved_preissue_collection.py"
    )
    spec = importlib.util.spec_from_file_location("unchanged_approved_collector", source)
    baseline = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = baseline
    spec.loader.exec_module(baseline)
    old_report, old_events, old_calls, old_cap = collector_run(baseline, monkeypatch)
    assert report == old_report
    assert calls == old_calls and cap.used == old_cap.used
    stripped = [{k: v for k, v in e.items() if not k.startswith("request_membership")} for e in events]
    # Wall-clock REQUEST_START/PARSE_ACCEPTED differs between sequential runs;
    # compare their structure and every other retained field.
    assert [{k:v for k,v in e.items() if k != "at"} for e in stripped] == [
        {k:v for k,v in e.items() if k != "at"} for e in old_events]


def test_membership_uses_actual_rechecked_batch_members(monkeypatch):
    report, events, calls, cap = collector_run(collector, monkeypatch, recheck=True)
    requests = starts(events)
    assert [[m["match_id"] for m in e["request_membership"]["request_members"]]
            for e in requests] == [[3, 4], [3], [3]]
    assert all(e["request_membership"]["cohort_match_versions"] == [[3, 103], [4, 104]] for e in requests)
    # A member can expire while its original chunk still contains that tournament.
    # Match the actual requested chunk, not only the remaining members' tour set.
    assert all(e["request_membership"]["oddspapi_tournament_ids"] == [303, 404] for e in requests)
    assert set(report["fixtures"][4]["books"]) == {"pinnacle+30"}
    assert len(calls) == cap.used == 3
