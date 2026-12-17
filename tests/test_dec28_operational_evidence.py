"""Synthetic tests for operational evidence accountability helpers."""
from __future__ import annotations

from datetime import UTC, datetime

from sports_edge_tennis.validation.operational_evidence import (
    classify_missing_response,
    correlate_request_ledger,
    mapping_provenance,
    negative_evidence_valid,
    price_volume_boundary,
    reconcile_delivery_settlement,
)


def test_missing_response_classification_never_infers_unavailability():
    assert classify_missing_response(has_raw_rows=True, manager_ever_selected=False) == (
        "RAW_OBSERVATIONS_RETAINED")
    assert classify_missing_response(has_raw_rows=False, manager_ever_selected=True) == (
        "NO_RAW_RESPONSE_ACQUISITION_ATTEMPT_NOT_PROVEN")
    assert classify_missing_response(has_raw_rows=False, manager_ever_selected=False) == (
        "NO_RAW_RESPONSE_NEVER_SELECTED_NOT_ACQUISITION_PROOF")


def test_request_ledger_correlation_requires_explicit_key():
    ledger = [{"endpoint": "odds", "bookmaker": "pinnacle+30"}]
    raw = [{"provider_response_id": "resp-1", "provider_request_id": None}]
    report = correlate_request_ledger(ledger, raw)
    assert report["fixture_linkable"] is False
    assert report["classification"] == "AGGREGATE_ONLY_NOT_FIXTURE_LINKABLE"
    assert report["raw_rows_with_provider_response_id"] == 1
    assert report["raw_rows_with_provider_request_id"] == 0
    linked = correlate_request_ledger(
        [{"provider_response_id": "resp-1", "fixture_id": 10}],
        [{"provider_response_id": "resp-1", "fixture_id": 10}])
    assert linked["fixture_linkable"] is True
    assert linked["explicit_common_keys"] == 2


def test_mapping_provenance_checks_effective_mapping_and_class():
    mapping = {
        "provider_bookmaker_mapping_id": 1, "provider_code": "ODDSPAPI",
        "provider_bookmaker_key": "pinnacle+30", "mapping_version": 1,
        "bookmaker_code": "PINNACLE", "normalization_class": "SHARP",
        "effective_from": datetime(2026, 1, 1, tzinfo=UTC),
    }
    snapshot = [{
        "bookmaker_code": "PINNACLE", "source_system": "SHARP",
        "provider_bookmaker_mapping_id": 1, "as_of": "2026-12-01T08:00:00Z",
    }]
    report = mapping_provenance(snapshot, [mapping])
    assert report["status"] == "READY_WITH_MAPPING_PROVENANCE"
    assert report["mapped_rows"] == 1
    assert report["mapping_ids_present"] == 1
    bad = mapping_provenance(
        [{"bookmaker_code": "PINNACLE", "source_system": "OFFERED",
          "provider_bookmaker_mapping_id": 1, "as_of": "2026-12-01T08:00:00Z"}],
        [mapping])
    assert bad["class_mismatch_rows"] == 1
    assert bad["status"] == "MAPPING_PROVENANCE_DEFECT_OR_INCOMPLETE"
    unmapped = mapping_provenance(
        [{**snapshot[0], "provider_bookmaker_mapping_id": None,
          "bookmaker_code": "UNKNOWN"}], [mapping])
    assert unmapped["unmapped_rows"] == 1


def test_negative_evidence_requires_covering_successful_response():
    assert negative_evidence_valid({
        "classification": "REQUESTED_BOOK_ABSENT",
        "successful_covering_response": True, "returned_rows": 12,
        "requested_book_present": False}) == (True, "VALID_NEGATIVE_EVIDENCE")
    ok, reason = negative_evidence_valid({
        "classification": "REQUESTED_BOOK_ABSENT",
        "successful_covering_response": False, "returned_rows": 0,
        "requested_book_present": False})
    assert ok is False and "SUCCESSFUL_COVERING_RESPONSE" in reason
    ok, reason = negative_evidence_valid({"classification": "HTTP_404"})
    assert ok is False and "NOT_PROVEN" in reason


def test_price_volume_boundary_rejects_unbacked_increase():
    report = price_volume_boundary(
        before_qualified=1, after_qualified=1,
        original_time_executable_price_pairs=0)
    assert report["classification"] == "EVIDENCE_COMPLETENESS_ONLY_NO_VOLUME_INCREASE"
    assert report["price_qualified_volume_increased"] is False
    bad = price_volume_boundary(
        before_qualified=1, after_qualified=2,
        original_time_executable_price_pairs=0)
    assert bad["classification"] == "INVALID_VOLUME_INCREASE_WITHOUT_ORIGINAL_TIME_PRICES"
    assert bad["price_qualified_volume_increased"] is False


def test_delivery_settlement_correlation_and_duplicate_prevention():
    report = reconcile_delivery_settlement(
        decision_ids=[1, 2],
        delivery_events=[
            {"decision_id": 1, "state": "DELIVERED", "message_id": "m1"},
            {"decision_id": 1, "state": "DELIVERED", "message_id": "m1-dup"},
            {"decision_id": 2, "state": "PENDING"},
        ],
        settlement_events=[
            {"decision_id": 1, "settlement_status": "WON"},
            {"decision_id": 2, "settlement_status": "LOST"},
        ])
    assert report["delivered_decisions"] == 1
    assert report["settled_decisions"] == 2
    assert report["settled_without_delivered_receipt"] == [2]
    assert "duplicate delivered receipt for decision 1" in report["checks"]
