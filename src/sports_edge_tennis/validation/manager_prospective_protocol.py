"""Version-bound prospective evaluation protocol for the frozen research Manager.

Prepared and explicitly unactivated.  No database, provider, publication or
study operation occurs here.  A separate dated external attestation is required
before any freeze boundary; the protocol preserves the exact frozen coefficients,
floor, six-decimal quantization, source commit and data provenance.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping, Sequence

from sports_edge_tennis.validation.manager_acceptance import candidate_config_payload

VERSION = "MANAGER_FROZEN_PROSPECTIVE_PROTOCOL_V1"
WINDOW_DAYS = 28
SETTLEMENT_GRACE_DAYS = 7


def _utc(value: str | datetime, name: str) -> datetime:
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        parsed = value
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return parsed.astimezone(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _canonical(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def build_protocol(
    *,
    source_commit: str,
    source_tree: str,
    freeze_manifest_sha256: str,
    boundary_utc: str | datetime,
    created_at_utc: str | datetime,
    data_provenance_hashes: Mapping[str, str],
) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit or ""):
        raise ValueError("source_commit must be a lowercase 40-character Git SHA")
    if not re.fullmatch(r"[0-9a-f]{40}", source_tree or ""):
        raise ValueError("source_tree must be a lowercase 40-character Git SHA")
    if not re.fullmatch(r"[0-9a-f]{64}", freeze_manifest_sha256 or ""):
        raise ValueError("freeze_manifest_sha256 must be a 64-character SHA-256")
    created = _utc(created_at_utc, "created_at_utc")
    boundary = _utc(boundary_utc, "boundary_utc")
    if boundary <= created:
        raise ValueError("freeze boundary must be after protocol creation")
    if len(data_provenance_hashes) != 3:
        raise ValueError("expected exact roster/issues/grades hash provenance")
    protocol: dict[str, Any] = {
        "version": VERSION,
        "status": "PREPARED_NOT_ACTIVATED",
        "created_at_utc": _iso(created),
        "source_commit": source_commit,
        "source_tree": source_tree,
        "freeze_manifest_sha256": freeze_manifest_sha256,
        "candidate_config": candidate_config_payload(),
        "data_provenance_hashes": dict(sorted(data_provenance_hashes.items())),
        "freeze_boundary_utc": _iso(boundary),
        "evaluation_end_utc": _iso(boundary + timedelta(days=WINDOW_DAYS)),
        "settlement_as_of_utc": _iso(
            boundary + timedelta(days=WINDOW_DAYS + SETTLEMENT_GRACE_DAYS)),
        "window_days": WINDOW_DAYS,
        "settlement_grace_days": SETTLEMENT_GRACE_DAYS,
        "population": {
            "first_issued_only": True,
            "issued_at_or_after_boundary": True,
            "scheduled_start_window": "[freeze_boundary_utc, evaluation_end_utc)",
            "exclude_experiments_and_nonproduction_runs": True,
            "main_draw_verified_required": True,
            "missing_abstained_and_ungraded_retained_in_denominator": True,
            "grade_source": "canonical persisted result observations only",
            "missing_outcome_not_imputed": True,
        },
        "candidate_rules": {
            "no_refit": True,
            "no_threshold_or_floor_change": True,
            "no_feature_change": True,
            "probability_quantum": "0.000001",
            "selection_floor": "0.636272",
            "player_swap_parity_preserved": True,
            "fixed_comparators": [
                "original_manager_v1",
                "fixed_a1_threshold",
                "raw_a1_a2_fallback",
            ],
        },
        "evaluation_metrics": [
            "selected_count",
            "coverage",
            "graded_count",
            "accuracy",
            "wilson_95_interval",
            "brier",
            "log_loss",
            "calibration_bins",
            "equal_coverage_accuracy",
            "fixed_threshold_comparisons",
            "paired_differences_with_uncertainty",
            "chronological_stability",
        ],
        "prerequisites": [
            "written owner approval for the bounded prospective evaluation",
            "independent external timestamp/attestation of this protocol and freeze manifest before boundary_utc",
            "authorized original-forecast capture with exact source/config revisions",
            "authorized price/operational evidence path; no ROI without executable two-sided prices",
        ],
        "external_attestation": None,
        "activation_eligible": False,
        "activated": False,
        "production_or_publication_change": False,
        "changes_to_manager_or_thresholds": False,
        "independent_validation_claimed": False,
    }
    protocol["protocol_sha256"] = _sha(protocol)
    return protocol


def verify_protocol(protocol: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    if protocol.get("version") != VERSION:
        return ["unsupported protocol version"]
    body = {k: v for k, v in protocol.items() if k != "protocol_sha256"}
    if protocol.get("protocol_sha256") != _sha(body):
        problems.append("protocol_sha256 mismatch")
    if protocol.get("status") != "PREPARED_NOT_ACTIVATED":
        problems.append("protocol must remain prepared and unactivated")
    if protocol.get("candidate_config") != candidate_config_payload():
        problems.append("protocol candidate config differs from frozen config")
    if protocol.get("activation_eligible") is not False or protocol.get("activated") is not False:
        problems.append("protocol must not be activation eligible or activated")
    if protocol.get("external_attestation") is not None:
        problems.append("protocol must not claim external attestation")
    for flag in ("production_or_publication_change", "changes_to_manager_or_thresholds",
                 "independent_validation_claimed"):
        if protocol.get(flag) is not False:
            problems.append(f"{flag} must be false")
    try:
        created = _utc(protocol["created_at_utc"], "created_at_utc")
        boundary = _utc(protocol["freeze_boundary_utc"], "freeze_boundary_utc")
        end = _utc(protocol["evaluation_end_utc"], "evaluation_end_utc")
        settlement = _utc(protocol["settlement_as_of_utc"], "settlement_as_of_utc")
        if boundary <= created:
            problems.append("freeze boundary must follow creation")
        if end != boundary + timedelta(days=WINDOW_DAYS):
            problems.append("evaluation window is not 28 days")
        if settlement != end + timedelta(days=SETTLEMENT_GRACE_DAYS):
            problems.append("settlement grace is not 7 days")
    except (KeyError, ValueError) as exc:
        problems.append(str(exc))
    if protocol.get("candidate_rules", {}).get("no_refit") is not True:
        problems.append("no_refit must be true")
    return problems


__all__ = [
    "SETTLEMENT_GRACE_DAYS",
    "VERSION",
    "WINDOW_DAYS",
    "build_protocol",
    "verify_protocol",
]
