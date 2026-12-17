"""Offline original-run price evidence crosswalk; never substitutes later prices."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import localcontext
from pathlib import Path

from dec17_integrated_selection_scorecard import (
    A1, A2, EXPECTED, SPLIT, load_bound, p_one, present_grade, research_picks, stored_pick, ts, vote,
)

PRICE_HASHES = {
    "november.csv": "0a127d4f7a3f14f2b3f1fe952ddaa9b5fbd3e58e9e3a57bbe0a691622dc26c43",
    "survivor_501_reconciliation.csv": "4a5b2633fefc83edbf308ddd9c9aca54a426de3a84f98c8e03d52a8506d00055",
    "direct_decision_lineage.csv": "cc8dc092b7f5b4707db80235b8c102d40cd32f30bdbf3f92341bef597e7f8cea",
    "named_prices.json": "f5789ec80d064f539b6d8081050da8fe18ba1a74dc73b4b54af37127625b7455",
}
ARMS = ("original_manager", "fixed_a1", "fixed_raw_fallback")


def bound_bytes(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PRICE_HASHES[path.name]:
        raise ValueError(f"archive digest mismatch: {path.name}")
    return raw


def csv_rows(path):
    return list(csv.DictReader(io.StringIO(bound_bytes(path).decode("utf-8-sig"))))


def unique_by_id(rows, column):
    out = {}
    for row in rows:
        fid = int(row[column])
        if fid <= 0 or fid in out:
            raise ValueError(f"invalid/duplicate fixture in {column}")
        out[fid] = row
    return out


def classify_price(issue, diag):
    """Return evidence class, exact-run flag and exact-cutoff flag.

    Exact diagnostic row is not enough: the archive lacks a bound executable
    bookmaker pair and an original market decision even when run/time match.
    """
    if diag is None:
        return "no_diagnostic_fixture", False, False
    same_run = int(diag["run"]) == issue["run_id"]
    same_cutoff = ts(diag["cutoff"]) == ts(issue["as_of"])
    if not diag["market"]:
        return ("same_run_and_cutoff_no_composite" if same_run and same_cutoff
                else "other_run_or_cutoff_no_composite"), same_run, same_cutoff
    inferred = diag.get("observation_time_inferred")
    if inferred and ts(inferred) > ts(issue["locked_at"]):
        return "composite_after_original_lock", same_run, same_cutoff
    return "composite_unbound_or_clock_unknown", same_run, same_cutoff


def analyze(roster, issues, grades, diagnostic, survivors, direct, named):
    if set(roster) != set(issues) or not set(grades) <= set(roster):
        raise ValueError("original report membership mismatch")
    diag_by = unique_by_id(diagnostic, "match")
    survivor_by = unique_by_id(survivors, "match_id")
    direct_by = defaultdict(list)
    for row in direct:
        direct_by[int(row["match_id"])].append(row)
    named_ids = {int(row["canonical_match_id_production"]) for row in named
                 if row.get("bookmaker") and len(row.get("prices") or {}) == 2}
    rows = []
    for fid, issue in sorted(issues.items()):
        fixture = roster[fid]
        grade = grades.get(fid)
        if (issue["players"] != fixture["players"] or
                grade is not None and grade["players"] != fixture["players"]):
            raise ValueError("original ordered participants disagree")
        lock, cutoff = ts(issue["locked_at"]), ts(issue["as_of"])
        if cutoff > lock:
            raise ValueError("original cutoff after lock")
        d = diag_by.get(fid)
        stage, same_run, same_cutoff = classify_price(issue, d)
        winner = present_grade(grade, lock)
        votes = {agent: vote(agent, body) for agent, body in issue["votes"].items()}
        picks = {"original_manager": stored_pick(issue["stored_manager"]), **research_picks(votes)}
        a1, a2 = p_one(votes[A1]), p_one(votes[A2])
        with localcontext() as context:
            context.prec = 60
            pool = None if a1 is None else (a1 if a2 is None else (a1+a2)/2)
        inferred_delay = ((ts(d["observation_time_inferred"]) - lock).total_seconds()
                          if stage == "composite_after_original_lock" else None)
        sv = survivor_by.get(fid)
        row = {
            "eligible": lock <= ts(fixture["scheduled_start"])-timedelta(minutes=30),
            "later": lock >= SPLIT, "tour": fixture["tour"], "winner": winner,
            "stage": stage, "picks": picks, "exact_run": same_run, "exact_cutoff": same_cutoff,
            "p_a1": a1, "p_a2": a2, "p_raw_fallback": pool,
            "first_lock_matches": bool(d and d["first_lock"] and ts(d["first_lock"]) == lock),
            "diagnostic_binding_unknown": bool(d and d["binding"] == "unknown"),
            "diagnostic_pair_unknown": bool(d and d["fresh_pair"] == "unknown"),
            "diagnostic_fixture": d is not None, "survivor_fixture": sv is not None,
            "survivor_same_diagnostic_prediction": bool(sv and d and sv["prediction_id"] == d["prediction"]),
            "named_isolated_fixture": fid in named_ids,
            "direct_fixture": fid in direct_by, "direct_rows": len(direct_by[fid]),
            "direct_rows_later_than_lock": sum(ts(r["as_of"]) > lock for r in direct_by[fid]),
            "direct_rows_published_later_than_lock": sum(
                bool(r["published_at"]) and ts(r["published_at"]) > lock for r in direct_by[fid]),
            "direct_rows_bet": sum(r["status"] == "BET" for r in direct_by[fid]),
            "delay_seconds": inferred_delay,
        }
        rows.append(row)

    def summarize(rr):
        flags = ("diagnostic_fixture","exact_run","exact_cutoff","first_lock_matches",
                 "diagnostic_binding_unknown","diagnostic_pair_unknown","survivor_fixture",
                 "survivor_same_diagnostic_prediction","named_isolated_fixture","direct_fixture",
                 "direct_rows","direct_rows_later_than_lock","direct_rows_published_later_than_lock","direct_rows_bet")
        delays = [r["delay_seconds"] for r in rr if r["delay_seconds"] is not None]
        return {
            "fixtures": len(rr),
            "price_evidence_classes": dict(sorted(Counter(r["stage"] for r in rr).items())),
            **{k: sum(r[k] for r in rr) for k in flags},
            "exact_run_and_cutoff": sum(r["exact_run"] and r["exact_cutoff"] for r in rr),
            "minimum_inferred_composite_delay_after_lock_seconds": min(delays) if delays else None,
            "original_executable_price_rows_established_from_supplied_sources": 0,
            "original_qualification_count": None,
            "original_publication_count": None,
            "original_delivery_count": None,
            "commercial_return": None,
        }

    def matched_probability_scores(rr):
        paired = [r for r in rr if r["winner"] is not None
                  and r["p_a1"] is not None and r["p_raw_fallback"] is not None]
        active = [r for r in paired if r["p_a2"] is not None]

        def measure(data, key):
            if not data:
                return {"n": 0, "brier": None, "log_loss": None, "correct_direction": 0, "ties": 0}
            values = [(float(r[key]), int(r["winner"] == 1)) for r in data]
            clipped = [(min(max(p,1e-15),1-1e-15), y) for p,y in values]
            return {"n": len(data),
                    "brier": sum((p-y)**2 for p,y in values)/len(values),
                    "log_loss": sum(-(y*math.log(p)+(1-y)*math.log1p(-p)) for p,y in clipped)/len(values),
                    "correct_direction": sum(p != 0.5 and (p > 0.5) == bool(y) for p,y in values),
                    "ties": sum(p == 0.5 for p,_ in values)}

        def comparison(data, keys):
            scores = {key: measure(data, key) for key in keys}
            a, b = scores["p_a1"], scores["p_raw_fallback"]
            return {"scores": scores,
                    "raw_fallback_minus_a1_brier": b["brier"]-a["brier"] if data else None,
                    "raw_fallback_minus_a1_log_loss": b["log_loss"]-a["log_loss"] if data else None,
                    "raw_fallback_minus_a1_correct_direction": b["correct_direction"]-a["correct_direction"]}
        return {"all_completed_with_a1": comparison(paired, ("p_a1","p_raw_fallback")),
                "both_agents_predicted": comparison(active, ("p_a1","p_a2","p_raw_fallback")),
                "a2_explicit_abstention_fallback_completed": len(paired)-len(active),
                "classification":"paired probability losses on the same original completed fixtures, not a selection or ROI rule"}

    groups = {"retained_all": rows, "eligible": [r for r in rows if r["eligible"]],
              "later_eligible": [r for r in rows if r["eligible"] and r["later"]]}
    for tour in sorted({r["tour"] for r in rows}):
        groups[f"eligible_{tour}"] = [r for r in rows if r["eligible"] and r["tour"] == tour]
    report = {}
    for group, rr in groups.items():
        arm_reports = {}
        for arm in ARMS:
            selected = [r for r in rr if r["picks"][arm] is not None]
            graded = [r for r in selected if r["winner"] is not None]
            correct = sum(r["picks"][arm].side == r["winner"] for r in graded)
            arm_reports[arm] = {**summarize(selected), "graded": len(graded), "correct": correct,
                                "incorrect": len(graded)-correct, "ungraded": len(selected)-len(graded)}
        report[group] = {"population": summarize(rr), "arms": arm_reports,
                         "matched_probability_scores": matched_probability_scores(rr)}
    return {
        "schema": "DEC17_ORIGINAL_PRICE_CROSSWALK_V1",
        "classification": "HISTORICAL_EVIDENCE_RECONCILIATION_NOT_NEW_BACKTEST_OR_ROI",
        "source_sha256": {**EXPECTED, **PRICE_HASHES},
        "source_counts": {"retained_roster": len(roster), "diagnostic_rows": len(diagnostic),
                          "survivor_rows": len(survivors), "decision_lineage_rows": len(direct),
                          "decision_lineage_fixtures": len(direct_by), "named_two_price_fixtures": len(named_ids)},
        "groups": report,
        "limits": [
            "Same fixture ID alone does not authenticate original run, match version, ordered sides or product decision.",
            "Composite probabilities and reconstructed timestamps are not executable quotes or actual supplier receipt.",
            "A later decision or publication cannot establish original Model Picks or delivery; missing remains unknown.",
            "Zero established executable original-price rows is a source evidence count, not zero historical market availability.",
            "No supplier or production database access; no threshold change, new strategy, or live performance claim.",
        ],
    }


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--p06-dir", type=Path, required=True)
    ap.add_argument("--price-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args=ap.parse_args()
    roster, issues, grades = [load_bound(args.p06_dir / (name+".jsonl"))
                              for name in ("roster","issues","grades")]
    diag, survivor, direct = [csv_rows(args.price_dir / name) for name in
                              ("november.csv","survivor_501_reconciliation.csv","direct_decision_lineage.csv")]
    named = json.loads(bound_bytes(args.price_dir / "named_prices.json"))["evidence"]
    result = analyze(roster, issues, grades, diag, survivor, direct, named)
    with args.out.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")
    for group in ("retained_all","eligible","later_eligible"):
        record=result["groups"][group]
        print(group, record["population"]["fixtures"], record["population"]["price_evidence_classes"])
        for arm, s in record["arms"].items():
            print(arm, s["fixtures"], s["graded"], s["correct"], s["price_evidence_classes"])


if __name__ == "__main__":
    main()
