"""Reconstruct the 67-fixture operational roster CSV from the retained loopback snapshot.

The original ``product_account_fixed_roster_20261215.csv`` bytes are not present
in the available workspace.  This deterministic reconstruction reads the
retained read-only loopback snapshot (prediction run 2876) and writes the columns
consumed by the December 22/28 audit and fixture-ledger scripts.  It refuses any
non-loopback database host and never writes to the snapshot database.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg

RUN_ID = 2876
AGENTS = {
    "a1": "AGENT_1_SURFACE_ELO",
    "a2": "AGENT_2_HIERARCHICAL_MARKOV",
    "a3": "AGENT_3_INTRANSITIVITY",
}
FIELDS = [
    "match_id", "tour", "tournament_name", "surface", "scheduled_start_at_utc",
    "roster_run_id", "match_version_id",
    "a1_first_status", "a1_first_reason", "a2_first_status", "a2_first_reason",
    "a3_first_status", "a3_first_reason",
    "manager_first_status", "manager_first_reason", "manager_ever_consensus",
    "manager_latest_reason", "raw_odds_observation_rows",
    "sharp_both_sides_open_snapshot", "odds_bookmakers",
    "sharp_snapshot_rows", "offered_snapshot_rows",
    "decision_rows", "bet_decision_rows", "published_decision_rows",
    "delivery_event_rows", "settlement_rows", "bet_and_published_decision_rows",
    "latest_decision_status", "latest_decision_reason", "settlement_statuses",
    "first_unsupported_stage", "first_unsupported_reason",
]
ORIGINAL_EXPECTED_SHA256 = "a0f471b094d747e4358fe090af5006812b6000f8f0a66905f4ee425c5e984f65"


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires loopback snapshot database, got host={host!r}")


def reconstruct(dsn: str) -> list[dict[str, Any]]:
    _assert_loopback(dsn)
    with psycopg.connect(dsn) as conn:
        conn.execute("SET default_transaction_read_only=on")
        fids = [int(r[0]) for r in conn.execute(
            "SELECT match_id FROM prediction_run_targets WHERE prediction_run_id=%s ORDER BY match_id",
            (RUN_ID,))]
        if len(fids) != 67:
            raise ValueError(f"expected 67 run-{RUN_ID} fixtures, got {len(fids)}")
        run_as_of = conn.execute(
            "SELECT as_of FROM prediction_runs WHERE prediction_run_id=%s", (RUN_ID,)).fetchone()[0]
        meta = {}
        for row in conn.execute("""
            SELECT DISTINCT ON (v.match_id)
                   v.match_id, v.match_version_id, v.match_start_at, v.tour_scope::text,
                   coalesce(v.surface::text, te.surface::text, '') AS surface,
                   tn.canonical_name
            FROM match_versions v
            JOIN matches m ON m.match_id = v.match_id
            JOIN tournament_editions te ON te.tournament_edition_id = m.tournament_edition_id
            JOIN tournaments tn ON tn.tournament_id = te.tournament_id
            WHERE v.match_id = ANY(%s) AND v.as_of <= %s
            ORDER BY v.match_id, v.as_of DESC, v.match_version_id DESC
        """, (fids, run_as_of)):
            meta[int(row[0])] = row
        first = {}
        for row in conn.execute("""
            SELECT match_id, agent_code::text, prediction_status::text,
                   abstain_reason_code, selection_side, win_probability
            FROM predictions WHERE prediction_run_id=%s
        """, (RUN_ID,)):
            first[(int(row[0]), row[1])] = row
        first_mgr = {}
        for row in conn.execute("""
            SELECT match_id, manager_status::text, reason_code::text
            FROM manager_consensus_results WHERE prediction_run_id=%s
        """, (RUN_ID,)):
            first_mgr[int(row[0])] = row
        latest_mgr = {}
        for row in conn.execute("""
            SELECT DISTINCT ON (match_id)
                   match_id, manager_status::text, reason_code::text
            FROM manager_consensus_results WHERE match_id = ANY(%s)
            ORDER BY match_id, created_at DESC, manager_consensus_result_id DESC
        """, (fids,)):
            latest_mgr[int(row[0])] = row
        ever_mgr = {int(r[0]) for r in conn.execute("""
            SELECT DISTINCT match_id FROM manager_consensus_results
            WHERE match_id = ANY(%s) AND manager_status='CONSENSUS'
        """, (fids,))}
        raw_counts = {}
        for row in conn.execute("""
            SELECT s.match_id, count(*)
            FROM raw_odds_observations r
            JOIN match_source_ids s ON s.source_match_id = r.provider_event_id
                                     AND s.source_system = r.provider_code
            WHERE s.match_id = ANY(%s) AND r.provider_code='ODDSPAPI'
            GROUP BY s.match_id
        """, (fids,)):
            raw_counts[int(row[0])] = int(row[1])
        books: dict[int, set[str]] = {}
        sharp_counts: dict[int, int] = {}
        offered_counts: dict[int, int] = {}
        sharp_both: dict[int, bool] = {}
        for row in conn.execute("""
            SELECT match_id, bookmaker_code, source_system,
                   count(*) FILTER (WHERE market_status='OPEN'),
                   count(distinct selection_type) FILTER (WHERE market_status='OPEN'
                       AND bookmaker_code='PINNACLE' AND source_system='SHARP')
            FROM odds_snapshots WHERE match_id = ANY(%s)
            GROUP BY match_id, bookmaker_code, source_system
            ORDER BY match_id, bookmaker_code, source_system
        """, (fids,)):
            fid = int(row[0])
            books.setdefault(fid, set()).add(f"{row[1]}:{row[2]}")
            if row[2] == "SHARP":
                sharp_counts[fid] = sharp_counts.get(fid, 0) + int(row[3])
                if int(row[4]) >= 2:
                    sharp_both[fid] = True
            else:
                offered_counts[fid] = offered_counts.get(fid, 0) + int(row[3])
        decision_rows: dict[int, list] = {}
        latest_decision = {}
        for row in conn.execute("""
            SELECT match_id, decision_id, decision_status::text, reason_code::text,
                   published_at
            FROM decisions WHERE match_id = ANY(%s)
            ORDER BY match_id, decision_id
        """, (fids,)):
            decision_rows.setdefault(int(row[0]), []).append(row)
            latest_decision[int(row[0])] = row
        settlements: dict[int, list[str]] = {}
        for row in conn.execute("""
            SELECT d.match_id, ds.settlement_status::text
            FROM decision_settlements ds JOIN decisions d ON d.decision_id = ds.decision_id
            WHERE d.match_id = ANY(%s)
            ORDER BY d.match_id, ds.decision_id
        """, (fids,)):
            settlements.setdefault(int(row[0]), []).append(row[1])
        conn.rollback()
    rows = []
    for fid in fids:
        version = meta[fid]
        a = {k: first.get((fid, code)) for k, code in AGENTS.items()}
        fm = first_mgr.get(fid)
        lm = latest_mgr.get(fid)
        first_status = fm[1] if fm else "MISSING"
        first_reason = fm[2] if fm else ""
        latest_reason = lm[2] if lm else first_reason
        ever = fid in ever_mgr
        dlist = decision_rows.get(fid, [])
        d = latest_decision.get(fid)
        latest_status = d[2] if d else ""
        latest_dec_reason = d[3] if d else ""
        published_rows = sum(1 for x in dlist if x[4] is not None)
        bet_rows = sum(1 for x in dlist if x[2] == "BET")
        settlement_statuses = sorted(set(settlements.get(fid, [])))
        raw_rows = raw_counts.get(fid, 0)
        if not ever:
            unsupported_stage = "MANAGER_SELECTION"
            unsupported_reason = latest_reason or first_reason
        elif raw_rows == 0:
            unsupported_stage = "BOOKMAKER_ACQUISITION"
            unsupported_reason = latest_dec_reason or first_reason
        elif published_rows > 0:
            unsupported_stage = "DELIVERY_RECEIPT_UNAVAILABLE"
            unsupported_reason = "NO_RETAINED_INDIVIDUAL_DELIVERY_RECEIPT"
        else:
            unsupported_stage = "PRICE_QUALIFICATION"
            unsupported_reason = latest_dec_reason or first_reason
        rows.append({
            "match_id": fid,
            "tour": version[3],
            "tournament_name": version[5],
            "surface": version[4],
            "scheduled_start_at_utc": version[2].isoformat().replace("+00:00", "Z"),
            "roster_run_id": RUN_ID,
            "match_version_id": version[1],
            "a1_first_status": a["a1"][2] if a["a1"] else "MISSING",
            "a1_first_reason": a["a1"][3] if a["a1"] and a["a1"][3] else "",
            "a2_first_status": a["a2"][2] if a["a2"] else "MISSING",
            "a2_first_reason": a["a2"][3] if a["a2"] and a["a2"][3] else "",
            "a3_first_status": a["a3"][2] if a["a3"] else "MISSING",
            "a3_first_reason": a["a3"][3] if a["a3"] and a["a3"][3] else "",
            "manager_first_status": first_status,
            "manager_first_reason": first_reason,
            "manager_ever_consensus": str(ever),
            "manager_latest_reason": latest_reason,
            "raw_odds_observation_rows": raw_rows,
            "sharp_both_sides_open_snapshot": str(bool(sharp_both.get(fid))),
            "odds_bookmakers": ",".join(sorted(books.get(fid, set()))),
            "sharp_snapshot_rows": sharp_counts.get(fid, 0),
            "offered_snapshot_rows": offered_counts.get(fid, 0),
            "decision_rows": len(dlist),
            "bet_decision_rows": bet_rows,
            "published_decision_rows": published_rows,
            "delivery_event_rows": 0,
            "settlement_rows": len(settlements.get(fid, [])),
            "bet_and_published_decision_rows": str(bool(bet_rows and published_rows)),
            "latest_decision_status": latest_status,
            "latest_decision_reason": latest_dec_reason,
            "settlement_statuses": ",".join(settlement_statuses),
            "first_unsupported_stage": unsupported_stage,
            "first_unsupported_reason": unsupported_reason,
        })
    return rows


def consistency_checks(rows: list[dict[str, Any]], expected: dict[str, Any]) -> list[str]:
    problems = []
    if len(rows) != 67:
        problems.append("row count is not 67")
    if len({row["match_id"] for row in rows}) != len(rows):
        problems.append("duplicate fixture ids")
    checks = {
        "raw_observation_rows": sum(int(r["raw_odds_observation_rows"]) for r in rows),
        "fixtures_with_raw": sum(1 for r in rows if int(r["raw_odds_observation_rows"]) > 0),
        "sharp_open_fixtures": sum(1 for r in rows if r["sharp_both_sides_open_snapshot"] == "True"),
        "decision_rows": sum(int(r["decision_rows"]) for r in rows),
        "bet_decision_rows": sum(int(r["bet_decision_rows"]) for r in rows),
        "published_decision_rows": sum(int(r["published_decision_rows"]) for r in rows),
        "settlement_rows": sum(int(r["settlement_rows"]) for r in rows),
    }
    for key, value in checks.items():
        if expected.get(key) is not None and int(expected[key]) != value:
            problems.append(f"{key}: got {value}, expected {expected[key]}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--out-csv", type=Path, required=True)
    parser.add_argument("--out-receipt", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    rows = reconstruct(args.dsn)
    problems = consistency_checks(rows, {
        "raw_observation_rows": 632, "fixtures_with_raw": 20,
        "sharp_open_fixtures": 20, "decision_rows": 2469,
        "bet_decision_rows": 7, "published_decision_rows": 7,
        "settlement_rows": 7,
    })
    args.out_csv.parent.mkdir(parents=True, exist_ok=True)
    with args.out_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    receipt = {
        "schema": "DEC20_RECONSTRUCTED_OPERATIONAL_ROSTER_V1",
        "classification": "DETERMINISTIC_RECONSTRUCTION_FROM_RETAINED_LOOPBACK_SNAPSHOT_NOT_ORIGINAL_CSV_BYTES",
        "source": "loopback retained snapshot copy, prediction run 2876, read-only transaction",
        "row_count": len(rows),
        "run_id": RUN_ID,
        "reconstructed_csv_sha256": hashlib.sha256(args.out_csv.read_bytes()).hexdigest(),
        "expected_original_csv_sha256": ORIGINAL_EXPECTED_SHA256,
        "original_bytes_present": False,
        "expected_aggregate_counts": {
            "raw_observation_rows": 632, "fixtures_with_raw": 20,
            "sharp_open_fixtures": 20, "decision_rows": 2469,
            "bet_decision_rows": 7, "published_decision_rows": 7,
            "settlement_rows": 7,
        },
        "checks": problems,
        "no_database_writes": True,
        "no_provider_calls": True,
    }
    args.out_receipt.parent.mkdir(parents=True, exist_ok=True)
    args.out_receipt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n",
                                encoding="utf-8")
    if args.check and problems:
        print(json.dumps(problems, indent=2))
        return 2
    print(json.dumps({"row_count": len(rows), "checks": problems,
                      "sha256": receipt["reconstructed_csv_sha256"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
