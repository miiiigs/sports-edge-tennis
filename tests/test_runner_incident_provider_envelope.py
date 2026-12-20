"""Regression coverage for the December 20 production runner incident.

Production cron cycles received HTTP 200 JSON with no ``success`` field and a
one-item ``result`` list containing an object. The transport must continue to
fail closed rather than accepting a nonconforming envelope as fixtures, and the
secret-safe diagnostic must remain bounded while classifying wrapped errors.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

import sports_edge_tennis.live.transport as transport
from sports_edge_tennis.live.transport import TransportError, fetch_api_tennis_fixtures


class _Response:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def _patch_get(monkeypatch, payload):
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return _Response(payload)

    monkeypatch.setattr(transport.requests, "get", fake_get)
    return calls


@pytest.mark.parametrize(
    ("payload", "category"),
    [
        (
            {"result": [{"error": "Invalid APIkey SECRET_KEY_VALUE"}]},
            "AUTH_OR_KEY",
        ),
        (
            {"result": [{"message": "Daily quota exceeded SECRET_KEY_VALUE"}]},
            "QUOTA_OR_RATE",
        ),
        (
            {"result": [{"error": "Unidentified provider response SECRET_KEY_VALUE"}]},
            "UNCLASSIFIED",
        ),
        (
            {"result": [{"unexpected": "SECRET_KEY_VALUE"}]},
            "UNCLASSIFIED",
        ),
    ],
)
def test_runner_incident_envelope_remains_fail_closed_and_secret_safe(
    monkeypatch, payload, category
):
    calls = _patch_get(monkeypatch, payload)
    with pytest.raises(TransportError) as exc_info:
        fetch_api_tennis_fixtures(
            "SECRET_KEY_VALUE",
            date(2026, 12, 20),
            clock=lambda: datetime(2026, 12, 20, 12, 5, 25, tzinfo=timezone.utc),
        )
    error = exc_info.value
    assert error.kind == "PROVIDER_ERROR"
    message = str(error)
    assert f"diagnostic={category}" in message
    assert "envelope=OBJECT success=MISSING result=LIST" in message
    assert "result_length=1 object_items=1 invalid_items=0" in message
    assert "http_status=200" in message
    assert "method=get_fixtures" in message
    assert "date_start=2026-12-20 date_stop=2026-12-20 timezone=UTC" in message
    assert "SECRET_KEY_VALUE" not in message
    assert "SECRET_KEY" not in message
    # One bounded request; no retry/failover inside the fixture transport.
    assert len(calls) == 1


def test_runner_incident_does_not_accept_success_without_explicit_one(monkeypatch):
    payload = {"success": 0, "result": [{"event_key": "12187250"}]}
    _patch_get(monkeypatch, payload)
    with pytest.raises(TransportError) as exc_info:
        fetch_api_tennis_fixtures(
            "SECRET_KEY_VALUE",
            date(2026, 12, 20),
            clock=lambda: datetime(2026, 12, 20, 12, 5, 25, tzinfo=timezone.utc),
        )
    assert exc_info.value.kind == "PROVIDER_ERROR"
    assert "success=INTEGER_0" in str(exc_info.value)
    assert "SECRET_KEY_VALUE" not in str(exc_info.value)
