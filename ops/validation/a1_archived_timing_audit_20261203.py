"""Read-only archived A1 paired timing audit, not true-start/identity certification."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timedelta
from math import isfinite, log, log1p
from pathlib import Path


def clock(s):
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("naive clock")
    return t


def partition(row):
    cutoff, created, start = map(clock, (row["as_of"], row["prediction_created_at"], row["match_start_at"]))
    if cutoff >= start and created >= start:
        return "BOTH_AT_OR_AFTER_STORED_START"
    if cutoff >= start:
        return "AS_OF_AT_OR_AFTER_STORED_START"
    if created >= start:
        return "CREATED_AT_OR_AFTER_STORED_START"
    if created < cutoff:
        return "CREATED_BEFORE_AS_OF"
    return "BOTH_BEFORE_STORED_START"


def score(rows):
    n = len(rows)
    if not n:
        return {"n": 0}
    old = new = gain = loss = 0
    b0 = b1 = l0 = l1 = 0.
    for row in rows:
        p, q = float(row["p1_original"]), float(row["p1_corrected"])
        if not all(isfinite(x) and 0 < x < 1 for x in (p, q)):
            raise ValueError("non-interior archived probability")
        winner = int(row["winner_side"])
        if winner not in (1, 2):
            raise ValueError("invalid winner orientation")
        a, b = int(row["correct_original"]), int(row["correct_corrected"])
        # Reconcile stored directional selections to correctness, rather than
        # quietly reclassifying a tied probability or source orientation.
        if any(int(row[k]) not in (1,2) for k in ("side_original","side_corrected")):
            raise ValueError("invalid selected side")
        if a != int(int(row["side_original"]) == winner) or b != int(int(row["side_corrected"]) == winner):
            raise ValueError("archived correctness inconsistent")
        y = int(winner == 1)
        old += a
        new += b
        gain += b > a
        loss += b < a
        b0 += (p-y)**2
        b1 += (q-y)**2
        l0 -= y*log(p)+(1-y)*log1p(-p)
        l1 -= y*log(q)+(1-y)*log1p(-q)
    return {"n":n,"original_correct":old,"corrected_correct":new,"net":new-old,
            "gain":gain,"loss":loss,"unchanged":n-gain-loss,
            "brier_original":b0/n,"brier_corrected":b1/n,
            "logloss_original":l0/n,"logloss_corrected":l1/n}


def audit(path):
    raw = path.read_bytes()
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows or len({int(r["match_id"]) for r in rows}) != len(rows):
        raise ValueError("empty or duplicate fixture register")
    groups = defaultdict(list)
    for row in rows:
        groups[partition(row)].append(row)
    accepted = groups["BOTH_BEFORE_STORED_START"]
    early = [r for r in accepted if
             clock(r["match_start_at"]) - max(clock(r["as_of"]), clock(r["prediction_created_at"])) >= timedelta(minutes=30)]
    strata = defaultdict(list)
    early_strata = defaultdict(list)
    for row in early:
        early_strata[row["tour"]+"/"+(row["surface"] or "UNKNOWN")].append(row)
    for row in accepted:
        strata[row["tour"]+"/"+(row["surface"] or "UNKNOWN")].append(row)
    return {
        "source_git_blob_sha1":hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest(),
        "source_sha256":hashlib.sha256(raw).hexdigest(),
        "classification":"RETROSPECTIVE_STORED_SCHEDULE_TIMING_ONLY",
        "strict_identity_verified":False,"actual_start_verified":False,
        "feature_visibility_verified":False,"production_promotion":False,
        "all":score(rows),"cohorts":{k:score(v) for k,v in sorted(groups.items())},
        "both_clocks_at_least_30min_before_stored_start":score(early),
        "early_tour_surface":{k:score(v) for k,v in sorted(early_strata.items())},
        "stored_baseline_correct_reported":1973,
        "reconstructed_baseline_correct":score(accepted)["original_correct"],
        "stored_baseline_reconciled":False,
        "flagged_422_register_verified":False,
        "market_475_exception_crosswalk_verified":False,
        "timing_eligible_tour_surface":{k:score(v) for k,v in sorted(strata.items())},
        "timing_exception_ids":{k:[int(r["match_id"]) for r in v] for k,v in sorted(groups.items()) if k!="BOTH_BEFORE_STORED_START"},
    }


def compare_selective_archive(path):
    """Re-score the pinned selected archive against an overall-Elo control.

    Stored schedule timing is not actual start, original visibility or delivery.
    The confidence screen is the existing November research rule, not a fit.
    """
    raw = path.read_bytes()
    blob = hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    if blob != "59b7be92c47b68f58b783254d46480cd4518a428":
        raise ValueError("unexpected selective archive")
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 3223 or len({r["match_id"] for r in rows}) != 3223:
        raise ValueError("invalid fixture register")
    accepted = [r for r in rows if partition(r) == "BOTH_BEFORE_STORED_START"]
    early = [r for r in accepted if
             clock(r["match_start_at"]) - max(clock(r["as_of"]), clock(r["prediction_created_at"])) >= timedelta(minutes=30)]
    november = [r for r in accepted if r["date"].startswith("2026-11") and
                float(r["confidence_corrected"]) >= 0.668233]

    def paired(group):
        a = score(group)
        e_correct = stored = 0
        brier = ll = 0.0
        for r in group:
            y = int(int(r["winner_side"]) == 1)
            p = 1 / (1 + 10 ** ((float(r["overall_rating_corrected_p2"]) -
                                float(r["overall_rating_corrected_p1"])) / 400))
            e_correct += int((1 if p >= 0.5 else 2) == int(r["winner_side"]))
            stored += int(int(r["stored_side"]) == int(r["winner_side"]))
            brier += (p-y)**2
            ll -= y*log(p)+(1-y)*log1p(-p)
        return {**a, "stored_correct":stored, "overall_elo_correct":e_correct,
                "overall_elo_brier":brier/len(group), "overall_elo_logloss":ll/len(group)}

    return {"archive_blob":blob, "classification":"RETROSPECTIVE_STORED_SCHEDULE_ONLY",
            "production_promotion":False, "actual_start_verified":False,
            "feature_visibility_verified":False,
            "timing_excluded":len(rows)-len(accepted), "all":paired(rows),
            "timing_eligible":paired(accepted), "early_30":paired(early),
            "early_main":paired([r for r in early if r["qualifying_flag"] == "False"]),
            "november_frozen_selection":paired(november)}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv",type=Path)
    parser.add_argument("--selective-control", action="store_true", help="Re-score pinned selective archive with overall Elo")
    args=parser.parse_args()
    result=compare_selective_archive(args.csv) if args.selective_control else audit(args.csv)
    print(json.dumps(result,sort_keys=True,indent=2))
