"""Reconcile captured request-level log stages without inferring market coverage.

Offline only; no supplier or database connection. This intentionally handles
the observed START/HTTP/PARSE_ACCEPTED subset, not all possible provider states.
Missing, unfamiliar or contradictory stages cannot certify a market.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json
import re

STAGES = {"REQUEST_START", "HTTP_RECEIPT", "PARSE_ACCEPTED"}
FIELDS = ("correlation_id", "endpoint", "request_purpose", "retry_sequence")
MAX_EVENTS = 3000


def _clock(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.utcoffset() is None:
        raise ValueError("timezone-aware attempt clock required")
    return dt


def summarize(archive):
    if archive.get("version") != "ODDSPAPI_LOG_ATTEMPT_RECEIPTS_V1":
        raise ValueError("unsupported receipt archive")
    if not re.fullmatch(r"[0-9a-f]{40}", archive["deployed_sha"]):
        raise ValueError("exact deployment revision required")
    if not archive.get("deployment_id"):
        raise ValueError("deployment ID required")
    start = _clock(archive["window_start_utc"])
    end = _clock(archive["window_end_utc"])
    events = archive["events"]
    if not start < end or not isinstance(events, list) or not 0 < len(events) <= MAX_EVENTS:
        raise ValueError("bounded nonempty receipt population required")
    grouped = defaultdict(list)
    for row in events:
        if type(row["ledger_id"]) is not int or row["ledger_id"] <= 0:
            raise ValueError("positive ledger ID required")
        if not start <= _clock(row["at"]) <= end:
            raise ValueError("attempt outside archive window")
        grouped[row["ledger_id"]].append(row)
    results = []
    for ledger_id, rows in sorted(grouped.items()):
        by_stage = defaultdict(list)
        for row in rows:
            by_stage[row["stage"]].append(row)
        counts = Counter(r["stage"] for r in rows)
        identity = {tuple(r[k] for k in FIELDS) for r in rows}
        status = "UNRESOLVED"
        request = by_stage["REQUEST_START"][0] if counts["REQUEST_START"] == 1 else None
        receipt = by_stage["HTTP_RECEIPT"][0] if counts["HTTP_RECEIPT"] == 1 else None
        parsed = by_stage["PARSE_ACCEPTED"][0] if counts["PARSE_ACCEPTED"] == 1 else None
        http = receipt.get("http_status") if receipt else None
        n = parsed.get("row_count") if parsed else None
        if len(identity) != 1 or any(n > 1 for n in counts.values()):
            status = "CONFLICTING_ATTEMPT_STAGES"
        elif set(counts) - STAGES:
            status = "UNCLASSIFIED_STAGE"
        elif request is None:
            status = "MISSING_REQUEST_START"
        elif receipt is None:
            status = "PARSE_WITHOUT_HTTP" if parsed else "MISSING_HTTP_RECEIPT"
        elif _clock(receipt["at"]) < _clock(request["at"]) or (
            parsed and _clock(parsed["at"]) < _clock(receipt["at"])
        ):
            status = "INVALID_STAGE_ORDER"
        elif type(http) is not int or not 100 <= http <= 599:
            status = "INVALID_HTTP_STATUS"
        elif not 200 <= http < 300:
            status = "CONFLICTING_HTTP_PARSE" if parsed else "HTTP_NON_SUCCESS"
        elif parsed is None:
            status = "MISSING_PARSE_ACCEPTANCE"
        elif type(n) is not int or n < 0:
            status = "INVALID_PARSE_COUNT"
        else:
            status = "PARSED_RESPONSE_LOGGED"
        results.append({
            "ledger_id": ledger_id,
            "correlation_id": request["correlation_id"] if request else None,
            "request_started_at": request["at"] if request else None,
            "http_received_at": receipt["at"] if receipt else None,
            "parsed_at": parsed["at"] if parsed else None,
            "scope": request.get("scope") if request else None,
            "http_status": http,
            "parsed_rows": n if status == "PARSED_RESPONSE_LOGGED" else None,
            "state": status,
        })
    canonical = json.dumps(archive, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        "archive_sha256": sha256(canonical.encode()).hexdigest(),
        "deployed_sha": archive["deployed_sha"],
        "deployment_id": archive["deployment_id"],
        "event_count": len(events),
        "attempt_count": len(results),
        "states": dict(Counter(r["state"] for r in results)),
        "attempts": results,
        "provider_calls": 0,
        "independent_roster_verified": False,
        "fixture_level_rejection_verified": False,
        "market_available_verified": False,
        "independent_archive_verified": False,
    }
