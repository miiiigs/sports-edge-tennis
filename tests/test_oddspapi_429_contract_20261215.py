"""Invented provider responses only: no network or database access."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

import sports_edge_tennis.live.oddspapi as oddspapi
from sports_edge_tennis.live.oddspapi_ledger import OddspapiAttemptCap, OddspapiBudgetExceeded
from sports_edge_tennis.live.transport import TransportError


class Response:
    def __init__(self, status, payload, headers=None):
        self.status_code = status
        self.payload = payload
        self.headers = headers or {}

    def json(self):
        return self.payload


class Ledger:
    def __init__(self, limit=5):
        self.cap = OddspapiAttemptCap(limit)
        self.records = []

    def reserve(self, **kwargs):
        self.cap.take()
        return self.cap.used

    def record(self, identifier, **kwargs):
        self.records.append({'attempt_id': identifier, **kwargs})


def request(monkeypatch, responses, *, limit=5, max_attempts=3):
    ledger, calls, sleeps, receipts = Ledger(limit), [], [], []

    def fake_get(*args, **kwargs):
        calls.append(len(calls) + 1)
        return responses[min(len(calls) - 1, len(responses) - 1)]

    monkeypatch.setattr(oddspapi.requests, 'get', fake_get)
    monkeypatch.setattr(oddspapi.time, 'sleep', sleeps.append)

    def run():
        return oddspapi._get_json(
            'https://offline.invalid/v4/fixtures',
            params={'sportId': 12}, timeout=1, label='fixtures',
            ledger=ledger, max_attempts=max_attempts,
            receipt_clock=lambda: datetime(2026, 12, 15, tzinfo=UTC),
            receipt_sink=receipts.append)

    return run, ledger, calls, sleeps, receipts


@pytest.mark.parametrize('limit', [1, 2, 5])
def test_exhausted_quota_stops_one_attempt_preserves_new_quota_kind(monkeypatch, limit):
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [
        Response(429, {'error': {'code': 'REQUEST_LIMIT_EXCEEDED',
                                 'message': 'Invented exhausted quota'}})], limit=limit)
    with pytest.raises(TransportError) as error:
        run()
    assert error.value.kind == 'REQUEST_LIMIT_EXCEEDED'
    assert error.value.category == 'REQUEST_LIMIT_EXCEEDED'
    from sports_edge_tennis.live.provider_failures import classify_provider_failure
    classified = classify_provider_failure(error.value.kind)
    assert classified.label == 'CLIENT_ERROR' and not classified.failover_eligible
    assert calls == [1] and ledger.cap.used == 1
    assert sleeps == receipts == []
    assert ledger.records == [{'attempt_id': 1, 'success': False,
                               'http_status': 429, 'error_kind': 'REQUEST_LIMIT_EXCEEDED',
                               'retry_sequence': 0}]


@pytest.mark.parametrize('milliseconds', [0, 180, 2500, 5000])
def test_transient_machine_delay_is_honoured_and_each_attempt_accounted(monkeypatch, milliseconds):
    rows = [{'fixtureId': 'INVENTED_FIXTURE', 'bookmakerOdds': {'example': {'markets': {}}}}]
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [
        Response(429, {'error': {'code': 'RATE_LIMITED', 'retryMs': milliseconds}}),
        Response(200, rows)])
    assert run() == rows
    assert calls == [1, 2] and ledger.cap.used == 2
    assert sleeps == [milliseconds / 1000]
    assert len(receipts) == 1
    assert [r['success'] for r in ledger.records] == [False, True]
    assert [r['retry_sequence'] for r in ledger.records] == [0, 1]


@pytest.mark.parametrize('bad_value', [None, True, False, -1, 0.5,
                                     float('nan'), float('inf'), float('-inf'),
                                     '2500', {}, []])
def test_invalid_milliseconds_keep_legacy_fallback(monkeypatch, bad_value):
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [
        Response(429, {'error': {'code': 'RATE_LIMITED', 'retryMs': bad_value}}),
        Response(200, [])])
    assert run() == []
    assert calls == [1, 2] and ledger.cap.used == 2
    assert sleeps == [1.1]


def test_invalid_milliseconds_can_use_existing_readable_delay(monkeypatch):
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [
        Response(429, {'error': {'code': 'RATE_LIMITED', 'retryMs': -100,
                                 'details': 'Please wait 0.7 seconds'}}),
        Response(200, [])])
    assert run() == []
    assert sleeps == [pytest.approx(0.8)]


def test_unknown_429_keeps_old_behavior_even_with_retry_ms(monkeypatch):
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [
        Response(429, {'error': {'code': 'UNRECOGNISED_SYNTHETIC_CODE', 'retryMs': 4000,
                                 'details': 'Please wait 0.5 seconds'}}),
        Response(200, [])])
    assert run() == []
    assert sleeps == [0.6]
    assert calls == [1, 2] and ledger.cap.used == 2


def test_unknown_429_exhaustion_remains_unclassified(monkeypatch):
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [Response(429, {})])
    with pytest.raises(TransportError) as error:
        run()
    assert error.value.kind == 'HTTP_429' and error.value.category is None
    assert calls == [1, 2, 3] and sleeps == [1.1, 1.1]
    assert receipts == []


def test_machine_delay_above_existing_sleep_ceiling_defers_without_retry(monkeypatch):
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [
        Response(429, {'error': {'code': 'RATE_LIMITED', 'retryMs': 5001}})])
    with pytest.raises(TransportError) as error:
        run()
    assert error.value.kind == 'HTTP_429' and error.value.category == 'RATE_LIMITED'
    assert calls == [1] and ledger.cap.used == 1
    assert sleeps == receipts == []
    assert ledger.records[0]['success'] is False


def test_transient_retries_remain_inside_shared_attempt_cap(monkeypatch):
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [
        Response(429, {'error': {'code': 'RATE_LIMITED', 'retryMs': 180}})], limit=2)
    with pytest.raises(OddspapiBudgetExceeded):
        run()
    assert calls == [1, 2] and ledger.cap.used == 2
    assert len(ledger.records) == 2 and not any(r['success'] for r in ledger.records)
    assert receipts == []


def test_exhausted_quota_never_promotes_embedded_quote_rows(monkeypatch):
    payload = {'error': {'code': 'REQUEST_LIMIT_EXCEEDED'},
               'fixtures': [{'fixtureId': 'INVENTED', 'bookmakerOdds': {
                   'example': {'bookmakerIsActive': True, 'suspended': False,
                               'markets': {'121': {'marketActive': True}}}}}]}
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [Response(429, payload)])
    with pytest.raises(TransportError):
        run()
    assert receipts == []
    assert not any(r['success'] for r in ledger.records)


def test_server_error_retry_behavior_is_unchanged(monkeypatch):
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [
        Response(503, {'error': {'code': 'MAINTENANCE'}}), Response(200, [])])
    assert run() == []
    assert calls == [1, 2] and sleeps == [1.0]
    assert [r['success'] for r in ledger.records] == [False, True]


def test_retry_limit_of_one_never_adds_delay_or_call(monkeypatch):
    run, ledger, calls, sleeps, receipts = request(monkeypatch, [
        Response(429, {'error': {'code': 'RATE_LIMITED', 'retryMs': 180}})], max_attempts=1)
    with pytest.raises(TransportError) as error:
        run()
    assert error.value.kind == 'HTTP_429' and error.value.category == 'RATE_LIMITED'
    assert calls == [1] and sleeps == receipts == []
