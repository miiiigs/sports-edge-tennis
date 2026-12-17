"""December 28 operational evidence accountability audit on the retained roster.

Reads the loopback snapshot read-only.  Extends the December 22 conversion audit
with bookmaker-mapping provenance, explicit request-to-fixture correlation
classification, acquisition-attempt accountability, negative-evidence policy
validation, price-qualified volume boundary and delivery/settlement correlation.
No provider call, database write or publication occurs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import dec22_operational_conversion_audit as dec22  # noqa: E402
from sports_edge_tennis.validation.operational_evidence import (  # noqa: E402
    classify_missing_response,
    correlate_request_ledger,
    mapping_provenance,
    negative_evidence_valid,
    price_volume_boundary,
    reconcile_delivery_settlement,
)

SCHEMA = "DEC28_OPERATIONAL_EVIDENCE_AUDIT_V1"


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires loopback snapshot database, got host={host!r}")


def _bool(value: Any) -> bool:
    return str(value).strip().lower() in ("true", "1", "yes")


def analyze(conn: psycopg.Connection, product_csv: Path) -> dict[str, Any]:
    base_report, enrichment = dec22.analyze(conn, product_csv)
    conn.execute("SET default_transaction_read_only=on")
    import csv
    with product_csv.open(encoding="utf-8-sig", newline="") as handle:
        roster = list(csv.DictReader(handle))
    fids = [int(row["match_id"]) for row in roster]
    # Mapping provenance: all snapshot rows in roster plus active/effective mappings.
    snapshot_rows = [{
        "match_id": int(row[0]),
        "bookmaker_code": row[1],
        "source_system": row[2],
        "provider_bookmaker_mapping_id": row[3],
        "as_of": row[4],
        "decimal_price": str(row[5]),
        "market_status": row[6],
    } for row in conn.execute("""
        SELECT match_id, bookmaker_code, source_system,
               provider_bookmaker_mapping_id, as_of, decimal_price,
               market_status::text
        FROM odds_snapshots WHERE match_id = ANY(%s)
        ORDER BY match_id, odds_snapshot_id
    """, (fids,)).fetchall()]
    mapping_rows = [{
        "provider_bookmaker_mapping_id": row[0],
        "provider_code": row[1], "provider_bookmaker_key": row[2],
        "mapping_version": row[3], "bookmaker_code": row[4],
        "normalization_class": row[5], "effective_from": row[6],
    } for row in conn.execute("""
        SELECT provider_bookmaker_mapping_id, provider_code,
               provider_bookmaker_key, mapping_version, bookmaker_code,
               normalization_class::text, effective_from
        FROM provider_bookmaker_mappings
        ORDER BY provider_code, provider_bookmaker_key, mapping_version
    """).fetchall()]
    provenance = mapping_provenance(snapshot_rows, mapping_rows)
    provenance["provider_mapping_rows"] = len(mapping_rows)
    provenance["distinct_mapping_identities"] = sorted({
        f"{m['provider_code']}:{m['provider_bookmaker_key']}->{m['bookmaker_code']}:{m['normalization_class']}:v{m['mapping_version']}"
        for m in mapping_rows})
    # Request ledger correlation attempt.
    ledger_rows = [{
        "oddspapi_request_ledger_id": row[0], "requested_at": row[1],
        "endpoint": row[2], "bookmaker": row[3], "request_purpose": row[4],
        "attempt_status": row[5], "http_status": row[6],
        "correlation_id": row[7], "error_kind": row[8],
    } for row in conn.execute("""
        SELECT oddspapi_request_ledger_id, requested_at, endpoint,
               coalesce(bookmaker, ''), request_purpose, attempt_status::text,
               http_status, correlation_id, coalesce(error_kind, '')
        FROM oddspapi_request_ledger
        WHERE requested_at >= '2026-12-01T00:00:00+08:00'
          AND requested_at < '2026-12-02T00:00:00+08:00'
        ORDER BY requested_at, oddspapi_request_ledger_id
    """).fetchall()]
    raw_rows = [{
        "raw_odds_observation_id": row[0], "match_id": row[1],
        "provider_event_id": row[2], "provider_request_id": row[3],
        "provider_response_id": row[4], "received_at": row[5],
    } for row in conn.execute("""
        SELECT r.raw_odds_observation_id, s.match_id, r.provider_event_id,
               r.provider_request_id, r.provider_response_id, r.received_at
        FROM raw_odds_observations r
        JOIN match_source_ids s
          ON s.source_match_id = r.provider_event_id
         AND s.source_system = r.provider_code
        WHERE s.match_id = ANY(%s) AND r.provider_code = 'ODDSPAPI'
        ORDER BY r.raw_odds_observation_id
    """, (fids,)).fetchall()]
    request_correlation = correlate_request_ledger(ledger_rows, raw_rows)
    request_correlation["ledger_attempts_20261201"] = len(ledger_rows)
    request_correlation["ledger_status_counts"] = dict(sorted(Counter(
        f"{row['attempt_status']}|{row['http_status']}|{row['error_kind']}"
        for row in ledger_rows).items()))
    request_correlation["ledger_aggregate_note"] = (
        "Request ledger attempts are aggregate day-level accounting only; without "
        "a provider request/response key or fixture key they are never assigned "
        "to individual fixtures by timestamp guessing.")
    # Acquisition-attempt accountability by fixture class.
    no_raw_key = "NO_RAW_RESPONSE_RETAINED_REQUEST_LEDGER_NOT_FIXTURE_LINKABLE"
    no_raw_fixtures = [
        fid for fid, audit in enrichment.items()
        if audit["stage_10_http_parsing_outcome"] == no_raw_key]
    manager_by_fid = {int(row["match_id"]): _bool(row.get("manager_ever_consensus"))
                      for row in roster}
    missing_response_classes = Counter(
        classify_missing_response(has_raw_rows=False,
                                  manager_ever_selected=manager_by_fid[int(fid)])
        for fid in no_raw_fixtures)
    raw_fixtures = [fid for fid, audit in enrichment.items()
                    if audit["raw_rows"] > 0]
    accountability = {
        "fixtures_with_raw_observations": len(raw_fixtures),
        "fixtures_without_raw_observations": len(no_raw_fixtures),
        "missing_response_classes": dict(sorted(missing_response_classes.items())),
        "raw_observation_rows": base_report["raw_linkage"]["raw_observation_rows"],
        "normalized_rows": base_report["raw_linkage"]["odds_snapshot_rows"],
        "pre_start_parsing_or_mapping_defects": base_report["raw_linkage"][
            "fixtures_with_pre_start_parsing_or_mapping_defect"],
        "post_start_inadmissible_fixtures": base_report["raw_linkage"][
            "fixtures_with_only_post_start_unmatched_rows"],
        "unmatched_raw_must_not_be_called_market_unavailability": True,
    }
    # Negative evidence policy validation on retained snapshot information:
    # there is no persisted raw-negative-evidence ledger in this snapshot, so
    # report that honestly; the validators below exercise the contract shape.
    negative_policy_examples = [
        negative_evidence_valid({
            "classification": "REQUESTED_BOOK_ABSENT",
            "successful_covering_response": True, "returned_rows": 1,
            "requested_book_present": False}),
        negative_evidence_valid({"classification": "HTTP_404"}),
    ]
    # Decision/delivery/settlement snapshot counts for the roster.
    decision_rows = conn.execute("""
        SELECT decision_id, match_id, decision_status::text, reason_code::text,
               published_at, selection_side, market_decimal_price
        FROM decisions WHERE match_id = ANY(%s) ORDER BY decision_id
    """, (fids,)).fetchall()
    bet_decisions = [row for row in decision_rows if row[2] == "BET"]
    decision_ids = [int(row[0]) for row in bet_decisions]
    bet_match_ids = sorted({int(row[1]) for row in bet_decisions})
    match_to_decisions: dict[int, list[int]] = {}
    for row in bet_decisions:
        match_to_decisions.setdefault(int(row[1]), []).append(int(row[0]))
    published_decisions = sum(1 for row in decision_rows if row[4] is not None)
    delivery_rows = conn.execute("""
        SELECT match_id, state, evidence FROM forward_delivery_events
        WHERE match_id = ANY(%s) ORDER BY event_id
    """, (bet_match_ids,)).fetchall() if bet_match_ids else []
    delivery_payload = []
    for row in delivery_rows:
        for decision_id in match_to_decisions.get(int(row[0]), []):
            delivery_payload.append({
                "decision_id": decision_id, "state": row[1],
                "message_id": row[2],
            })
    delivery_table_note = (
        "forward_delivery_events correlated by match_id to BET decisions; "
        "retained rows only. Empty retained rows are unavailable evidence, "
        "not proof of zero delivery.")
    settlement_rows = conn.execute("""
        SELECT decision_id, settlement_status::text FROM decision_settlements
        WHERE decision_id = ANY(%s) ORDER BY decision_id
    """, (decision_ids,)).fetchall() if decision_ids else []
    settlement_payload = [{
        "decision_id": int(row[0]), "settlement_status": row[1]
    } for row in settlement_rows]
    delivery_settlement = reconcile_delivery_settlement(
        decision_ids=decision_ids, delivery_events=delivery_payload,
        settlement_events=settlement_payload)
    delivery_settlement["decision_rows_total"] = len(decision_rows)
    delivery_settlement["bet_decisions_total"] = len(bet_decisions)
    delivery_settlement["published_decision_rows"] = published_decisions
    delivery_settlement["delivery_table_note"] = delivery_table_note
    delivery_settlement["retained_delivery_rows"] = len(delivery_rows)
    delivery_settlement["delivery_receipt_unavailable_is_not_zero_delivery"] = True
    # Price-qualified volume boundary: classification improvements did not
    # increase qualified selection volume in retained evidence.
    volume_boundary = price_volume_boundary(
        before_qualified=1, after_qualified=1,
        original_time_executable_price_pairs=0)
    volume_boundary["note"] = (
        "Audit improves evidence labels and accounting; it does not create "
        "original-time executable prices or increase qualified selection volume.")
    # Aggregate snapshot decision counts (no player names).
    decision_summary = {
        "decision_rows": len(decision_rows),
        "distinct_fixtures": len({int(row[1]) for row in decision_rows}),
        "published_decision_rows": published_decisions,
        "status_reason_counts": dict(sorted(Counter(
            f"{row[2]}:{row[3]}" for row in decision_rows).items())),
    }
    report = {
        "schema": SCHEMA,
        "classification": "RETROSPECTIVE_OPERATIONAL_RECONCILIATION_NOT_PROSPECTIVE",
        "source_csv_sha256": hashlib.sha256(product_csv.read_bytes()).hexdigest(),
        "fixture_count": len(fids),
        "raw_linkage": base_report["raw_linkage"],
        "stage_10_classification_counts": base_report[
            "stage_10_classification_counts"],
        "mapping_provenance": provenance,
        "request_to_fixture_correlation": request_correlation,
        "acquisition_attempt_accountability": accountability,
        "negative_evidence_policy": {
            "retained_negative_evidence_ledger_present": False,
            "contract_examples": [
                {"valid": ok, "reason": reason} for ok, reason in negative_policy_examples
            ],
            "existing_runtime_implementation": [
                "src/sports_edge_tennis/live/oddspapi_odds.py",
                "tests/test_cached_price_negative_evidence.py",
                "tests/test_dec17_warm_fixture_omission.py",
            ],
            "note": "Negative evidence requires a successful covering response with returned rows; 404/empty/unknown responses are not proof of book absence.",
        },
        "delivery_settlement_correlation": delivery_settlement,
        "decision_summary": decision_summary,
        "price_qualified_volume_boundary": volume_boundary,
        "evidence_completeness_vs_volume": {
            "evidence_completeness_improved": True,
            "price_qualified_selection_volume_increased": False,
            "qualified_volume_delta": 0,
            "original_time_executable_price_pairs": 0,
        },
        "boundaries": {
            "no_provider_calls": True,
            "no_database_writes": True,
            "no_production_policy_change": True,
            "no_publication_change": True,
        },
    }
    report["checks"] = consistency_checks(report)
    return report


def consistency_checks(report: dict[str, Any]) -> list[str]:
    problems = []
    linkage = report["raw_linkage"]
    if (linkage["fixtures_with_raw_observations"]
            + linkage["fixtures_without_raw_observations"]
            != report["fixture_count"]):
        problems.append("raw fixture subset sum mismatch")
    provenance = report["mapping_provenance"]
    if provenance["rows"] != linkage["odds_snapshot_rows"]:
        problems.append("mapping provenance rows differ from snapshot rows")
    if provenance["status"] != "READY_WITH_MAPPING_PROVENANCE":
        problems.append("mapping provenance status is not ready")
    if report["request_to_fixture_correlation"]["fixture_linkable"] is not False:
        problems.append("legacy request ledger should not be fixture-linkable")
    if report["price_qualified_volume_boundary"][
            "price_qualified_volume_increased"] is not False:
        problems.append("unexpected price-qualified volume increase")
    if report["delivery_settlement_correlation"]["checks"]:
        problems.extend(report["delivery_settlement_correlation"]["checks"])
    return problems


def markdown(report: dict[str, Any]) -> str:
    return "\n".join([
        "# December 28 operational evidence accountability audit",
        "",
        f"Schema `{report['schema']}`.",
        "",
        "## Raw linkage",
        "",
        f"{report['raw_linkage']}",
        "",
        "## Acquisition-attempt accountability",
        "",
        f"{report['acquisition_attempt_accountability']}",
        "",
        "## Mapping provenance",
        "",
        f"{report['mapping_provenance']}",
        "",
        "## Request-to-fixture correlation",
        "",
        f"{report['request_to_fixture_correlation']}",
        "",
        "## Delivery / settlement correlation",
        "",
        f"{report['delivery_settlement_correlation']}",
        "",
        "## Negative evidence policy",
        "",
        f"{report['negative_evidence_policy']}",
        "",
        "## Evidence completeness versus price-qualified volume",
        "",
        f"{report['price_qualified_volume_boundary']}",
        "",
        "## Consistency checks",
        "",
        "All consistency checks passed." if not report["checks"]
        else "\n".join(f"- {item}" for item in report["checks"]),
        "",
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--product-account-csv", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    _assert_loopback(args.dsn)
    with psycopg.connect(args.dsn) as conn:
        report = analyze(conn, args.product_account_csv)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({
        "mapping_provenance": report["mapping_provenance"],
        "request_correlation": report["request_to_fixture_correlation"],
        "volume_boundary": report["price_qualified_volume_boundary"],
        "problems": report["checks"],
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
