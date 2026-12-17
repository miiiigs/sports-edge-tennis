"""Synthetic tests for C72 hosted release/restart/rollback preflight."""
from __future__ import annotations

from copy import deepcopy

from sports_edge_tennis.validation.hosted_release_acceptance import (
    evaluate_hosted_acceptance,
    prepared_template,
    synthetic_control_manifest,
)

COMMIT = "1" * 40
TREE = "2" * 40


def test_prepared_template_is_blocked_and_never_authorizes_mutation():
    report = evaluate_hosted_acceptance(prepared_template(
        candidate_commit=COMMIT, candidate_tree=TREE))
    assert report["ready"] is False
    assert report["production_mutation_allowed"] is False
    assert "CANDIDATE_WHEEL_NOT_VERIFIED" in report["blocked_reasons"]
    assert "FRESH_PRODUCTION_READBACK_REQUIRED" in report["blocked_reasons"]
    assert any(item.startswith("INDEPENDENT_CUSTODY_GATE_FAILED")
               for item in report["blocked_reasons"])


def test_complete_synthetic_control_passes_validator_without_mutation_authority():
    report = evaluate_hosted_acceptance(synthetic_control_manifest(
        candidate_commit=COMMIT, candidate_tree=TREE))
    assert report["ready"] is True
    assert report["blocked_reasons"] == []
    assert report["production_mutation_allowed"] is False
    assert report["synthetic_control_only"] is True


def test_gates_fail_closed_on_custody_migration_halt_and_policy():
    base = synthetic_control_manifest(candidate_commit=COMMIT, candidate_tree=TREE)
    cases = []
    no_custody = deepcopy(base)
    no_custody["backup_custody"]["restored_by_second_party"] = False
    cases.append((no_custody, "INDEPENDENT_CUSTODY_GATE_FAILED:restored_by_second_party"))
    bad_order = deepcopy(base)
    bad_order["migration_plan"]["ordered_migrations"] = ["0032_acquisition_pending"]
    cases.append((bad_order, "UNEXPECTED_MIGRATION_PLAN"))
    changed_policy = deepcopy(base)
    changed_policy["authorization"]["production_policy_activation_allowed"] = True
    cases.append((changed_policy, "POLICY_ACTIVATION_NOT_ALLOWED_UNDER_C72"))
    no_halt = deepcopy(base)
    no_halt["production_baseline_readback"]["halt_events"] = 0
    cases.append((no_halt, "PRODUCTION_HALT_BASELINE_NOT_VERIFIED"))
    no_rollback = deepcopy(base)
    no_rollback["rollback"]["criteria"] = []
    cases.append((no_rollback, "ROLLBACK_CRITERIA_MISSING"))
    bad_hash = deepcopy(base)
    bad_hash["candidate"]["wheel_sha256"] = "not-a-hash"
    cases.append((bad_hash, "CANDIDATE_WHEEL_NOT_VERIFIED"))
    for manifest, reason in cases:
        report = evaluate_hosted_acceptance(manifest)
        assert report["ready"] is False
        assert reason in report["blocked_reasons"]


def test_template_rollback_target_is_ff810f04():
    template = prepared_template(candidate_commit=COMMIT, candidate_tree=TREE)
    assert template["rollback"]["target_revision"] == (
        "ff810f04d725fe7c98ddf246c6e847ad29778d84")
    assert template["production_mutation_performed"] is False
