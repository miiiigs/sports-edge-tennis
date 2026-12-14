"""Frozen protocol preparation for a 28-day prospective model comparison.

This module prepares the immutable reporting specification only. It does not
run a model, connect to a database, read outcomes, change a Manager policy,
change a threshold, or create prospective evidence. The definitions reuse the
existing frozen prospective policy registry and the existing Manager C
28-day evaluation / 7-day settlement window contract.

The generated specification is explicitly not externally attested and not
activation-eligible. Before a future boundary it can be handed, with its
SHA-256 digest, to an independent custodian for external timestamping.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sports_edge_tennis.validation.manager_c_original_source import VALIDATION_END
from sports_edge_tennis.validation.prospective_policy_registry import (
    CHECKPOINTS,
    MANAGER_RULE,
    MIN_CALENDAR_DAYS,
    MIN_FIRST_ISSUED_SETTLED,
    POLICIES,
)
from sports_edge_tennis.validation.prospective_reporting_v2 import (
    REPORTING_CHECKPOINTS,
    VERSION as REPORTING_VERSION,
)

VERSION = "PROSPECTIVE_28_DAY_COMPARISON_SPEC_V2"
ARCHIVAL_PROTOCOL_VERSION = "ARCHIVAL_PROSPECTIVE_POLICY_REGISTRY_A_D_V1"
ORIGINAL_FORECAST_PROTOCOL_VERSION = "BRIAN_ORIGINAL_FORECAST_PROTOCOL_V1"
ORIGINAL_FORECAST_A1_THRESHOLD = "0.692287"
ORIGINAL_FORECAST_FALLBACK_THRESHOLD = "0.6478905"
ORIGINAL_FORECAST_PRIMARY_COMPARISON = (
    "fallback_vs_exact_snapshot_overall_elo_paired_brier"
)
ORIGINAL_FORECAST_COVERAGE_REQUIREMENT = "fallback_coverage_at_least_a1_coverage"
WINDOW_DAYS = 28
SETTLEMENT_GRACE_DAYS = 7
BASIS_NOTE = (
    "Prepared specification only. No model run, database read, outcome access, "
    "threshold change, Manager change, activation or publication occurs here. "
    "External timestamping and the authorised read-only manifest remain prerequisites."
)


def _utc(value: datetime | str, name: str) -> datetime:
    if isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            value = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise ValueError(f"{name} must be an ISO-8601 timestamp") from exc
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def build_spec(
    *,
    boundary_utc: datetime | str,
    source_commit: str,
    created_at: datetime | str,
) -> dict[str, Any]:
    """Return a deterministic, unfrozen-until-attested 28-day protocol spec."""
    if not isinstance(source_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise ValueError("source_commit must be a lowercase 40-character Git SHA")
    prepared = _utc(created_at, "created_at")
    boundary = _utc(boundary_utc, "boundary_utc")
    if boundary <= prepared:
        raise ValueError("freeze boundary must be in the future")
    if boundary < _utc(VALIDATION_END, "validation end"):
        raise ValueError("freeze boundary precedes the previous validation horizon")

    arms = [
        {
            "arm": key,
            "experiment_id": policy.experiment_id,
            "selection_policy": policy.selection_policy,
            "threshold": policy.threshold,
        }
        for key, policy in POLICIES.items()
    ]
    archival_protocol = {
        "version": ARCHIVAL_PROTOCOL_VERSION,
        "purpose": (
            "Existing immutable archival prospective policy registry A-D with "
            "its already-registered thresholds; kept separate from Brian's "
            "original-forecast protocol."
        ),
        "arms": arms,
        "manager_rule": MANAGER_RULE,
        "thresholds": {key: POLICIES[key].threshold for key in ("B", "C", "D")},
    }
    original_forecast_protocol = {
        "version": ORIGINAL_FORECAST_PROTOCOL_VERSION,
        "purpose": (
            "Brian's agreed separate original-forecast protocol; it does not "
            "replace or alias the archival policy registry thresholds."
        ),
        "a1_threshold": ORIGINAL_FORECAST_A1_THRESHOLD,
        "fallback_threshold": ORIGINAL_FORECAST_FALLBACK_THRESHOLD,
        "primary_paired_comparison": ORIGINAL_FORECAST_PRIMARY_COMPARISON,
        "coverage_requirement": ORIGINAL_FORECAST_COVERAGE_REQUIREMENT,
        "uses_archival_policy_registry_thresholds": False,
        "requires_exact_snapshot_overall_elo_comparator": True,
        "paired_brier_primary": True,
        "coverage_must_be_at_least_a1": True,
    }
    spec: dict[str, Any] = {
        "version": VERSION,
        "status": "PREPARED_NOT_ACTIVATED",
        "basis_note": BASIS_NOTE,
        "source_commit": source_commit,
        "prepared_at_utc": _iso(prepared),
        "freeze_boundary_utc": _iso(boundary),
        "evaluation_end_utc": _iso(boundary + timedelta(days=WINDOW_DAYS)),
        "settlement_as_of_utc": _iso(
            boundary + timedelta(days=WINDOW_DAYS + SETTLEMENT_GRACE_DAYS)
        ),
        "window_days": WINDOW_DAYS,
        "settlement_grace_days": SETTLEMENT_GRACE_DAYS,
        "population_definition": {
            "first_issued_only": True,
            "issued_at_not_before_freeze_boundary": True,
            "scheduled_start_window": "[freeze_boundary_utc, evaluation_end_utc)",
            "exclude_experiments_and_nonproduction_runs": True,
            "main_draw_verified_required": True,
            "missing_and_abstained_remain_in_denominator": True,
            "late_or_unknown_timing_retained_as_unresolved": True,
            "grade_rule": "safely observed COMPLETED / VOID / PENDING at settlement_as_of_utc",
            "settlement_source": "canonical persisted result observations only",
        },
        "arms": arms,
        "manager_rule": MANAGER_RULE,
        "protocols": {
            "archival_prospective_policy_registry": archival_protocol,
            "original_forecast_protocol": original_forecast_protocol,
        },
        "archival_prospective_policy_registry": archival_protocol,
        "original_forecast_protocol": original_forecast_protocol,
        "frozen_comparison_rules": {
            "same_original_membership_for_every_arm": True,
            "no_threshold_or_policy_changes": True,
            "no_retraining_or_refitting": True,
            "no_retrospective_selection": True,
            "no_roi_without_admissible_two_sided_price": True,
            "priced_subset_reported_separately_from_all_selections": True,
            "disputed_fixture_original_and_corrected_side_ids_preserved": True,
            "disputed_fixtures_not_silently_dropped": True,
            "missing_or_unavailable_not_imputed_as_correct_or_wrong": True,
        },
        "checkpoints": list(CHECKPOINTS),
        "reporting_checkpoints": {
            "version": REPORTING_VERSION,
            "descriptive_targets": list(REPORTING_CHECKPOINTS),
            "activation_eligible": False,
        },
        "independent_evidence_minimums_reference": {
            "min_calendar_days": MIN_CALENDAR_DAYS,
            "min_first_issued_settled": MIN_FIRST_ISSUED_SETTLED,
        },
        "prerequisites": [
            "produce the historical manifest with manager_c_original_source.make_manifest using an authorised read-only snapshot",
            "externally timestamp the exact manifest/envelope and this specification SHA-256 before freeze_boundary_utc",
            "preserve the frozen source commit and policy registry bytes",
            "do not evaluate before settlement_as_of_utc",
            "record any later dispute without rewriting original sides or grades",
        ],
        "external_attestation": None,
        "independent_forward_validation": False,
        "activation_eligible": False,
        "production_or_publication_change": False,
        "changes_to_manager_or_thresholds": False,
    }
    spec["spec_sha256"] = _sha256(spec)
    return spec


def verify_spec(spec: dict[str, Any]) -> list[str]:
    """Return deterministic integrity problems for a prepared specification."""
    problems: list[str] = []
    if not isinstance(spec, dict) or spec.get("version") != VERSION:
        return ["unsupported specification version"]
    body = {key: value for key, value in spec.items() if key != "spec_sha256"}
    if spec.get("spec_sha256") != _sha256(body):
        problems.append("spec_sha256 mismatch")
    frozen = {
        "A": (POLICIES["A"].experiment_id, POLICIES["A"].selection_policy, POLICIES["A"].threshold),
        "B": (POLICIES["B"].experiment_id, POLICIES["B"].selection_policy, POLICIES["B"].threshold),
        "C": (POLICIES["C"].experiment_id, POLICIES["C"].selection_policy, POLICIES["C"].threshold),
        "D": (POLICIES["D"].experiment_id, POLICIES["D"].selection_policy, POLICIES["D"].threshold),
    }
    observed = {
        str(arm.get("arm")): (
            arm.get("experiment_id"), arm.get("selection_policy"), arm.get("threshold")
        )
        for arm in spec.get("arms", []) if isinstance(arm, dict)
    }
    if observed != frozen:
        problems.append("arms do not match the frozen prospective policy registry")
    protocols = spec.get("protocols") or {}
    archival = protocols.get("archival_prospective_policy_registry") or {}
    original = protocols.get("original_forecast_protocol") or {}
    if archival.get("version") != ARCHIVAL_PROTOCOL_VERSION:
        problems.append("archival protocol identity mismatch")
    if original.get("version") != ORIGINAL_FORECAST_PROTOCOL_VERSION:
        problems.append("original-forecast protocol identity mismatch")
    if original.get("a1_threshold") != ORIGINAL_FORECAST_A1_THRESHOLD:
        problems.append("original-forecast A1 threshold mismatch")
    if original.get("fallback_threshold") != ORIGINAL_FORECAST_FALLBACK_THRESHOLD:
        problems.append("original-forecast fallback threshold mismatch")
    if original.get("primary_paired_comparison") != ORIGINAL_FORECAST_PRIMARY_COMPARISON:
        problems.append("original-forecast primary paired comparison mismatch")
    if original.get("coverage_requirement") != ORIGINAL_FORECAST_COVERAGE_REQUIREMENT:
        problems.append("original-forecast coverage requirement mismatch")
    if original.get("uses_archival_policy_registry_thresholds") is not False:
        problems.append("original-forecast protocol must not reuse archival thresholds")
    if (archival.get("thresholds") or {}) != {
        key: POLICIES[key].threshold for key in ("B", "C", "D")
    }:
        problems.append("archival protocol thresholds differ from frozen registry")
    try:
        boundary = _utc(spec["freeze_boundary_utc"], "freeze_boundary_utc")
        end = _utc(spec["evaluation_end_utc"], "evaluation_end_utc")
        settlement = _utc(spec["settlement_as_of_utc"], "settlement_as_of_utc")
        if end != boundary + timedelta(days=WINDOW_DAYS):
            problems.append("evaluation window is not 28 days")
        if settlement != end + timedelta(days=SETTLEMENT_GRACE_DAYS):
            problems.append("settlement grace is not 7 days")
    except (KeyError, ValueError) as exc:
        problems.append(str(exc))
    if spec.get("activation_eligible") is not False:
        problems.append("prepared spec must not be activation eligible")
    if spec.get("production_or_publication_change") is not False:
        problems.append("prepared spec must not change production or publication")
    if spec.get("changes_to_manager_or_thresholds") is not False:
        problems.append("prepared spec must not change manager or thresholds")
    return problems


__all__ = [
    "ARCHIVAL_PROTOCOL_VERSION",
    "ORIGINAL_FORECAST_A1_THRESHOLD",
    "ORIGINAL_FORECAST_COVERAGE_REQUIREMENT",
    "ORIGINAL_FORECAST_FALLBACK_THRESHOLD",
    "ORIGINAL_FORECAST_PRIMARY_COMPARISON",
    "ORIGINAL_FORECAST_PROTOCOL_VERSION",
    "VERSION",
    "WINDOW_DAYS",
    "SETTLEMENT_GRACE_DAYS",
    "build_spec",
    "verify_spec",
]
