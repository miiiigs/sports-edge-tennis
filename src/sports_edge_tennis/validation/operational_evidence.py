"""Pure helpers for operational evidence accountability and reconciliation.

These helpers never invent market unavailability, fixture correlations, prices
or delivery receipts.  Missing evidence is classified separately from negative
evidence and from actual price-qualified selection volume.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

VERSION = "OPERATIONAL_EVIDENCE_RECONCILIATION_V1"


def _dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("timezone-aware datetime required")
        return value.astimezone(UTC)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("timezone-aware timestamp string required")
        return parsed.astimezone(UTC)
    raise ValueError("datetime or timestamp string required")


def classify_missing_response(*, has_raw_rows: bool,
                              manager_ever_selected: bool) -> str:
    if has_raw_rows:
        return "RAW_OBSERVATIONS_RETAINED"
    if manager_ever_selected:
        return "NO_RAW_RESPONSE_ACQUISITION_ATTEMPT_NOT_PROVEN"
    return "NO_RAW_RESPONSE_NEVER_SELECTED_NOT_ACQUISITION_PROOF"


def correlate_request_ledger(
    ledger_rows: Sequence[Mapping[str, Any]],
    raw_rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Correlate ledger attempts to raw observations only by explicit keys.

    Current legacy ledgers lack a provider request/response id or fixture key;
    they are reported aggregate-only and never assigned to fixtures by guessing.
    """
    ledger_keys = set()
    for row in ledger_rows:
        for key in ("provider_request_id", "provider_response_id", "fixture_id",
                    "canonical_match_id"):
            if row.get(key) not in (None, ""):
                ledger_keys.add((key, str(row[key])))
    raw_keys = set()
    for row in raw_rows:
        for key in ("provider_request_id", "provider_response_id", "fixture_id",
                    "canonical_match_id"):
            if row.get(key) not in (None, ""):
                raw_keys.add((key, str(row[key])))
    matched = ledger_keys & raw_keys
    return {
        "ledger_rows": len(ledger_rows),
        "raw_rows": len(raw_rows),
        "explicit_common_keys": len(matched),
        "fixture_linkable": bool(matched),
        "classification": ("EXPLICIT_KEY_CORRELATION" if matched
                           else "AGGREGATE_ONLY_NOT_FIXTURE_LINKABLE"),
        "raw_rows_with_provider_response_id": sum(
            1 for row in raw_rows if row.get("provider_response_id")),
        "raw_rows_with_provider_request_id": sum(
            1 for row in raw_rows if row.get("provider_request_id")),
    }


def mapping_provenance(
    snapshot_rows: Sequence[Mapping[str, Any]],
    mappings: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Verify each normalized snapshot row has a valid mapping provenance row."""
    if not snapshot_rows:
        return {
            "rows": 0, "mapped_rows": 0, "unmapped_rows": 0,
            "class_mismatch_rows": 0, "mapping_ids_present": 0,
            "status": "NO_SNAPSHOT_ROWS", "mapped_bookmakers": [],
        }
    by_id = {}
    by_identity: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for mapping in mappings:
        item = dict(mapping)
        if item.get("provider_bookmaker_mapping_id") is not None:
            by_id[int(item["provider_bookmaker_mapping_id"])] = item
        key = (str(item["bookmaker_code"]).upper(),
               str(item["normalization_class"]).upper(),
               str(item.get("provider_code", "")).upper())
        by_identity.setdefault(key, []).append(item)
    mapped = unmapped = mismatch = ids_present = 0
    mapped_books = set()
    for row in snapshot_rows:
        book = str(row.get("bookmaker_code", "")).upper()
        source = str(row.get("source_system", "")).upper()
        mapping_id = row.get("provider_bookmaker_mapping_id")
        as_of = _dt(row["as_of"]) if row.get("as_of") else None
        match = None
        if mapping_id is not None:
            ids_present += 1
            match = by_id.get(int(mapping_id))
            if match is not None:
                if (str(match.get("bookmaker_code", "")).upper() != book
                        or str(match.get("normalization_class", "")).upper() != source):
                    mismatch += 1
        if match is None:
            candidates = []
            for provider in ("ODDSPAPI", "API_TENNIS", "PINNAPI", ""):
                candidates.extend(by_identity.get((book, source, provider), []))
            eligible = [m for m in candidates
                        if as_of is None or _dt(m["effective_from"]) <= as_of]
            if eligible:
                eligible.sort(key=lambda m: (
                    _dt(m["effective_from"]), int(m.get("mapping_version", 0)),
                    int(m.get("provider_bookmaker_mapping_id", 0))))
                match = eligible[-1]
        if match is None:
            unmapped += 1
        else:
            mapped += 1
            mapped_books.add(f"{book}:{source}")
    total = len(snapshot_rows)
    status = ("READY_WITH_MAPPING_PROVENANCE"
              if unmapped == 0 and mismatch == 0
              else "MAPPING_PROVENANCE_DEFECT_OR_INCOMPLETE")
    return {
        "rows": total,
        "mapped_rows": mapped,
        "unmapped_rows": unmapped,
        "class_mismatch_rows": mismatch,
        "mapping_ids_present": ids_present,
        "status": status,
        "mapped_bookmakers": sorted(mapped_books),
    }


def negative_evidence_valid(record: Mapping[str, Any]) -> tuple[bool, str]:
    """Fail-closed validation for negative market evidence provenance."""
    classification = record.get("classification")
    if classification == "REQUESTED_BOOK_ABSENT":
        if record.get("successful_covering_response") is not True:
            return False, "REQUESTED_BOOK_ABSENT_REQUIRES_SUCCESSFUL_COVERING_RESPONSE"
        if int(record.get("returned_rows", 0)) <= 0:
            return False, "REQUESTED_BOOK_ABSENT_REQUIRES_RETURNED_ROWS"
        if record.get("requested_book_present") is not False:
            return False, "REQUESTED_BOOK_ABSENT_REQUIRES_ABSENT_REQUESTED_BOOK"
        return True, "VALID_NEGATIVE_EVIDENCE"
    if classification in {
            "MALFORMED_REQUESTED_BOOK_PAYLOAD", "THIRD_BOOK_EVENT_IDENTITY_CONFLICT",
            "REJECTED_CANONICAL_BOOKMAKER_MAPPING"}:
        if record.get("successful_covering_response") is not True:
            return False, "NEGATIVE_EVIDENCE_REQUIRES_SUCCESSFUL_RESPONSE"
        return True, "VALID_NEGATIVE_EVIDENCE"
    if classification in {"UNKNOWN", "INCOMPLETE_SNAPSHOT", "EMPTY_RESPONSE", "HTTP_404"}:
        return False, "EMPTY_OR_UNKNOWN_RESPONSE_IS_NOT_PROVEN_BOOK_ABSENCE"
    return False, "UNRECOGNIZED_NEGATIVE_EVIDENCE_CLASS"


def price_volume_boundary(
    *,
    before_qualified: int,
    after_qualified: int,
    original_time_executable_price_pairs: int,
) -> dict[str, Any]:
    """Separate completeness/classification improvements from volume increases."""
    if before_qualified < 0 or after_qualified < 0 or original_time_executable_price_pairs < 0:
        raise ValueError("counts must be non-negative")
    delta = after_qualified - before_qualified
    if delta > 0 and original_time_executable_price_pairs <= 0:
        return {
            "before_qualified": before_qualified,
            "after_qualified": after_qualified,
            "delta": delta,
            "classification": "INVALID_VOLUME_INCREASE_WITHOUT_ORIGINAL_TIME_PRICES",
            "price_qualified_volume_increased": False,
        }
    return {
        "before_qualified": before_qualified,
        "after_qualified": after_qualified,
        "delta": delta,
        "classification": ("EVIDENCE_COMPLETENESS_ONLY_NO_VOLUME_INCREASE"
                           if delta <= 0 else "QUALIFIED_VOLUME_INCREASE_BACKED_BY_PRICE_EVIDENCE"),
        "price_qualified_volume_increased": delta > 0,
        "original_time_executable_price_pairs": original_time_executable_price_pairs,
    }


def reconcile_delivery_settlement(
    *,
    decision_ids: Sequence[int],
    delivery_events: Sequence[Mapping[str, Any]],
    settlement_events: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Check per-decision delivery receipt and settlement uniqueness/correlation."""
    decision_set = set(int(item) for item in decision_ids)
    delivered: dict[int, list[str]] = {}
    for event in delivery_events:
        decision = int(event["decision_id"])
        if decision not in decision_set:
            continue
        if str(event.get("state")) == "DELIVERED":
            delivered.setdefault(decision, []).append(str(event.get("message_id", "")))
    settled: dict[int, list[str]] = {}
    for event in settlement_events:
        decision = int(event["decision_id"])
        if decision not in decision_set:
            continue
        settled.setdefault(decision, []).append(str(event.get("settlement_status", "")))
    problems = []
    for decision in sorted(decision_set):
        if len(delivered.get(decision, [])) > 1:
            problems.append(f"duplicate delivered receipt for decision {decision}")
        if len(settled.get(decision, [])) > 1:
            problems.append(f"duplicate settlement for decision {decision}")
    return {
        "expected_decisions": len(decision_set),
        "delivered_decisions": len([d for d in decision_set if d in delivered]),
        "settled_decisions": len([d for d in decision_set if d in settled]),
        "settled_without_delivered_receipt": sorted(
            d for d in decision_set if d in settled and d not in delivered),
        "delivered_without_settlement": sorted(
            d for d in decision_set if d in delivered and d not in settled),
        "checks": problems,
    }


__all__ = [
    "VERSION",
    "classify_missing_response",
    "correlate_request_ledger",
    "mapping_provenance",
    "negative_evidence_valid",
    "price_volume_boundary",
    "reconcile_delivery_settlement",
]
