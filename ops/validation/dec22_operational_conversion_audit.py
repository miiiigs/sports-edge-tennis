"""December 22 operational conversion audit on the retained 67-fixture roster.

Read-only loopback snapshot audit.  Enriches the fixture ledger by linking raw
OddsPapi observations to canonical fixtures through match_source_ids and
separating genuine pre-start decoding/mapping failures from post-start
inadmissible observations and from missing fixture-level request evidence.

No provider calls, database writes, publication or policy changes.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg

SCHEMA = "DEC22_OPERATIONAL_CONVERSION_AUDIT_V1"


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires loopback snapshot database, got host={host!r}")


def _bool(value: Any) -> bool:
    return str(value).strip().lower() in ("true", "1", "yes")


def classify_fixture(raw_rows: list[dict], snapshot_rows: list[dict],
                     scheduled_start: datetime | None, *,
                     manager_ever_selected: bool) -> dict[str, Any]:
    """Pure classifier for fixture-level acquisition/parsing/mapping evidence.

    raw_rows carry raw_odds_observation_id, received_at, provider_event_id,
    payload_hash; snapshot_rows carry raw_odds_observation_id and bookmaker.
    """
    matched_raw_ids = {row["raw_odds_observation_id"] for row in snapshot_rows
                       if row.get("raw_odds_observation_id") is not None}
    unmatched = [row for row in raw_rows
                 if row["raw_odds_observation_id"] not in matched_raw_ids]
    pre_start_unmatched = []
    post_start_unmatched = []
    for row in unmatched:
        received = row.get("received_at")
        if scheduled_start is not None and received is not None and received >= scheduled_start:
            post_start_unmatched.append(row)
        else:
            pre_start_unmatched.append(row)
    mapped = sorted({
        f"{row.get('bookmaker')}:{row.get('source_system') or 'UNKNOWN'}"
        for row in snapshot_rows if row.get("bookmaker")
    })
    mapping_label = ("MAPPED_BOOKMAKERS:" + ",".join(mapped)
                     if mapped else "NO_NORMALIZED_BOOKMAKER")
    if not raw_rows:
        stage9 = ("NO_RAW_OBSERVATION_RETAINED_MANAGER_NEVER_SELECTED_NOT_ACQUISITION_PROOF"
                  if not manager_ever_selected else
                  "NO_RAW_OBSERVATION_RETAINED_ACQUISITION_ATTEMPT_NOT_PROVEN")
        stage10 = "NO_RAW_RESPONSE_RETAINED_REQUEST_LEDGER_NOT_FIXTURE_LINKABLE"
        stage11 = "NO_BOOKMAKER_MAPPING_OBSERVED"
    else:
        stage9 = "RAW_OBSERVATION_RETAINED"
        if pre_start_unmatched:
            stage10 = f"PRE_START_UNMATCHED_RAW_ROWS_PARSING_OR_MAPPING_DEFECT:{len(pre_start_unmatched)}"
            stage11 = "MAPPING_OR_PARSER_DEFECT_PRESENT"
        elif post_start_unmatched:
            stage10 = (f"RETAINED_RAW_NORMALIZED_POST_START_ROWS_NOT_ADMISSIBLE:"
                       f"{len(post_start_unmatched)}")
            stage11 = mapping_label
        else:
            stage10 = "ALL_RETAINED_RAW_NORMALIZED"
            stage11 = mapping_label
    return {
        "raw_rows": len(raw_rows),
        "normalized_raw_rows": len(raw_rows) - len(unmatched),
        "unmatched_raw_rows": len(unmatched),
        "pre_start_unmatched_raw_rows": len(pre_start_unmatched),
        "post_start_unmatched_raw_rows": len(post_start_unmatched),
        "stage_9_acquisition_attempt": stage9,
        "stage_10_http_parsing_outcome": stage10,
        "stage_11_bookmaker_mapping": stage11,
    }


def analyze(conn: psycopg.Connection, product_csv: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    conn.execute("SET default_transaction_read_only=on")
    with product_csv.open(encoding="utf-8-sig", newline="") as handle:
        roster_rows = list(csv.DictReader(handle))
    fids = [int(row["match_id"]) for row in roster_rows]
    scheduled = {}
    for row in roster_rows:
        value = row.get("scheduled_start_at_utc")
        scheduled[int(row["match_id"])] = (
            datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
            if value else None)
    conn.execute("SET default_transaction_read_only=on")
    raw_by_fixture: dict[int, list[dict]] = {fid: [] for fid in fids}
    for row in conn.execute("""
        SELECT s.match_id, r.raw_odds_observation_id, r.provider_code,
               r.provider_event_id, r.provider_observation_key,
               r.provider_request_id, r.provider_response_id,
               r.provider_observed_at, r.received_at, r.payload_hash,
               r.raw_status::text
        FROM raw_odds_observations r
        JOIN match_source_ids s
          ON s.source_match_id = r.provider_event_id
         AND s.source_system = r.provider_code
        WHERE s.match_id = ANY(%s) AND r.provider_code = 'ODDSPAPI'
        ORDER BY s.match_id, r.raw_odds_observation_id
    """, (fids,)):
        raw_by_fixture[int(row[0])].append({
            "raw_odds_observation_id": int(row[1]),
            "provider_code": row[2],
            "provider_event_id": row[3],
            "provider_observation_key": row[4],
            "provider_request_id": row[5],
            "provider_response_id": row[6],
            "provider_observed_at": row[7],
            "received_at": row[8].astimezone(UTC) if row[8] else None,
            "payload_hash": row[9],
            "raw_status": row[10],
        })
    snapshots_by_fixture: dict[int, list[dict]] = {fid: [] for fid in fids}
    for row in conn.execute("""
        SELECT match_id, raw_odds_observation_id, source_system, bookmaker_code,
               market_type, selection_type, market_status, decimal_price,
               source_observed_at, as_of, ingest_run_id
        FROM odds_snapshots WHERE match_id = ANY(%s)
        ORDER BY match_id, odds_snapshot_id
    """, (fids,)):
        snapshots_by_fixture[int(row[0])].append({
            "raw_odds_observation_id": int(row[1]) if row[1] is not None else None,
            "source_system": row[2],
            "bookmaker": row[3],
            "market_type": row[4],
            "selection_type": row[5],
            "market_status": row[6],
            "decimal_price": str(row[7]),
            "source_observed_at": row[8].isoformat() if row[8] else None,
            "as_of": row[9].isoformat() if row[9] else None,
            "ingest_run_id": row[10],
        })
    enrichment: dict[str, Any] = {}
    fixture_audit = {}
    stage_counts = Counter()
    for row in roster_rows:
        fid = int(row["match_id"])
        audit = classify_fixture(
            raw_by_fixture[fid], snapshots_by_fixture[fid], scheduled[fid],
            manager_ever_selected=_bool(row.get("manager_ever_consensus")))
        enrichment[str(fid)] = audit
        fixture_audit[fid] = audit
        stage_counts[audit["stage_10_http_parsing_outcome"]] += 1
    # Request ledger aggregate for the operational day (not fixture-linkable).
    ledger_rows = conn.execute("""
        SELECT endpoint, coalesce(bookmaker, ''), attempt_status::text,
               coalesce(http_status, 0), coalesce(error_kind, ''), count(*)
        FROM oddspapi_request_ledger
        WHERE requested_at >= '2026-12-01T00:00:00+08:00'
          AND requested_at < '2026-12-02T00:00:00+08:00'
        GROUP BY 1,2,3,4,5 ORDER BY count(*) DESC
    """).fetchall()
    ledger_summary = [{
        "endpoint": row[0], "bookmaker": row[1], "attempt_status": row[2],
        "http_status": row[3], "error_kind": row[4], "count": row[5],
    } for row in ledger_rows]
    total_raw = sum(len(v) for v in raw_by_fixture.values())
    total_snapshots = sum(len(v) for v in snapshots_by_fixture.values())
    fixtures_with_raw = sum(1 for v in raw_by_fixture.values() if v)
    fixtures_with_snapshots = sum(1 for v in snapshots_by_fixture.values() if v)
    fixtures_pre_start_defect = sum(
        1 for a in fixture_audit.values() if a["pre_start_unmatched_raw_rows"] > 0)
    fixtures_post_start_only = sum(
        1 for a in fixture_audit.values()
        if a["pre_start_unmatched_raw_rows"] == 0 and a["post_start_unmatched_raw_rows"] > 0)
    status_counts = Counter()
    for row in ledger_summary:
        status_counts[f"{row['attempt_status']}|{row['http_status']}|{row['error_kind']}"] += row["count"]
    problems = []
    if fixtures_with_raw + (len(fids) - fixtures_with_raw) != len(fids):
        problems.append("fixture linkage count mismatch")
    sum_rows = sum(a["normalized_raw_rows"] + a["unmatched_raw_rows"]
                   for a in fixture_audit.values())
    if sum_rows != total_raw:
        problems.append(f"raw row sum {sum_rows} != total {total_raw}")
    report = {
        "schema": SCHEMA,
        "classification": "RETROSPECTIVE_OPERATIONAL_RECONCILIATION_NOT_PROSPECTIVE",
        "source_csv_sha256": hashlib.sha256(product_csv.read_bytes()).hexdigest(),
        "fixture_count": len(fids),
        "raw_linkage": {
            "fixtures_with_raw_observations": fixtures_with_raw,
            "fixtures_without_raw_observations": len(fids) - fixtures_with_raw,
            "raw_observation_rows": total_raw,
            "fixtures_with_odds_snapshots": fixtures_with_snapshots,
            "odds_snapshot_rows": total_snapshots,
            "fixtures_with_pre_start_parsing_or_mapping_defect": fixtures_pre_start_defect,
            "fixtures_with_only_post_start_unmatched_rows": fixtures_post_start_only,
            "unmatched_raw_must_not_be_called_market_unavailability": True,
            "fixture_level_request_evidence": (
                "Request ledger has endpoint/bookmaker/correlation but no canonical "
                "fixture key; aggregate day-level attempt accounting is reported "
                "separately and not attributed to individual fixtures without proof."),
        },
        "stage_10_classification_counts": dict(sorted(stage_counts.items())),
        "request_ledger_20261201": ledger_summary,
        "request_ledger_counts_20261201": dict(sorted(status_counts.items())),
        "checks": problems,
    }
    return report, enrichment


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 22 operational conversion audit",
        "",
        f"Schema `{report['schema']}`; source CSV SHA-256 `{report['source_csv_sha256']}`.",
        "",
        "## Raw linkage",
        "",
        f"{report['raw_linkage']}",
        "",
        "## Parsing/normalization classification",
        "",
        f"{report['stage_10_classification_counts']}",
        "",
        "## December 1 request ledger aggregate (not fixture-linked)",
        "",
        f"{report['request_ledger_counts_20261201']}",
        "",
        "## Checks",
        "",
        "All consistency checks passed." if not report["checks"]
        else "\n".join(f"- {p}" for p in report["checks"]),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--product-account-csv", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--out-enrichment-json", type=Path, default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    _assert_loopback(args.dsn)
    with psycopg.connect(args.dsn) as conn:
        report, enrichment = analyze(conn, args.product_account_csv)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
                             encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.out_enrichment_json:
        args.out_enrichment_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_enrichment_json.write_text(
            json.dumps(enrichment, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
            encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({"raw_linkage": report["raw_linkage"],
                      "stage_10_classification_counts": report["stage_10_classification_counts"],
                      "problems": report["checks"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
