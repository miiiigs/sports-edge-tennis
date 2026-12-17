"""Frozen scientific acceptance helpers for the research Manager candidate.

Research-only utilities.  They bind the exact frozen candidate configuration,
source/data provenance and evaluation protocol; they never promote the
candidate, change production Manager policy or activate a prospective study.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any, Mapping, Sequence

from sports_edge_tennis.validation.manager_research_candidate import (
    FROZEN_CONFIG,
    RIDGE_L2,
    VERSION,
)

FROZEN_VERSION = "MANAGER_RESEARCH_ACCEPTANCE_V1"
FROZEN_COEFFICIENTS = (0.7859524435561616, 0.3828800022542088)
FROZEN_FLOOR = "0.636272"
FROZEN_QUANTUM = "0.000001"
FROZEN_FEATURES = ("logit_a1", "a2_active_logit_a2_minus_a1")
DEVELOPMENT_SPLIT_UTC = "2026-11-14T00:00:00+00:00"
THRESHOLD_RULE = "MAX_EARLIER_ACCURACY_SUBJECT_TO_40_50_COVERAGE"


def canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_json(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def candidate_config_payload() -> dict[str, Any]:
    return {
        "version": FROZEN_CONFIG.version,
        "feature_names": list(FROZEN_CONFIG.feature_names),
        "coefficients": list(FROZEN_CONFIG.coefficients),
        "floor": str(FROZEN_CONFIG.floor),
        "ridge_l2": FROZEN_CONFIG.ridge_l2,
        "development_split_utc": FROZEN_CONFIG.development_split_utc,
        "threshold_rule": FROZEN_CONFIG.threshold_rule,
        "probability_quantum": FROZEN_CONFIG.probability_quantum,
    }


def exact_config_problems() -> list[str]:
    """Fail-closed verification that the code config equals the frozen values."""
    problems: list[str] = []
    if FROZEN_CONFIG.version != VERSION:
        problems.append("candidate version mismatch")
    if tuple(FROZEN_CONFIG.feature_names) != FROZEN_FEATURES:
        problems.append("feature names differ from frozen contract")
    if tuple(FROZEN_CONFIG.coefficients) != FROZEN_COEFFICIENTS:
        problems.append("coefficients differ from frozen values")
    if Decimal(FROZEN_CONFIG.floor) != Decimal(FROZEN_FLOOR):
        problems.append("selection floor differs from frozen value")
    if FROZEN_CONFIG.ridge_l2 != RIDGE_L2 or FROZEN_CONFIG.ridge_l2 != 1.0:
        problems.append("ridge L2 differs from frozen value 1.0")
    if FROZEN_CONFIG.probability_quantum != FROZEN_QUANTUM:
        problems.append("probability quantum differs from frozen value")
    if FROZEN_CONFIG.development_split_utc != DEVELOPMENT_SPLIT_UTC:
        problems.append("development split differs from frozen value")
    if FROZEN_CONFIG.threshold_rule != THRESHOLD_RULE:
        problems.append("threshold rule differs from frozen value")
    return problems


def build_frozen_manifest(
    *,
    source_commit: str,
    source_file_hashes: Mapping[str, str],
    data_hashes: Mapping[str, str],
    protocol: Mapping[str, Any],
    created_at_utc: str,
) -> dict[str, Any]:
    """Create a deterministic freeze manifest for the exact research candidate."""
    problems = exact_config_problems()
    if problems:
        raise ValueError("frozen config invalid: " + "; ".join(problems))
    if not source_commit or len(source_commit) != 40:
        raise ValueError("40-character source commit required")
    manifest: dict[str, Any] = {
        "schema": FROZEN_VERSION,
        "status": "FROZEN_RESEARCH_CANDIDATE_NOT_PROMOTED",
        "created_at_utc": created_at_utc,
        "source_commit": source_commit,
        "candidate_config": candidate_config_payload(),
        "source_file_hashes": dict(sorted(source_file_hashes.items())),
        "data_hashes": dict(sorted(data_hashes.items())),
        "evaluation_protocol": dict(protocol),
        "production_policy_changed": False,
        "activation_eligible": False,
        "independent_validation_available": False,
        "notes": [
            "Configuration is frozen; later blocks are previously inspected historical development, not independent validation.",
            "No retraining or threshold selection may use any post-split outcome.",
            "Promotion requires a separate prospective, version-bound, externally attested acceptance.",
        ],
    }
    manifest["manifest_sha256"] = sha256_json(manifest)
    return manifest


def verify_frozen_manifest(manifest: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    if manifest.get("schema") != FROZEN_VERSION:
        return ["unsupported frozen manifest schema"]
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    if manifest.get("manifest_sha256") != sha256_json(body):
        problems.append("manifest_sha256 mismatch")
    problems.extend(exact_config_problems())
    if manifest.get("candidate_config") != candidate_config_payload():
        problems.append("manifest candidate_config differs from frozen code config")
    if manifest.get("status") != "FROZEN_RESEARCH_CANDIDATE_NOT_PROMOTED":
        problems.append("manifest status must remain research-only")
    if manifest.get("production_policy_changed") is not False:
        problems.append("manifest must not claim production policy change")
    if manifest.get("activation_eligible") is not False:
        problems.append("manifest must not be activation eligible")
    if manifest.get("independent_validation_available") is not False:
        problems.append("manifest must not claim independent validation")
    hashes = manifest.get("data_hashes")
    if not isinstance(hashes, Mapping) or not hashes:
        problems.append("data hashes required")
    else:
        for key, value in hashes.items():
            if not isinstance(value, str) or len(value) != 64:
                problems.append(f"invalid data hash for {key}")
    source_hashes = manifest.get("source_file_hashes")
    if not isinstance(source_hashes, Mapping) or not source_hashes:
        problems.append("source file hashes required")
    return problems


def cv_multiplicity_summary(
    *,
    families: Sequence[str],
    ridge_grid: Sequence[float],
    folds: int,
    leaderboard: Sequence[Mapping[str, Any]],
    frozen_family: str,
    frozen_l2: float,
) -> dict[str, Any]:
    """Summarize repeated selection work exposed by the earlier-block CV."""
    if folds < 2 or not families or not ridge_grid:
        raise ValueError("families, ridge grid and at least two folds required")
    rows = [dict(row) for row in leaderboard]
    if not rows:
        raise ValueError("non-empty chronological CV leaderboard required")
    frozen_row = next((row for row in rows
                       if row.get("family") == frozen_family
                       and row.get("ridge_l2") == frozen_l2), None)
    if frozen_row is None:
        raise ValueError("frozen candidate row absent from leaderboard")
    best = max(rows, key=lambda row: (
        row.get("cv_accuracy") or 0.0, row.get("cv_coverage") or 0.0))
    return {
        "families_evaluated": len(families),
        "ridge_values_evaluated": len(ridge_grid),
        "grid_configurations_evaluated": len(families) * len(ridge_grid),
        "chronological_folds": folds,
        "model_fits_on_development_only": len(families) * len(ridge_grid) * folds,
        "threshold_selection_performed_within_each_training_fold": True,
        "later_block_used_for_selection": False,
        "best_cv_leaderboard_row": {
            "family": best.get("family"),
            "ridge_l2": best.get("ridge_l2"),
            "cv_accuracy": best.get("cv_accuracy"),
            "cv_coverage": best.get("cv_coverage"),
            "cv_correct": best.get("cv_correct"),
            "cv_graded": best.get("cv_graded"),
        },
        "frozen_cv_row": {
            "family": frozen_row.get("family"),
            "ridge_l2": frozen_row.get("ridge_l2"),
            "cv_accuracy": frozen_row.get("cv_accuracy"),
            "cv_coverage": frozen_row.get("cv_coverage"),
            "cv_correct": frozen_row.get("cv_correct"),
            "cv_graded": frozen_row.get("cv_graded"),
        },
        "frozen_minus_best_cv_accuracy": (
            frozen_row["cv_accuracy"] - best["cv_accuracy"]
            if frozen_row.get("cv_accuracy") is not None
            and best.get("cv_accuracy") is not None else None),
        "multiplicity_note": (
            "The full earlier-block grid was inspected; selecting the nominal "
            "leaderboard maximum post hoc would carry winner's-curse risk. The "
            "predeclared moderate-ridge candidate is retained unchanged and this "
            "entire historical grid remains acknowledged as inspected research."),
    }


def independent_population_protocol_status(
    *,
    searched_sources: Sequence[str],
    independent_populations_found: int,
    out_of_time_operational_cohort_used: bool,
) -> dict[str, Any]:
    """Record independent-population search status without overstating findings."""
    return {
        "searched_sources": list(searched_sources),
        "genuinely_independent_authorized_populations_found": int(independent_populations_found),
        "p06_earlier_block_used_for_fit": True,
        "p06_later_block_previously_inspected_not_independent": True,
        "out_of_time_operational_cohort_evaluated": bool(out_of_time_operational_cohort_used),
        "out_of_time_cohort_note": (
            "The 67-fixture 2026-12-01 operational roster was not used to fit or "
            "select the candidate, but it was previously inspected for operational "
            "conversion accounting and is small; it is supportive out-of-time "
            "evidence only, not independent prospective validation."),
        "version_bound_prospective_protocol_required": True,
        "prospective_protocol_activated": False,
    }


__all__ = [
    "DEVELOPMENT_SPLIT_UTC",
    "FROZEN_COEFFICIENTS",
    "FROZEN_FEATURES",
    "FROZEN_FLOOR",
    "FROZEN_QUANTUM",
    "FROZEN_VERSION",
    "THRESHOLD_RULE",
    "build_frozen_manifest",
    "candidate_config_payload",
    "canonical_json",
    "cv_multiplicity_summary",
    "exact_config_problems",
    "independent_population_protocol_status",
    "sha256_json",
    "verify_frozen_manifest",
]
