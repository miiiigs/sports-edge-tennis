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


def test_actual_third_slot_and_combined_receipts():
    third_path = Path(__file__).resolve().parents[1] / (
        "docs/research/evidence/dec11_natural_acquisition_attempts_1300_utc.json"
    )
    third = json.loads(third_path.read_text(encoding="utf-8"))
    report = summarize(third)
    assert report["event_count"] == 11
    assert report["attempt_count"] == 4
    assert report["states"] == {"PARSED_RESPONSE_LOGGED": 3, "HTTP_NON_SUCCESS": 1}
    assert [r["ledger_id"] for r in report["attempts"]] == [3270, 3271, 3272, 3273]
    assert [r["parsed_rows"] for r in report["attempts"]] == [219, 2, None, 2]
    assert report["attempts"][2]["http_status"] == 404
    assert report["attempts"][2]["scope"] == {"bookmaker": "1xbet", "tournamentIds": "52830"}
    first = archive()
    assert first["deployment_id"] == third["deployment_id"]
    assert first["deployed_sha"] == third["deployed_sha"]
    combined = dict(first, window_end_utc=third["window_end_utc"],
                    events=first["events"] + third["events"])
    total = summarize(combined)
    assert total["event_count"] == 34
    assert total["attempt_count"] == 12
    assert total["states"] == {"PARSED_RESPONSE_LOGGED": 10, "HTTP_NON_SUCCESS": 2}
    assert [r["ledger_id"] for r in total["attempts"]] == list(range(3262, 3274))
    assert not total["market_available_verified"]
    assert not total["fixture_level_rejection_verified"]
    assert not total["independent_roster_verified"]
    assert not total["independent_archive_verified"]
    assert total["provider_calls"] == 0
