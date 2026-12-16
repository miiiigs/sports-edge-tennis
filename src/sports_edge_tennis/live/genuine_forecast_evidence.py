"""Pure report annotation for copied forecast evidence.

This never authenticates first issue or an independent receipt. A caller may
provide an existing ``forward_packet_audit.export_existing`` original row to
bind the exact bytes and Manager to that referenced record. The reference's
custody still needs external evidence. Missing or incompatible evidence leaves
the supplier-capture report usable, with no row labelled as its original.
No database, provider, model, publication or study operation occurs here.
"""
from __future__ import annotations

import base64
from datetime import UTC, datetime
import hashlib
import json


def _json(raw):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate JSON key")
            value[key] = item
        return value

    def reject_constant(value):
        raise ValueError("nonfinite JSON value")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=reject_constant)


def _positive(value):
    if type(value) is not int or value <= 0:
        raise ValueError("positive integer required")
    return value


def _time(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("timezone-aware clock required")
    return stamp.astimezone(UTC)


def inspect_forecast_evidence(
    raw: bytes, *, frozen_fixture: dict, original_reference: dict | None = None,
) -> dict:
    """Select only the Manager bound to a supplied existing original reference.

    With no reference, including the current command's legacy JSON attachment,
    return UNVERIFIED_IMPORTED_ARTIFACT and no selected Manager. Never choose
    the highest run number. A successful structural comparison proves neither
    that this was first issue nor the provenance of the caller's reference.

    ``original_reference`` uses the existing export row fields: match_id,
    prediction_run_id, experiment_version, issued_at, payload_sha256 and
    payload_b64. This is report annotation, not an acquisition or launch gate.
    """
    if not isinstance(raw, bytes):
        raise TypeError("raw forecast bytes required")
    result = {
        "status": "UNVERIFIED_IMPORTED_ARTIFACT",
        "artifact_sha256": hashlib.sha256(raw).hexdigest(),
        "artifact_schema": None,
        "reference_supplied": original_reference is not None,
        "selection_basis": "NO_REFERENCED_ORIGINAL_SELECTED",
        "selected_manager": None,
        "structural_binding_verified": False,
        "first_issue_verified": False,
        "independent_receipt_verified": False,
        "reference_custody_verified": False,
        "eligible_for_activation_evidence": False,
        "issues": [],
        "scope": "MANAGER_AND_FIXTURE_REFERENCE_ONLY_NOT_FULL_PACKET_ACCEPTANCE",
    }
    try:
        record = _json(raw)
        if not isinstance(record, dict):
            raise ValueError("forecast artifact must be an object")
        result["artifact_schema"] = record.get("schema")
    except (ValueError, TypeError, UnicodeDecodeError):
        result["issues"] = ["INVALID_FORECAST_JSON"]
        return result
    if original_reference is None:
        result["issues"] = ["ORIGINAL_RECORD_REFERENCE_NOT_SUPPLIED"]
        return result

    issues = result["issues"]
    try:
        if record.get("schema") != "forward_original_v1":
            issues.append("UNSUPPORTED_ORIGINAL_SCHEMA")
        match = _positive(frozen_fixture["canonical_match_id"])
        run = _positive(original_reference["prediction_run_id"])
        if (_positive(original_reference["match_id"]) != match
                or _positive(record["canonical_match_id"]) != match):
            issues.append("ORIGINAL_FIXTURE_REFERENCE_MISMATCH")
        if _positive(record["first_prediction_run_id"]) != run:
            issues.append("ORIGINAL_RUN_REFERENCE_MISMATCH")
        version = original_reference["experiment_version"]
        if (not isinstance(version, str) or not version.strip()
                or record["experiment_version"] != version):
            issues.append("ORIGINAL_EXPERIMENT_REFERENCE_MISMATCH")
        if (original_reference["payload_sha256"] != result["artifact_sha256"]
                or base64.b64decode(original_reference["payload_b64"], validate=True) != raw):
            issues.append("ORIGINAL_BYTES_REFERENCE_MISMATCH")
        issued = _time(record["original_issued_at_utc"])
        start = _time(record["scheduled_start_at_utc"])
        if issued != _time(original_reference["issued_at"]):
            issues.append("ORIGINAL_ISSUE_CLOCK_REFERENCE_MISMATCH")
        if not issued < start:
            issues.append("ORIGINAL_NOT_BEFORE_SCHEDULED_START")
        fixture = _json(record["fixture_json"])
        if (_positive(fixture["match_id"]) != match
                or _positive(fixture["match_version_id"])
                != _positive(frozen_fixture["canonical_match_version_id"])):
            issues.append("FROZEN_FIXTURE_VERSION_MISMATCH")
        if (_positive(fixture["player_1_id"])
                != _positive(frozen_fixture["player_1_canonical_id"])
                or _positive(fixture["player_2_id"])
                != _positive(frozen_fixture["player_2_canonical_id"])):
            issues.append("FROZEN_PARTICIPANT_ORIENTATION_MISMATCH")
        if (start != _time(fixture["match_start_at"])
                or start != _time(frozen_fixture["scheduled_start_utc"])):
            issues.append("FROZEN_SCHEDULE_MISMATCH")
        pair = record["manager_json"]
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("native Manager and policy pair required")
        manager = _json(pair[0])
        if (_positive(manager["match_id"]) != match
                or _positive(manager["prediction_run_id"]) != run):
            issues.append("MANAGER_FIXTURE_RUN_MISMATCH")
        if (manager.get("experiment_id") is not None
                and manager["experiment_id"] != version):
            issues.append("MANAGER_EXPERIMENT_MISMATCH")
        if _time(manager["as_of"]) > issued:
            issues.append("MANAGER_AFTER_ORIGINAL_ISSUE")
        if (manager["manager_status"] not in ("CONSENSUS", "NO_BET")
                or not isinstance(manager["reason_code"], str)
                or not manager["reason_code"]):
            issues.append("INVALID_MANAGER_REPORT_FIELDS")
    except (KeyError, ValueError, TypeError, AttributeError, IndexError):
        issues.append("INCOMPLETE_OR_INVALID_NATIVE_ORIGINAL_REFERENCE")
    if issues:
        result["status"] = "UNVERIFIED_REFERENCE_MISMATCH"
        return result
    result.update(
        status="STRUCTURALLY_BOUND_TO_REFERENCED_RECORD",
        selection_basis="EXACT_REFERENCED_NATIVE_ORIGINAL_NOT_LATEST_RUN",
        selected_manager=manager,
        structural_binding_verified=True,
    )
    return result
