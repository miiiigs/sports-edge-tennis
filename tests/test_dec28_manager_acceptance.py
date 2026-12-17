"""Synthetic tests for frozen Manager scientific acceptance and protocol."""
from __future__ import annotations

from datetime import UTC, datetime

from sports_edge_tennis.validation.manager_acceptance import (
    build_frozen_manifest,
    candidate_config_payload,
    cv_multiplicity_summary,
    exact_config_problems,
    independent_population_protocol_status,
    verify_frozen_manifest,
)
from sports_edge_tennis.validation.manager_prospective_protocol import (
    build_protocol,
    verify_protocol,
)

HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64
COMMIT = "1" * 40
TREE = "2" * 40


def test_exact_config_matches_frozen_values():
    assert exact_config_problems() == []
    payload = candidate_config_payload()
    assert payload["coefficients"] == [0.7859524435561616, 0.3828800022542088]
    assert payload["floor"] == "0.636272"
    assert payload["ridge_l2"] == 1.0
    assert payload["probability_quantum"] == "0.000001"


def test_frozen_manifest_roundtrip_and_tamper_detection():
    manifest = build_frozen_manifest(
        source_commit=COMMIT,
        source_file_hashes={"src/manager.py": HASH_A},
        data_hashes={"roster.jsonl": HASH_A, "issues.jsonl": HASH_B, "grades.jsonl": HASH_C},
        protocol={"split": "earlier_only"},
        created_at_utc="2026-12-28T00:00:00Z",
    )
    assert verify_frozen_manifest(manifest) == []
    tampered = dict(manifest)
    tampered["activation_eligible"] = True
    assert any("activation eligible" in problem for problem in verify_frozen_manifest(tampered))
    tampered2 = dict(manifest)
    tampered2["candidate_config"] = {**manifest["candidate_config"], "floor": "0.5"}
    assert any("candidate_config" in problem for problem in verify_frozen_manifest(tampered2))


def test_cv_multiplicity_counts_all_folds_and_keeps_frozen_row():
    leaderboard = [
        {"family": "a1_a2_diff", "ridge_l2": 0.01, "cv_accuracy": 0.731,
         "cv_coverage": 0.41, "cv_correct": 136, "cv_graded": 186},
        {"family": "a1_a2_diff", "ridge_l2": 1.0, "cv_accuracy": 0.724,
         "cv_coverage": 0.408, "cv_correct": 134, "cv_graded": 185},
    ]
    summary = cv_multiplicity_summary(
        families=["a1", "a2", "a1_a2_diff"], ridge_grid=[0.01, 0.1, 1.0],
        folds=4, leaderboard=leaderboard, frozen_family="a1_a2_diff", frozen_l2=1.0)
    assert summary["grid_configurations_evaluated"] == 9
    assert summary["model_fits_on_development_only"] == 36
    assert summary["frozen_cv_row"]["ridge_l2"] == 1.0
    assert summary["best_cv_leaderboard_row"]["ridge_l2"] == 0.01
    assert summary["later_block_used_for_selection"] is False


def test_prospective_protocol_prepared_unactivated_and_verifies():
    protocol = build_protocol(
        source_commit=COMMIT, source_tree=TREE, freeze_manifest_sha256=HASH_A,
        boundary_utc="2027-01-04T00:00:00Z",
        created_at_utc="2026-12-17T16:00:00Z",
        data_provenance_hashes={"roster.jsonl": HASH_A, "issues.jsonl": HASH_B,
                                "grades.jsonl": HASH_C})
    assert verify_protocol(protocol) == []
    assert protocol["status"] == "PREPARED_NOT_ACTIVATED"
    assert protocol["activated"] is False
    assert protocol["activation_eligible"] is False
    assert protocol["candidate_rules"]["no_refit"] is True
    tampered = dict(protocol)
    tampered["activated"] = True
    assert any("activation" in problem or "sha256" in problem
               for problem in verify_protocol(tampered))
    try:
        build_protocol(
            source_commit=COMMIT, source_tree=TREE, freeze_manifest_sha256=HASH_A,
            boundary_utc="2026-12-17T15:00:00Z",
            created_at_utc="2026-12-17T16:00:00Z",
            data_provenance_hashes={"roster.jsonl": HASH_A, "issues.jsonl": HASH_B,
                                    "grades.jsonl": HASH_C})
    except ValueError:
        pass
    else:
        raise AssertionError("past boundary must fail closed")


def test_independent_population_status_does_not_overclaim():
    status = independent_population_protocol_status(
        searched_sources=["p06", "snapshot"], independent_populations_found=0,
        out_of_time_operational_cohort_used=True)
    assert status["genuinely_independent_authorized_populations_found"] == 0
    assert status["prospective_protocol_activated"] is False
    assert status["version_bound_prospective_protocol_required"] is True
    assert status["out_of_time_operational_cohort_evaluated"] is True
