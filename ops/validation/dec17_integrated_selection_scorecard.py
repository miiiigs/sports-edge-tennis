"""Offline decision-layer scorecard on byte-bound P06 original forecasts.

Preserves v1 policy, original decisions, and fixed, previously inspected
research cutoffs. Native Manager replay uses original ballots, NOT new model
predictions or executable bookmaker prices. Never connects to a database or
provider. No per-fixture rows are emitted; aggregate evidence only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from pathlib import Path

from sports_edge_tennis.agents.contracts import AGENT_PROBABILITY_REPRESENTATIONS, PREDICTIVE_AGENT_CODES
from sports_edge_tennis.manager.consensus import evaluate_consensus
from sports_edge_tennis.manager.contracts import ManagerPolicyV1

EXPECTED = {
    "roster.jsonl": "01e85039548e570309b9e25114c05e6a2286caa751de44ee364b579951566b2b",
    "issues.jsonl": "53283010f1ac2f02d3fe5b28284d7691bc5721aacc6a8465b153d4c4e8ae0e59",
    "grades.jsonl": "d360f2ba3597cbae393f2d47b922d47897189b245ab4558a2907863e667eeeb9",
}
CANDIDATE = "41ab593688671f4dab11b149f85a6a98631f24b8"
WHEEL_SHA256 = "104ee7b957c95c896af2f4d419cef955cf7032756f81ef4c190ab0a8017456e4"
A1 = "AGENT_1_SURFACE_ELO"
A2 = "AGENT_2_HIERARCHICAL_MARKOV"
A3 = "AGENT_3_INTRANSITIVITY"
A1_FLOOR = Decimal("0.692287")
FALLBACK_FLOOR = Decimal("0.6478905")
SPLIT = datetime(2026, 11, 14, tzinfo=UTC)
GRADE_CUTOFF = datetime(2026, 12, 13, tzinfo=UTC)
POLICY = ManagerPolicyV1(
    manager_policy_version_id=1, policy_key="tennis_manager_consensus", policy_version="v1",
    three_agent_max_probability_spread=Decimal("0.080000"),
    agent3_abstention_max_probability_spread=Decimal("0.060000"),
    min_active_agent_probability=Decimal("0.500000"), allow_agent3_abstention=True,
)

@dataclass(frozen=True)
class FrozenVote:
    # Structural adapter for the fields native evaluate_consensus actually uses.
    # P06 does not carry prediction IDs, per-agent version metadata, or original
    # representation column; no fake persisted record is constructed.
    agent_code: str
    prediction_status: str
    selection_side: int | None
    win_probability: Decimal | None
    probability_representation: str | None

@dataclass(frozen=True)
class Pick:
    side: int
    confidence: Decimal

def ts(v: str) -> datetime:
    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("naive timestamp")
    return dt.astimezone(UTC)

def load_bound(path: Path) -> dict[int, dict]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED[path.name]:
        raise ValueError(f"input digest mismatch: {path.name}")
    return index_unique(json.loads(x) for x in raw.splitlines() if x.strip())

def index_unique(rows) -> dict[int, dict]:
    result = {}
    for row in rows:
        fid = row["fixture_id"]
        if type(fid) is not int or fid <= 0 or fid in result:
            raise ValueError("invalid or duplicate fixture identity")
        result[fid] = row
    return result

def vote(agent: str, body: dict) -> FrozenVote:
    status = body.get("status")
    if status == "ABSTAINED":
        if body.get("side") is not None or body.get("confidence") is not None:
            raise ValueError("abstention carries numerical vote")
        return FrozenVote(agent, status, None, None, None)
    if status != "PREDICTED" or type(body.get("side")) is not int or body["side"] not in (1, 2):
        raise ValueError("invalid or missing numerical ballot")
    p = Decimal(str(body["confidence"]))
    if not p.is_finite() or not Decimal("0.5") <= p <= 1:
        raise ValueError("invalid selected-side confidence")
    return FrozenVote(agent, status, body["side"], p, AGENT_PROBABILITY_REPRESENTATIONS[agent])

def p_one(v: FrozenVote) -> Decimal | None:
    if v.prediction_status != "PREDICTED":
        return None
    with localcontext() as ctx:
        ctx.prec = 60
        return v.win_probability if v.selection_side == 1 else 1-v.win_probability

def threshold_pick(p: Decimal | None, floor: Decimal) -> Pick | None:
    if p is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 60
        confidence = max(p, 1-p)
        return Pick(1 if p > Decimal("0.5") else 2, confidence) if confidence >= floor and p != Decimal("0.5") else None

def research_picks(votes: dict[str, FrozenVote]) -> dict[str, Pick | None]:
    if set(votes) != set(PREDICTIVE_AGENT_CODES):
        raise ValueError("incomplete ballot packet")
    a, b = p_one(votes[A1]), p_one(votes[A2])
    if votes[A3].prediction_status != "ABSTAINED":
        raise ValueError("P06 fixed A1/A2 fallback does not define active A3 branch")
    with localcontext() as ctx:
        ctx.prec = 60
        # Explicit A2 abstention permits the documented original A1 fallback.
        pool = None if a is None else (a if b is None and votes[A2].prediction_status == "ABSTAINED" else (a+b)/2 if b is not None else None)
    return {"fixed_a1": threshold_pick(a, A1_FLOOR), "fixed_raw_fallback": threshold_pick(pool, FALLBACK_FLOOR)}

def stored_pick(manager: dict) -> Pick | None:
    status = manager.get("status")
    if status == "NO_BET" and manager.get("side") is None and manager.get("confidence") is None:
        return None
    if status != "CONSENSUS" or type(manager.get("side")) is not int or manager["side"] not in (1, 2) or manager.get("reason") != "NONE":
        raise ValueError("invalid original Manager decision")
    p = Decimal(str(manager["confidence"]))
    if not p.is_finite() or not Decimal("0.5") <= p <= 1:
        raise ValueError("invalid Manager confidence")
    return Pick(manager["side"], p)

def replay(issue: dict, votes: dict[str, FrozenVote]):
    if issue["policy_version"] != "v1":
        raise ValueError("non-v1 issue; original policy not supported")
    result = evaluate_consensus(tuple(votes.values()), match_id=issue["fixture_id"], prediction_run_id=issue["run_id"], policy=POLICY, as_of=ts(issue["as_of"]))
    pick = Pick(result.selected_side, result.consensus_probability) if result.manager_status == "CONSENSUS" else None
    return (result.manager_status, result.reason_code, pick)

def present_grade(grade: dict | None, lock: datetime) -> int | None:
    if grade is None or grade["status"] != "COMPLETED":
        return None
    if type(grade.get("winner_side")) is not int or grade["winner_side"] not in (1, 2):
        return None
    known = ts(grade["known_at"])
    return grade["winner_side"] if lock < known <= GRADE_CUTOFF else None

def losses(pick: Pick, winner: int) -> tuple[float, float]:
    y = int(pick.side == winner)
    p = float(pick.confidence)
    safe = min(max(p, 1e-15), 1-1e-15)
    return (p-y)**2, -(y*math.log(safe)+(1-y)*math.log1p(-safe))

def rate(a: int, b: int):
    return a/b if b else None

def score(rows: list[dict], arm: str):
    selected = [r for r in rows if r[arm] is not None]
    graded = [r for r in selected if r["winner"] is not None]
    correct = sum(r[arm].side == r["winner"] for r in graded)
    l = [losses(r[arm], r["winner"]) for r in graded]
    return {"eligible": len(rows), "selected": len(selected), "coverage": rate(len(selected), len(rows)),
            "graded_completed": len(graded), "correct": correct, "incorrect": len(graded)-correct,
            "ungraded_selected": len(selected)-len(graded), "accuracy": rate(correct,len(graded)),
            "brier_selected": sum(x[0] for x in l)/len(l) if l else None,
            "log_loss_selected": sum(x[1] for x in l)/len(l) if l else None}

def compare(rows: list[dict], arm: str, baseline: str="stored_manager"):
    groups = {"retained":[], "added":[], "removed":[], "neither":[]}
    for row in rows:
        a,b = row[baseline],row[arm]
        groups["retained" if a and b else "added" if b else "removed" if a else "neither"].append(row)
    out = {}
    for key, rg in groups.items():
        graded = [r for r in rg if r["winner"] is not None]
        out[key] = {"fixtures":len(rg), "completed":len(graded),
                    "baseline":score(rg,baseline), "comparison":score(rg,arm)}
    retained = groups["retained"]
    graded = [r for r in retained if r["winner"] is not None]
    before_wrong_after_right = sum(r[baseline].side != r["winner"] and r[arm].side == r["winner"] for r in graded)
    before_right_after_wrong = sum(r[baseline].side == r["winner"] and r[arm].side != r["winner"] for r in graded)
    out["shared_side_changes"] = sum(r[baseline].side != r[arm].side for r in retained)
    out["shared_wrong_to_right"] = before_wrong_after_right
    out["shared_right_to_wrong"] = before_right_after_wrong
    out["added_original_manager_reasons"] = {
        reason: {"fixtures":len(rr), "graded":score(rr,arm)["graded_completed"], "correct":score(rr,arm)["correct"]}
        for reason in sorted({r["manager_reason"] for r in groups["added"]})
        for rr in [[r for r in groups["added"] if r["manager_reason"] == reason]]
    }
    base, alternative = score(rows,baseline),score(rows,arm)
    out["net_selected"] = alternative["selected"]-base["selected"]
    out["net_correct"] = alternative["correct"]-base["correct"]
    out["net_incorrect"] = alternative["incorrect"]-base["incorrect"]
    assert sum(g["fixtures"] for k,g in out.items() if k in groups) == len(rows)
    assert out["net_selected"] == len(groups["added"])-len(groups["removed"])
    assert out["net_correct"] == out["added"]["comparison"]["correct"]-out["removed"]["baseline"]["correct"]+before_wrong_after_right-before_right_after_wrong
    return out

def analyze(roster: dict, issues: dict, grades: dict) -> dict:
    if set(roster) != set(issues) or not set(grades) <= set(roster):
        raise ValueError("unmatched source membership")
    rows, exclusions = [], Counter()
    mismatches, confidence_mismatches, full_replay, anomalies = 0, 0, 0, 0
    reasons = Counter()
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        if issue["players"] != fixture["players"] or (grade is not None and grade["players"] != fixture["players"]):
            raise ValueError("player orientation mismatch")
        if not isinstance(fixture["players"], list) or len(fixture["players"]) != 2 or fixture["players"][0] == fixture["players"][1]:
            raise ValueError("invalid ordered player identity")
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        if asof > lock:
            raise ValueError("information cutoff after original lock")
        if type(issue["run_id"]) is not int or issue["run_id"] <= 0:
            raise ValueError("invalid original run binding")
        votes = {a:vote(a,b) for a,b in issue["votes"].items()}
        if set(votes) != set(PREDICTIVE_AGENT_CODES):
            raise ValueError("incomplete ballot packet")
        original = stored_pick(issue["stored_manager"])
        status, reason, current = replay(issue,votes)
        full_replay += 1
        matches = (status,reason,current.side if current else None) == (issue["stored_manager"]["status"],issue["stored_manager"]["reason"],original.side if original else None)
        mismatches += not matches
        confidence_mismatches += bool(original and current and original.confidence != current.confidence)
        if lock > start-timedelta(minutes=30):
            exclusions["lock_less_than_30_minutes_before_retained_start"] += 1
            continue
        winner = present_grade(grade,lock)
        if winner is not None and ts(grade["known_at"]) < start:
            anomalies += 1  # retained-start anomalies are reported, not silently dropped
        r = {"period":"earlier" if lock < SPLIT else "later", "tour":fixture["tour"],
             "winner":winner, "manager_reason":issue["stored_manager"]["reason"],"stored_manager":original,
             "native_v1_replay":current, **research_picks(votes)}
        rows.append(r)
        reasons[r["manager_reason"]] += 1
    subsets = {"all":rows,"earlier":[r for r in rows if r["period"]=="earlier"],"later":[r for r in rows if r["period"]=="later"]}
    arms = ("stored_manager","native_v1_replay","fixed_a1","fixed_raw_fallback")
    return {
        "schema":"DEC17_INTEGRATED_SELECTION_SCORECARD_V1",
        "classification":"PREVIOUSLY_INSPECTED_HISTORICAL_DECISION_LAYER_ONLY",
        "source_hashes":EXPECTED,
        "candidate_expected":CANDIDATE,
        "candidate_wheel_expected_sha256":WHEEL_SHA256,
        "python":platform.python_version(),
        "cutoffs":{"minimum_lead_minutes":30,"period_split":SPLIT.isoformat(),"grade_cutoff":GRADE_CUTOFF.isoformat(),"a1_floor":str(A1_FLOOR),"fallback_floor":str(FALLBACK_FLOOR)},
        "population":{"roster":len(roster),"issues":len(issues),"grades":len(grades),"eligible":len(rows),
                      "completed_eligible":sum(r["winner"] is not None for r in rows),"excluded":dict(exclusions),
                      "retained_grade_before_scheduled_start_anomalies":anomalies,"manager_reason_counts":dict(sorted(reasons.items()))},
        "native_replay_all_original_issues":{"replayed":full_replay,"status_reason_side_mismatches":mismatches,"selected_confidence_mismatches_exact_decimal":confidence_mismatches},
        "subsets":{name:{"eligible":len(rr),"completed":sum(r["winner"] is not None for r in rr),
                       "arms":{arm:score(rr,arm) for arm in arms},
                       "vs_stored_manager":{arm:compare(rr,arm) for arm in arms[1:]}} for name,rr in subsets.items()},
        "product_stages":{"model_picks":None,"executable_price_qualification":None,"publication":None,"delivery":None,"roi":None,"reason":"P06 has no original executable prices, offers/sharp pair binding, decision or delivery ledger, customer fills or commercial settlement."},
        "boundaries":{"full_model_replay":False,"current_production_policy_claim":False,"new_prospective_validation":False,"policy_changed":False,"provider_calls":0,"database_calls":0,
                      "note":"The original ballot representation is mapped to canonical contract for native evaluation. No per-agent original history/config snapshot or proprietary rows are reconstructed. Candidate code identity requires external verification of installed wheel; expected hashes are not self-attestation."},
    }

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--p06-dir",type=Path,required=True)
    ap.add_argument("--out",type=Path,required=True)
    args=ap.parse_args()
    report=analyze(*(load_bound(args.p06_dir/f"{k}.jsonl") for k in ("roster","issues","grades")))
    with args.out.open("x",encoding="utf-8",newline="\n") as file:
        json.dump(report,file,indent=2,sort_keys=True,allow_nan=False)
        file.write("\n")
    for part in ("all","later"):
        r=report["subsets"][part]
        print(part,r["eligible"],r["completed"])
        for arm,values in r["arms"].items():
            print(arm,values["selected"],values["graded_completed"],values["correct"],values["accuracy"])
    print("native replay", report["native_replay_all_original_issues"])

if __name__ == "__main__":
    main()
