"""Replay the actual redacted two-slot receipt archive and negative cases."""
import copy
import json
from pathlib import Path

import pytest

from sports_edge_tennis.validation.acquisition_attempt_log_receipts import summarize


def archive():
    path = Path(__file__).resolve().parents[1] / (
        "docs/research/evidence/dec11_natural_acquisition_attempts_1100_1200_utc.json"
    )
    return json.loads(path.read_text(encoding="utf-8"))


def test_actual_two_slot_receipts():
    report = summarize(archive())
    assert report["event_count"] == 23
    assert report["attempt_count"] == 8
    assert report["states"] == {"PARSED_RESPONSE_LOGGED": 7, "HTTP_NON_SUCCESS": 1}
    rejection = next(r for r in report["attempts"] if r["ledger_id"] == 3268)
    assert rejection["http_status"] == 404
    assert rejection["scope"] == {"bookmaker": "1xbet", "tournamentIds": "52830"}
    assert rejection["parsed_rows"] is None
    assert report["provider_calls"] == 0
    assert not report["fixture_level_rejection_verified"]
    assert not report["market_available_verified"]


@pytest.mark.parametrize(("removed", "expected"), [
    ("REQUEST_START", "MISSING_REQUEST_START"),
    ("HTTP_RECEIPT", "PARSE_WITHOUT_HTTP"),
    ("PARSE_ACCEPTED", "MISSING_PARSE_ACCEPTANCE"),
])
def test_missing_stage_never_becomes_success(removed, expected):
    data = archive()
    data["events"] = [r for r in data["events"] if not (
        r["ledger_id"] == 3262 and r["stage"] == removed
    )]
    assert summarize(data)["attempts"][0]["state"] == expected


def test_duplicate_receipt_is_conflict():
    data = archive()
    data["events"].append(copy.deepcopy(data["events"][1]))
    assert summarize(data)["attempts"][0]["state"] == "CONFLICTING_ATTEMPT_STAGES"


def test_reordered_clocks_are_invalid():
    data = archive()
    data["events"][1]["at"] = "2026-12-11T11:00:01Z"
    assert summarize(data)["attempts"][0]["state"] == "INVALID_STAGE_ORDER"


def test_non_success_http_cannot_have_accepted_parse():
    data = archive()
    data["events"][1]["http_status"] = 404
    assert summarize(data)["attempts"][0]["state"] == "CONFLICTING_HTTP_PARSE"
