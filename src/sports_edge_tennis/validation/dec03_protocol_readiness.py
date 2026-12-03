"""Offline evidence completeness gate for Brian's proposed P3-20261203-v1.

This is not trial activation, independent attestation or a new protocol.
No network, database, credentials, supplier calls or scheduling.
"""
from collections import Counter
from datetime import timedelta

PROTOCOL_ID = "P3-20261203-v1"
PROTOCOL_SHA256 = "e8896cd25cedad6f4dccd15b25b7e87b645851a35f0316768aa8d824dc72a6b5"
REQUIRED_PREREQUISITES = (
    "exact_build_price_withdrawal", "scheduled_recovery", "signed_in_containment",
    "destination_alert_receipt", "authorized_fields", "verified_quota_period",
    "independent_retrieval",
)
ZERO_COUNTS = (
    "unaccounted_omissions", "missed_eligible_originals", "duplicate_originals",
    "unresolved_crashes", "integrity_failures",
)

def _reference(value):
    return isinstance(value, str) and bool(value.strip())

def assess_prerequisites(references):
    missing = [k for k in REQUIRED_PREREQUISITES if not _reference(references.get(k))]
    return {"protocol": PROTOCOL_ID, "protocol_sha256": PROTOCOL_SHA256,
            "missing": missing, "references_are_assertions": True,
            "status": "BLOCKED" if missing else "REQUIRES_INDEPENDENT_REVIEW",
            "activation_authorized": False}

def assess_week(*, start, slots, claimed_routes, material_repair=False):
    """Check submitted accounting structure only, never certify external receipts."""
    if start.utcoffset() != timedelta(0) or any((start.minute, start.second, start.microsecond)):
        raise ValueError("UTC hour-aligned start required")
    expected = {start + timedelta(hours=i) for i in range(168)}
    seen = Counter()
    accounted = set()
    reasons = []
    routes = set()
    for row in slots:
        at = row.get("hour")
        seen[at] += 1
        if at not in expected:
            reasons.append("OUTSIDE_WEEK")
        if row.get("accounted") is not True or not _reference(row.get("evidence_ref")):
            reasons.append("UNACCOUNTED_HOUR")
        else:
            accounted.add(at)
        if row.get("alert_required") is not False and not _reference(row.get("alert_receipt")):
            reasons.append("MISSING_ALERT_DISPOSITION")
        if any(type(row.get(k)) is not int or row[k] != 0 for k in ZERO_COUNTS):
            reasons.append("MISSING_OR_NONZERO_INTEGRITY_COUNT")
        count = row.get("eligible_originals")
        if type(count) is not int or count < 0:
            reasons.append("UNKNOWN_ELIGIBLE_COUNT")
        if type(count) is int and count > 0:
            if not _reference(row.get("retrieval_receipt")):
                reasons.append("MISSING_RETRIEVAL_RECEIPT")
            if _reference(row.get("complete_trace_ref")) and _reference(row.get("retrieval_receipt")):
                route = row.get("route")
                if _reference(route):
                    routes.add(route)
    if set(seen) != expected or any(v != 1 for v in seen.values()):
        reasons.append("NOT_EXACTLY_168_DISTINCT_HOURS")
    if not claimed_routes or set(claimed_routes) - routes:
        reasons.append("NO_ELIGIBLE_COMPLETE_TRACE_PER_CLAIMED_ROUTE")
    if material_repair:
        reasons.append("RESTART_WEEK_AFTER_MATERIAL_REPAIR")
    return {"protocol": PROTOCOL_ID, "hours_accounted": sum(
                1 for k,v in seen.items() if k in expected and k in accounted and v == 1),
            "reasons": sorted(set(reasons)),
            "status": "BLOCKED" if reasons else "REQUIRES_INDEPENDENT_REVIEW",
            "external_receipts_verified": False, "activation_authorized": False,
            "confirmation_authorized": False}
