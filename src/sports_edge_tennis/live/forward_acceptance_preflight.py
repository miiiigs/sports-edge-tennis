"""Fail-closed C48 private forward-acceptance preflight and bounded cycle plan.

No provider call, database connection or publication occurs here.  The
evaluator validates a complete authorization/fixture/model/price/receipt/budget
manifest before any live step; any missing, expired or contradictory evidence
blocks the cycle.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Mapping

VERSION = "C48_PRIVATE_FORWARD_PREFLIGHT_V1"
MIN_LEAD = timedelta(minutes=90)
DEFAULT_REQUEST_CEILING = 6


def _utc(value: Any, name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be an ISO-8601 timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return parsed.astimezone(UTC)


def _sha(value: Any, length: int) -> bool:
    return isinstance(value, str) and len(value) == length and all(
        ch in "0123456789abcdef" for ch in value)


def blocked_template(*, candidate_commit: str, candidate_tree: str) -> dict[str, Any]:
    return {
        "version": VERSION,
        "status": "PREPARED_NOT_AUTHORIZED",
        "candidate_commit": candidate_commit,
        "candidate_tree": candidate_tree,
        "synthetic_rehearsal_only": False,
        "authorization": {
            "reference": None,
            "authorizer": None,
            "authorized_at_utc": None,
            "expires_at_utc": None,
            "fixture_id": None,
            "max_requests": None,
            "budget_reference": None,
            "new_spend_allowed": False,
        },
        "fixture": {
            "canonical_match_id": None,
            "scheduled_start_utc": None,
            "tour_scope": None,
            "competition_tier": None,
            "surface": None,
            "main_draw_verified": False,
            "identity_resolved": False,
            "not_previously_evaluated": False,
        },
        "source_and_models": {
            "source_commit": candidate_commit,
            "source_tree": candidate_tree,
            "candidate_artifact_sha256": None,
            "model_revisions": {
                "agent1": None, "agent2": None, "agent3": None,
                "manager_policy": None,
            },
            "feature_version": None,
        },
        "execution": {
            "provider": "ODDSPAPI",
            "existing_entitlement_only": False,
            "bookmakers": [],
            "planned_requests": None,
            "max_attempts": None,
            "configured_cycle_limit": DEFAULT_REQUEST_CEILING,
        },
        "budget": {
            "monthly_limit": None,
            "monthly_used": None,
            "monthly_reserve": None,
        },
        "publication": {
            "halt_active": True,
            "publication_release_reference": None,
            "public_publication_allowed": False,
            "private_delivery_only": True,
        },
        "independent_receipt": {
            "planned": False,
            "custodian": None,
            "channel": None,
            "method": None,
        },
        "reconciliation": {
            "expected_receipts": [],
            "stop_conditions": [],
            "rollback_steps": [],
            "evidence_directory": None,
        },
        "preflight_checked_at_utc": None,
    }


def synthetic_control_manifest(*, now_utc: datetime) -> dict[str, Any]:
    now = now_utc.astimezone(UTC)
    return {
        "version": VERSION,
        "status": "SYNTHETIC_CONTROL_ONLY_NOT_REAL_AUTHORITY",
        "candidate_commit": "1" * 40,
        "candidate_tree": "2" * 40,
        "synthetic_rehearsal_only": True,
        "authorization": {
            "reference": "SYNTHETIC_CONTROL_NOT_EXTERNAL_AUTHORITY",
            "authorizer": "SYNTHETIC_TEST",
            "authorized_at_utc": (now - timedelta(minutes=5)).isoformat(),
            "expires_at_utc": (now + timedelta(minutes=60)).isoformat(),
            "fixture_id": 424242,
            "max_requests": 4,
            "budget_reference": "SYNTHETIC_NO_SPEND",
            "new_spend_allowed": False,
        },
        "fixture": {
            "canonical_match_id": 424242,
            "scheduled_start_utc": (now + timedelta(hours=3)).isoformat(),
            "tour_scope": "CHALLENGER",
            "competition_tier": "CHALLENGER",
            "surface": "HARD",
            "main_draw_verified": True,
            "identity_resolved": True,
            "not_previously_evaluated": True,
        },
        "source_and_models": {
            "source_commit": "1" * 40,
            "source_tree": "2" * 40,
            "candidate_artifact_sha256": "3" * 64,
            "model_revisions": {
                "agent1": "a1-synthetic-v1", "agent2": "a2-synthetic-v1",
                "agent3": "a3-synthetic-v1", "manager_policy": "v1",
            },
            "feature_version": "synthetic-features-v1",
        },
        "execution": {
            "provider": "ODDSPAPI",
            "existing_entitlement_only": True,
            "bookmakers": ["pinnacle+30", "1xbet", "bet365"],
            "planned_requests": 4, "max_attempts": 4,
            "configured_cycle_limit": DEFAULT_REQUEST_CEILING,
        },
        "budget": {"monthly_limit": 5000, "monthly_used": 1000, "monthly_reserve": 500},
        "publication": {
            "halt_active": True,
            "publication_release_reference": None,
            "public_publication_allowed": False,
            "private_delivery_only": True,
        },
        "independent_receipt": {
            "planned": True, "custodian": "synthetic-operator",
            "channel": "synthetic-isolated-channel", "method": "out-of-band-hash-bound",
        },
        "reconciliation": {
            "expected_receipts": [
                "authorization_reference", "fixture_identity", "original_forecast",
                "provider_request_ids", "provider_response_ids", "raw_payload_hashes",
                "two_sided_price_observation", "independent_receipt",
                "publication_gate_result", "official_result", "settlement_receipt",
            ],
            "stop_conditions": [
                "fixture_start_before_lock", "non_executable_price",
                "halt_still_active_at_publication", "request_ceiling_reached",
                "entitlement_or_403_error",
            ],
            "rollback_steps": [
                "stop scheduled invocations", "do not publish",
                "preserve raw and receipt evidence", "record stop reason",
            ],
            "evidence_directory": "private-controlled-location",
        },
        "preflight_checked_at_utc": now.isoformat(),
    }


def evaluate_preflight(manifest: Mapping[str, Any], *, now_utc: datetime | None = None) -> dict[str, Any]:
    now = (now_utc or datetime.now(UTC)).astimezone(UTC)
    blockers: list[str] = []
    if not isinstance(manifest, Mapping):
        return {"ready": False, "blocked_reasons": ["MANIFEST_NOT_OBJECT"],
                "checks": {}, "synthetic_rehearsal_only": False}
    synthetic = manifest.get("synthetic_rehearsal_only") is True
    version = manifest.get("version")
    if version != VERSION:
        blockers.append("UNSUPPORTED_MANIFEST_VERSION")
    if not _sha(manifest.get("candidate_commit"), 40) or not _sha(
            manifest.get("candidate_tree"), 40):
        blockers.append("INVALID_CANDIDATE_COMMIT_OR_TREE")
    auth = manifest.get("authorization") or {}
    fixture = manifest.get("fixture") or {}
    source = manifest.get("source_and_models") or {}
    execution = manifest.get("execution") or {}
    budget = manifest.get("budget") or {}
    publication = manifest.get("publication") or {}
    receipt = manifest.get("independent_receipt") or {}
    reconciliation = manifest.get("reconciliation") or {}
    if not auth.get("reference") or not auth.get("authorizer") or not auth.get("budget_reference"):
        blockers.append("MISSING_AUTHORIZATION_REFERENCE_OR_AUTHORIZER")
    try:
        authorized_at = _utc(auth.get("authorized_at_utc"), "authorized_at_utc")
        expires_at = _utc(auth.get("expires_at_utc"), "expires_at_utc")
        if authorized_at >= expires_at:
            blockers.append("AUTHORIZATION_WINDOW_INVALID")
        if now >= expires_at:
            blockers.append("AUTHORIZATION_EXPIRED")
        if now < authorized_at:
            blockers.append("AUTHORIZATION_NOT_YET_ACTIVE")
    except ValueError:
        blockers.append("AUTHORIZATION_TIMESTAMPS_MISSING_OR_INVALID")
    if auth.get("new_spend_allowed") is not False:
        blockers.append("NEW_SPEND_NOT_ALLOWED")
    fixture_id = fixture.get("canonical_match_id")
    if not isinstance(fixture_id, int) or fixture_id <= 0:
        blockers.append("INVALID_FIXTURE_ID")
    elif auth.get("fixture_id") is not None and auth.get("fixture_id") != fixture_id:
        blockers.append("AUTHORIZATION_FIXTURE_MISMATCH")
    try:
        start = _utc(fixture.get("scheduled_start_utc"), "scheduled_start_utc")
        if start - now < MIN_LEAD:
            blockers.append("INSUFFICIENT_90_MINUTE_FIXTURE_LEAD")
    except ValueError:
        blockers.append("FIXTURE_START_MISSING_OR_INVALID")
    if fixture.get("tour_scope") not in ("ATP_MAIN", "CHALLENGER"):
        blockers.append("FIXTURE_TOUR_OUT_OF_SCOPE")
    if fixture.get("main_draw_verified") is not True:
        blockers.append("MAIN_DRAW_NOT_VERIFIED")
    if fixture.get("identity_resolved") is not True:
        blockers.append("FIXTURE_IDENTITY_NOT_RESOLVED")
    if fixture.get("not_previously_evaluated") is not True:
        blockers.append("FIXTURE_PREVIOUSLY_EVALUATED_OR_UNPROVEN")
    if not _sha(source.get("candidate_artifact_sha256"), 64):
        blockers.append("MISSING_OR_INVALID_CANDIDATE_ARTIFACT_SHA256")
    models = source.get("model_revisions") or {}
    for key in ("agent1", "agent2", "agent3", "manager_policy", "feature_version"):
        value = source.get(key) if key == "feature_version" else models.get(key)
        if not value:
            blockers.append(f"MISSING_MODEL_OR_FEATURE_REVISION:{key}")
    if execution.get("provider") != "ODDSPAPI":
        blockers.append("UNEXPECTED_PROVIDER")
    if execution.get("existing_entitlement_only") is not True:
        blockers.append("EXISTING_ENTITLEMENT_NOT_CONFIRMED")
    books = execution.get("bookmakers")
    if not isinstance(books, list) or not books:
        blockers.append("BOOKMAKERS_NOT_SELECTED")
    ceiling = auth.get("max_requests")
    planned = execution.get("planned_requests")
    max_attempts = execution.get("max_attempts")
    cycle_limit = execution.get("configured_cycle_limit")
    if not all(isinstance(v, int) and v > 0 for v in (ceiling, planned, max_attempts, cycle_limit)):
        blockers.append("INVALID_REQUEST_CEILING_OR_PLAN")
    else:
        if planned > ceiling or max_attempts > ceiling or planned > max_attempts:
            blockers.append("PLANNED_OR_MAX_ATTEMPTS_EXCEEDS_AUTHORIZED_CEILING")
        if cycle_limit > DEFAULT_REQUEST_CEILING:
            blockers.append("CONFIGURED_CYCLE_LIMIT_EXCEEDS_PREPARED_MAX")
    limit = budget.get("monthly_limit")
    used = budget.get("monthly_used")
    reserve = budget.get("monthly_reserve")
    if not all(isinstance(v, int) and v >= 0 for v in (limit, used, reserve)):
        blockers.append("INVALID_MONTHLY_BUDGET")
    elif isinstance(max_attempts, int):
        remaining = limit - used - reserve
        if remaining < max_attempts:
            blockers.append("MONTHLY_BUDGET_RESERVE_INSUFFICIENT")
    if publication.get("halt_active") is not True:
        blockers.append("HALT_NOT_CONFIRMED_ACTIVE")
    if publication.get("public_publication_allowed") is not False:
        blockers.append("PUBLIC_PUBLICATION_MUST_REMAIN_FORBIDDEN")
    if publication.get("private_delivery_only") is not True:
        blockers.append("PRIVATE_DELIVERY_ONLY_NOT_CONFIRMED")
    if receipt.get("planned") is not True or not all(
            receipt.get(key) for key in ("custodian", "channel", "method")):
        blockers.append("INDEPENDENT_RECEIPT_NOT_PLANNED")
    if not isinstance(reconciliation.get("expected_receipts"), list) or not reconciliation.get("expected_receipts"):
        blockers.append("EXPECTED_RECEIPT_CHECKLIST_MISSING")
    if not isinstance(reconciliation.get("stop_conditions"), list) or not reconciliation.get("stop_conditions"):
        blockers.append("STOP_CONDITIONS_MISSING")
    if not isinstance(reconciliation.get("rollback_steps"), list) or not reconciliation.get("rollback_steps"):
        blockers.append("ROLLBACK_STEPS_MISSING")
    if not reconciliation.get("evidence_directory"):
        blockers.append("EVIDENCE_DIRECTORY_MISSING")
    checks = {
        "authorization_window_valid": "AUTHORIZATION_EXPIRED" not in blockers
        and "AUTHORIZATION_TIMESTAMPS_MISSING_OR_INVALID" not in blockers,
        "fixture_bound": "INVALID_FIXTURE_ID" not in blockers
        and "AUTHORIZATION_FIXTURE_MISMATCH" not in blockers,
        "budget_contained": "MONTHLY_BUDGET_RESERVE_INSUFFICIENT" not in blockers,
        "ceiling_contained": "PLANNED_OR_MAX_ATTEMPTS_EXCEEDS_AUTHORIZED_CEILING" not in blockers,
        "halt_preserved": publication.get("halt_active") is True
        and publication.get("public_publication_allowed") is False,
        "independent_receipt_planned": receipt.get("planned") is True,
        "synthetic_rehearsal_only": synthetic,
    }
    return {
        "ready": not blockers,
        "blocked_reasons": sorted(set(blockers)),
        "checks": checks,
        "synthetic_rehearsal_only": synthetic,
        "live_cycle_authorized": False,
        "evaluated_at_utc": now.isoformat(),
    }


__all__ = [
    "DEFAULT_REQUEST_CEILING",
    "MIN_LEAD",
    "VERSION",
    "blocked_template",
    "evaluate_preflight",
    "synthetic_control_manifest",
]
