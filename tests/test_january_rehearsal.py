"""January rehearsal: all operational scenarios are accounted for."""
from __future__ import annotations

from datetime import timedelta
import json

import pytest

from sports_edge_tennis.validation.january_rehearsal import (
    BLOCKED,
    FAIL,
    PASS,
    LEAD,
    ScenarioResult,
    _eligibility,
    _fixture,
    _summarize_scenarios,
    main,
    run_january_rehearsal,
)
from sports_edge_tennis.validation.january_scope import load_scope


def test_rehearsal_covers_all_required_scenarios():
    payload = run_january_rehearsal()
    names = {item["scenario"] for item in payload["scenarios"]}
    required = {
        "FIRST_ELIGIBLE_ATP_FIXTURE",
        "FIRST_ELIGIBLE_CHALLENGER_FIXTURE",
        "AUSTRALIAN_OPEN_BO5_MAIN_DRAW",
        "AUSTRALIAN_OPEN_QUALIFYING_BO3_CLASSIFICATION",
        "WITHDRAWAL_AND_REPLACEMENT",
        "LUCKY_LOSER_REQUIRES_DRAW_DIFF",
        "RESCHEDULED_START_PRESERVES_BOTH_CLOCKS",
        "PROVIDER_FAILURE_NOT_EMPTY_SLATE",
        "MISSING_FIXTURE_REMAINS_IN_DENOMINATOR",
        "ARCHIVE_UNAVAILABLE_FAILS_RECEIPT",
        "SETTLEMENT_CORRECTION_APPEND_ONLY",
        "SCHEDULER_NON_EXECUTION",
        "NO_UNIVERSAL_JANUARY_PENALTY",
    }
    assert required <= names
    assert payload["provider_calls"] == 0
    assert payload["database_writes"] == 0
    assert payload["production_activation"] is False


def test_main_draw_and_qualifying_formats_are_not_conflated():
    payload = run_january_rehearsal()
    by_name = {item["scenario"]: item for item in payload["scenarios"]}
    main = by_name["AUSTRALIAN_OPEN_BO5_MAIN_DRAW"]["evidence"]
    qualifying = by_name[
        "AUSTRALIAN_OPEN_QUALIFYING_BO3_CLASSIFICATION"
    ]["evidence"]
    assert main["format_matches_scope"] is True
    assert main["forecast_enabled"] is True
    assert qualifying["format_matches_scope"] is True
    assert qualifying["forecast_enabled"] is False
    assert qualifying["target_eligible"] is False


def test_lucky_loser_is_blocked_not_assumed():
    payload = run_january_rehearsal()
    lucky = next(
        item
        for item in payload["scenarios"]
        if item["scenario"] == "LUCKY_LOSER_REQUIRES_DRAW_DIFF"
    )
    assert lucky["status"] == BLOCKED
    assert lucky["evidence"]["draw_diff_implemented"] is False


def test_unknowns_are_preserved_and_not_invented():
    payload = run_january_rehearsal()
    assert payload["preserved_unknowns"]["ao_2027_edition_rulebook"] == (
        "NOT_LOCATED"
    )
    assert payload["preserved_unknowns"]["entries_published"] is False
    assert payload["preserved_unknowns"]["draws_published"] is False
    assert payload["preserved_unknowns"]["qualifying_exact_first_match"] == (
        "UNKNOWN_PENDING_OFFICIAL_ORDER_OF_PLAY"
    )


def test_no_january_or_inactivity_penalty():
    payload = run_january_rehearsal()
    penalty = next(
        item
        for item in payload["scenarios"]
        if item["scenario"] == "NO_UNIVERSAL_JANUARY_PENALTY"
    )
    assert penalty["status"] == PASS
    assert penalty["evidence"]["forecast_adjustment"] == 0.0
    assert penalty["evidence"]["january_universal_penalty_applied"] is False
    assert payload["no_universal_january_or_inactivity_penalty"] is True


def test_rehearsal_blocker_is_not_success():
    payload = run_january_rehearsal()
    assert payload["status"] == BLOCKED
    assert payload["all_passed"] is False
    assert (payload["passed_count"], payload["blocked_count"], payload["failed_count"]) == (12, 1, 0)
    assert payload["commercial_acceptance_verified"] is False
    assert len(payload["contract_only_scenarios"]) == 4


@pytest.mark.parametrize("statuses,expected", [
    ([PASS], PASS), ([PASS, BLOCKED], BLOCKED),
    ([PASS, BLOCKED, FAIL], FAIL), (["UNKNOWN"], FAIL), ([], FAIL),
])
def test_rehearsal_aggregate_is_fail_closed(statuses, expected):
    summary = _summarize_scenarios([
        ScenarioResult(str(index), status, "test")
        for index, status in enumerate(statuses)
    ])
    assert summary["status"] == expected
    assert summary["all_passed"] is (expected == PASS)
    assert sum(summary[key] for key in ("passed_count", "blocked_count", "failed_count")) == len(statuses)


def test_cli_blocked_exit_and_new_evidence_only(tmp_path, capsys):
    assert main([]) == 2
    assert json.loads(capsys.readouterr().out)["all_passed"] is False
    path = tmp_path / "new.json"
    assert main(["--out-json", str(path)]) == 2
    original = path.read_bytes()
    assert json.loads(original)["status"] == BLOCKED
    with pytest.raises(FileExistsError):
        main(["--out-json", str(path)])
    assert path.read_bytes() == original


@pytest.mark.parametrize("overrides", [
    {"best_of_sets": 5}, {"best_of_verified": False},
    {"tournament_scope": "CHALLENGER"}, {"draw_stage": "QUALIFYING"},
    {"qualifying_flag": True}, {"round_code": "Q1"},
    {"current_participants": (103, 102)}, {"current_participants": (102, 101)},
    {"player_1_id": 103},
    {"player_1_id": 101, "player_2_id": 101,
     "original_participants": (101, 101), "current_participants": (101, 101)},
    {"status": "WITHDRAWN"}, {"status": "POSTPONED"}, {"status": "CANCELLED"},
])
def test_unsafe_fixture_never_becomes_rehearsal_target(overrides):
    fixture = _fixture(**overrides)
    assert not _eligibility(fixture, load_scope(), fixture.original_start - LEAD)["target_eligible"]


@pytest.mark.parametrize("shift", [-3, 0, 3])
def test_original_or_earlier_revised_cutoff_is_retained(shift):
    initial = _fixture()
    revised_start = initial.original_start + timedelta(hours=shift)
    fixture = _fixture(scheduled_start=revised_start, revised_start=revised_start)
    cutoff = min(initial.original_start, revised_start) - LEAD
    spec = load_scope()
    assert _eligibility(fixture, spec, cutoff)["target_eligible"]
    assert not _eligibility(fixture, spec, cutoff + timedelta(seconds=1))["target_eligible"]


def test_earlier_actual_start_tightens_cutoff():
    initial = _fixture()
    fixture = _fixture(actual_start=initial.original_start - timedelta(hours=1))
    assert not _eligibility(fixture, load_scope(), initial.original_start - LEAD)["target_eligible"]


def test_naive_rehearsal_clock_is_rejected():
    fixture = _fixture()
    with pytest.raises(ValueError, match="timezone-aware"):
        _eligibility(fixture, load_scope(), fixture.original_start.replace(tzinfo=None))
