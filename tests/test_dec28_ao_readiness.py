"""Tests for the December 28 AO local readiness audit."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/validation"))

import dec28_ao_readiness_audit as audit  # noqa: E402


def test_ao_local_readiness_checks_pass_and_preserve_unknowns():
    report = audit.analyze()
    assert report["checks"] == []
    assert report["first_eligible_date"] == "2027-01-04"
    assert report["capabilities"]["local_rehearsal"]["all_passed"] is True
    assert report["fixture_lifecycle"]["rescheduled_classification"] == "RESCHEDULED"
    assert report["fixture_lifecycle"]["original_start_retained"] is True
    assert report["draw_diff"]["actual_2027_draw_verified"] is False
    assert report["draw_diff"]["can_promote"] is False
    assert report["settlement_checks"]["retired"] == "VOID"
    assert report["capabilities"]["no_universal_january_penalty"]["pass"] is True
    outstanding = report["outstanding_external_requirements"]
    assert "ao_2027_edition_rulebook" in outstanding
    assert "api_tennis_get_draw_entitlement" in outstanding
    assert "entry_lists_and_draws" in outstanding
    assert report["boundaries"]["no_provider_calls"] is True
