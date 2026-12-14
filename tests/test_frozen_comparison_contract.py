"""Contract checks for the frozen comparison, on synthetic data.

Run without the private export so CI can police the arithmetic that the published
tables depend on. The private run uses the same functions and the same checks.
"""
from __future__ import annotations

from decimal import Decimal

import importlib.util
from pathlib import Path

_MODULE = Path(__file__).resolve().parents[1] / "ops" / "validation" / "dec18_frozen_model_comparison_20261214.py"
_spec = importlib.util.spec_from_file_location("dec18_comparison", _MODULE)
comparison = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(comparison)
build = comparison.build
consistency_checks = comparison.consistency_checks
markdown = comparison.markdown


def _vote(side, confidence):
    return {"status": "PREDICTED", "side": side, "confidence": str(confidence)}


def _issue(fixture_id, *, a1=None, a2=None, manager=None, as_of="2026-11-01T00:00:00Z"):
    votes = {"AGENT_3_INTRANSITIVITY": {"status": "ABSTAINED", "reason": "X"}}
    if a1 is not None:
        votes["AGENT_1_SURFACE_ELO"] = _vote(*a1)
    if a2 is not None:
        votes["AGENT_2_HIERARCHICAL_MARKOV"] = _vote(*a2)
    stored = ({"status": "CONSENSUS", "side": manager[0], "confidence": str(manager[1])}
              if manager else {"status": "NO_BET", "side": None, "confidence": None})
    return {"fixture_id": fixture_id, "as_of": as_of, "votes": votes,
            "stored_manager": stored}


def _cohort():
    roster = [
        {"fixture_id": 1, "tour": "ATP_MAIN"},
        {"fixture_id": 2, "tour": "CHALLENGER"},
        {"fixture_id": 3, "tour": "CHALLENGER"},
        {"fixture_id": 4, "tour": "CHALLENGER"},
    ]
    issues = [
        _issue(1, a1=(1, "0.70"), a2=(1, "0.60"), manager=(1, "0.62")),
        _issue(2, a1=(1, "0.55"), a2=(2, "0.65"), manager=(1, "0.58")),
        _issue(3, a1=(1, "0.90"), a2=(1, "0.80")),          # ungraded: no grade row
        _issue(4, a1=(2, "0.55"), a2=(1, "0.70"), manager=(2, "0.56")),
    ]
    grades = [
        {"fixture_id": 1, "status": "COMPLETED", "winner_side": 1},
        {"fixture_id": 2, "status": "COMPLETED", "winner_side": 2},
        {"fixture_id": 4, "status": "WALKOVER", "winner_side": 1},
    ]
    return roster, issues, grades


def test_tour_breakdown_totals_match_the_overall_arm():
    report = build(*_cohort())
    assert consistency_checks(report) == []
    assert sum(t["A1_SURFACE_ELO"]["graded"] for t in report["by_tour"].values()) == \
        report["arms"]["A1_SURFACE_ELO"]["graded"]


def test_completed_and_outcome_bearing_populations_stay_separate():
    report = build(*_cohort())
    assert report["cohort"]["completed_population"] == 2
    assert report["cohort"]["outcome_bearing_population"] == 3
    assert report["arms"]["A1_SURFACE_ELO"]["graded"] == 2
    assert report["alternate_population"]["A1_SURFACE_ELO"]["graded"] == 3
    assert consistency_checks(report) == []


def test_equal_selection_ranks_without_grading_availability():
    """The ungraded fixture with the highest confidence must still be selected."""
    report = build(*_cohort())
    equal = report["equal_selection"]
    # k equals the Manager's issued count (3).
    assert equal["k"] == 3
    assert equal["A1_SURFACE_ELO"]["selected"] == 3
    # fixture 3 has the highest A1 confidence (0.90) and no grade row at all. It is
    # still selected, so selected > graded proves ranking never filtered on
    # grading availability.
    assert equal["A1_SURFACE_ELO"]["graded"] == 2
    assert equal["A1_SURFACE_ELO"]["selected"] > equal["A1_SURFACE_ELO"]["graded"]
    assert equal["A1_SURFACE_ELO"]["ranking_used_grading_availability"] is False


def test_markdown_tables_are_generated_from_the_same_report():
    report = build(*_cohort())
    text = markdown(report)
    assert "| A1 Surface Elo | 4 | 2 |" in text
    assert "Completed population: 2 of 3 grades" in text
    assert "UNVERIFIABLE_MISSING_ORIGINAL_RATINGS" in text


def test_inconsistent_report_is_rejected():
    roster, issues, grades = _cohort()
    report = build(roster, issues, grades)
    report["by_tour"]["CHALLENGER"]["A1_SURFACE_ELO"]["graded"] += 1
    assert consistency_checks(report), "a wrong tour total must be detected"


def test_disputed_fixture_original_record_is_preserved_not_dropped():
    roster, issues, grades = _cohort()
    report = build(roster, issues, grades, disputed_fixture_ids=[2])
    assert consistency_checks(report) == []
    safeguard = report["disputed_fixture_safeguards"]
    assert safeguard["requested_ids"] == ["2"]
    assert safeguard["missing_from_roster"] == []
    preserved = safeguard["preserved"][0]
    assert preserved["fixture_id"] == 2
    assert preserved["issue"]["fixture_id"] == 2
    assert preserved["row"]["fixture_id"] == 2
    missing = build(roster, issues, grades, disputed_fixture_ids=[999])
    assert consistency_checks(missing)


def test_grade_time_cutoff_applies_to_alternate_population_too():
    roster, issues, grades = _cohort()
    for grade in grades:
        grade["known_at"] = "2026-12-13T00:00:00Z"
    report = build(roster, issues, grades, grade_at="2026-12-01T00:00:00Z")
    assert report["cohort"]["completed_population"] == 0
    assert report["cohort"]["outcome_bearing_population"] == 0
    assert report["alternate_population"]["A1_SURFACE_ELO"]["graded"] == 0
    assert consistency_checks(report) == []
