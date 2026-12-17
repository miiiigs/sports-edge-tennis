"""Synthetic tests for fail-closed C48 private forward-cycle preflight."""
from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta

from sports_edge_tennis.live.forward_acceptance_preflight import (
    blocked_template,
    evaluate_preflight,
    synthetic_control_manifest,
)

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


def test_blocked_template_fails_closed_with_explicit_missing_items():
    template = blocked_template(candidate_commit="1" * 40, candidate_tree="2" * 40)
    result = evaluate_preflight(template, now_utc=NOW)
    assert result["ready"] is False
    assert result["live_cycle_authorized"] is False
    assert "MISSING_AUTHORIZATION_REFERENCE_OR_AUTHORIZER" in result["blocked_reasons"]
    assert "MISSING_OR_INVALID_CANDIDATE_ARTIFACT_SHA256" in result["blocked_reasons"]
    assert "INDEPENDENT_RECEIPT_NOT_PLANNED" in result["blocked_reasons"]
    assert "HALT_NOT_CONFIRMED_ACTIVE" not in result["blocked_reasons"]


def test_complete_synthetic_control_passes_but_remains_synthetic_only():
    manifest = synthetic_control_manifest(now_utc=NOW)
    result = evaluate_preflight(manifest, now_utc=NOW)
    assert result["ready"] is True
    assert result["blocked_reasons"] == []
    assert result["synthetic_rehearsal_only"] is True
    assert result["live_cycle_authorized"] is False


def test_ceiling_expiry_budget_halt_and_publication_fail_closed():
    base = synthetic_control_manifest(now_utc=NOW)
    cases = []
    expired = deepcopy(base)
    expired["authorization"]["expires_at_utc"] = (NOW - timedelta(minutes=1)).isoformat()
    cases.append((expired, "AUTHORIZATION_EXPIRED"))
    over_ceiling = deepcopy(base)
    over_ceiling["execution"]["planned_requests"] = 5
    cases.append((over_ceiling, "PLANNED_OR_MAX_ATTEMPTS_EXCEEDS_AUTHORIZED_CEILING"))
    low_budget = deepcopy(base)
    low_budget["budget"] = {"monthly_limit": 1000, "monthly_used": 900, "monthly_reserve": 500}
    cases.append((low_budget, "MONTHLY_BUDGET_RESERVE_INSUFFICIENT"))
    no_halt = deepcopy(base)
    no_halt["publication"]["halt_active"] = False
    cases.append((no_halt, "HALT_NOT_CONFIRMED_ACTIVE"))
    public = deepcopy(base)
    public["publication"]["public_publication_allowed"] = True
    cases.append((public, "PUBLIC_PUBLICATION_MUST_REMAIN_FORBIDDEN"))
    short_lead = deepcopy(base)
    short_lead["fixture"]["scheduled_start_utc"] = (NOW + timedelta(minutes=30)).isoformat()
    cases.append((short_lead, "INSUFFICIENT_90_MINUTE_FIXTURE_LEAD"))
    for manifest, reason in cases:
        result = evaluate_preflight(manifest, now_utc=NOW)
        assert result["ready"] is False
        assert reason in result["blocked_reasons"]


def test_fixture_mismatch_and_new_spend_blocked():
    manifest = synthetic_control_manifest(now_utc=NOW)
    manifest["authorization"]["fixture_id"] = 999
    manifest["authorization"]["new_spend_allowed"] = True
    result = evaluate_preflight(manifest, now_utc=NOW)
    assert "AUTHORIZATION_FIXTURE_MISMATCH" in result["blocked_reasons"]
    assert "NEW_SPEND_NOT_ALLOWED" in result["blocked_reasons"]
