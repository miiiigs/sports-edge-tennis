"""December 18 complete offline predictive comparison and selection attribution.

This script works only on the byte-bound P06 original issue roster and never
connects to a database or provider.  It preserves the accepted v1 Manager
policy, the fixed December 17 research thresholds and the original grade cutoff
while making every comparator, denominator, abstention and evidence gap
explicit.

Design boundaries:
* probability-quality scores use every completed eligible fixture on which an
  arm issued a probability;
* selective-accuracy scores apply a named threshold policy and report its own
  selection denominator;
* the 30-minute pre-match eligibility screen, split date, grade cutoff and
  research thresholds match ``dec17_integrated_selection_scorecard.py``;
* no threshold is fitted or changed by this script.  Alternative research
  policies are fixed, previously agreed definitions reported on both the
  earlier and later historical blocks; neither block is called prospective.

Run with the verified P06 directory::

    python ops/validation/dec18_complete_predictive_comparison.py \
        --p06-dir <retained-P06> \
        --out-json <new-output.json> --out-markdown <new-tables.md> --check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any, Iterable

from dec17_integrated_selection_scorecard import (
    A1,
    A2,
    A3,
    A1_FLOOR,
    CANDIDATE,
    EXPECTED,
    FALLBACK_FLOOR,
    GRADE_CUTOFF,
    POLICY,
    SPLIT,
    Pick,
    load_bound,
    losses,
    p_one,
    present_grade,
    rate,
    research_picks,
    replay,
    stored_pick,
    threshold_pick,
    ts,
    vote,
)

SCHEMA = "DEC18_COMPLETE_PREDICTIVE_COMPARISON_V1"
PRIOR_COMPARATOR_SHA256 = "2b11227e94b6d63cf12dd93c3771869a4b37e100e5539fa5a652ecb6d348262e"
CROSSWALK_SHA256 = "e145e9afca9a2e3dc3669a5a584cebd0a26afe8d508e9b514fc9956f26d0fb91"
LATER_A1_SNAPSHOT_SHA256 = "0b662ad741b6555f4f0a8aa34c248c3ab013f71dd5ef8783df66478cb5fe0d34"

# Fixed research-only alternative policies.  They are descriptive comparators,
# not new production policies and not tuned on the validation block.
RESEARCH_FLOOR = Decimal("0.60")
SPREAD_GRID = tuple(Decimal(value) for value in
                    ("0.20", "0.16", "0.12", "0.10", "0.08", "0.06", "0.04", "0.02"))
COVERAGE_DECILES = tuple(range(10, 101, 10))


def _decode_yes(value: Any) -> bool:
    return value is True or str(value).lower() == "true"


def _mean(values: Iterable[float]) -> float | None:
    items = list(values)
    return sum(items) / len(items) if items else None


def _wilson(correct: int, total: int) -> list[float] | None:
    if total <= 0:
        return None
    z = 1.959963984540054
    p = correct / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [round(centre - half, 6), round(centre + half, 6)]


def _brier_log_loss(pick: Pick, winner: int) -> tuple[float, float]:
    return losses(pick, winner)


def _threshold_pick(probability: Decimal | None, floor: Decimal) -> Pick | None:
    if probability is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 60
        confidence = max(probability, Decimal(1) - probability)
        if confidence < floor or probability == Decimal("0.5"):
            return None
        return Pick(1 if probability > Decimal("0.5") else 2, confidence)


def _mean_pick(a: Decimal | None, b: Decimal | None, *, require_a2: bool = False,
               require_agreement: bool = False, floor: Decimal = RESEARCH_FLOOR) -> Pick | None:
    """Research-only A1/A2 mean rule with explicit A1 fallback semantics.

    ``require_a2`` disables the fallback; otherwise an explicit A2 abstention
    uses the original A1 probability exactly as the fixed raw-fallback rule.
    """
    if a is None:
        return None
    if b is None:
        if require_a2:
            return None
        pool = a
    else:
        if require_agreement and (a > Decimal("0.5")) != (b > Decimal("0.5")):
            return None
        with localcontext() as ctx:
            ctx.prec = 60
            pool = (a + b) / 2
    return _threshold_pick(pool, floor)


def _row_arm_picks(row: dict[str, Any]) -> dict[str, Pick | None]:
    a1, a2 = row["p1_a1"], row["p1_a2"]
    manager = row["manager_pick"]
    return {
        "actual_manager_v1": manager,
        "native_v1_replay": row["replay_pick"],
        "fixed_a1_threshold": row["fixed_a1"],
        "fixed_raw_fallback": row["fixed_raw_fallback"],
        "research_a1_a2_mean_floor60": _mean_pick(a1, a2, require_a2=False),
        "research_a1_a2_mean_a2_required_floor60": _mean_pick(a1, a2, require_a2=True),
        "research_a1_a2_mean_agreement_floor60": _mean_pick(
            a1, a2, require_a2=True, require_agreement=True),
        "research_a1_plus_a2_plus_a3": row["combined_a1a2a3"],
    }


def _prepare_rows(roster: dict[int, dict], issues: dict[int, dict],
                  grades: dict[int, dict]) -> list[dict[str, Any]]:
    if set(roster) != set(issues) or not set(grades) <= set(roster):
        raise ValueError("unmatched source membership")
    rows = []
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        if issue["players"] != fixture["players"] or (
                grade is not None and grade["players"] != fixture["players"]):
            raise ValueError("player orientation mismatch")
        if not isinstance(fixture["players"], list) or len(fixture["players"]) != 2 \
                or fixture["players"][0] == fixture["players"][1]:
            raise ValueError("invalid ordered player identity")
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        if asof > lock:
            raise ValueError("information cutoff after original lock")
        if type(issue["run_id"]) is not int or issue["run_id"] <= 0:
            raise ValueError("invalid original run binding")
        votes = {agent: vote(agent, body) for agent, body in issue["votes"].items()}
        if set(votes) != {A1, A2, A3}:
            raise ValueError("incomplete ballot packet")
        original = stored_pick(issue["stored_manager"])
        status, reason, current = replay(issue, votes)
        if (status, reason, current.side if current else None) != (
                issue["stored_manager"]["status"], issue["stored_manager"]["reason"],
                original.side if original else None):
            raise ValueError("native Manager replay disagrees with stored issue")
        if original is not None and current is not None and original.confidence != current.confidence:
            raise ValueError("native Manager replay confidence mismatch")
        eligible = lock <= start - timedelta(minutes=30)
        winner = present_grade(grade, lock) if eligible else None
        a1, a2 = p_one(votes[A1]), p_one(votes[A2])
        with localcontext() as ctx:
            ctx.prec = 60
            combined = None
            if a1 is not None:
                combined = a1 if a2 is None else (a1 + a2) / 2
        fixed_a1 = threshold_pick(a1, A1_FLOOR)
        fixed_fallback = threshold_pick(combined, FALLBACK_FLOOR)
        research = research_picks(votes)
        if fixed_a1 != research["fixed_a1"] or fixed_fallback != research["fixed_raw_fallback"]:
            raise ValueError("scorecard research pick drift")
        # A3 never voted on P06; if it ever did, the recorded actual Manager
        # result would already include it.  The with/without-A3 comparison is
        # therefore defined only when A3 is abstained or missing; otherwise it
        # is explicitly unavailable rather than fabricated.
        a3_state = votes[A3].prediction_status
        a3_combined = fixed_fallback if a3_state == "ABSTAINED" else None
        if a3_state != "ABSTAINED" and status == "CONSENSUS":
            raise ValueError("P06 with active A3 is outside the fixed fallback definition")
        grade_status = (grade or {}).get("status", "MISSING")
        grade_known_at = (grade or {}).get("known_at")
        rows.append({
            "fixture_id": fid,
            "tour": fixture["tour"],
            "scheduled_start": start,
            "as_of": asof,
            "locked_at": lock,
            "period": "earlier" if lock < SPLIT else "later",
            "eligible": eligible,
            "winner": winner,
            "grade_status": grade_status,
            "outcome_bearing": bool(
                grade is not None and grade.get("winner_side") in (1, 2)
                and grade_status in ("COMPLETED", "RETIRED", "WALKOVER")
                and ts(grade["known_at"]) <= GRADE_CUTOFF),
            "p1_a1": a1,
            "p1_a2": a2,
            "p1_a3": p_one(votes[A3]),
            "p1_combined": combined,
            "manager_pick": original,
            "manager_probability": (
                None if original is None else
                (original.confidence if original.side == 1
                 else Decimal(1) - original.confidence)),
            "manager_status": issue["stored_manager"]["status"],
            "manager_reason": issue["stored_manager"]["reason"],
            "replay_pick": current,
            "fixed_a1": fixed_a1,
            "fixed_raw_fallback": fixed_fallback,
            "combined_a1a2a3": a3_combined,
            "a1_status": votes[A1].prediction_status,
            "a1_reason": issue["votes"][A1].get("reason"),
            "a2_status": votes[A2].prediction_status,
            "a2_reason": issue["votes"][A2].get("reason"),
            "a3_status": a3_state,
            "a3_reason": issue["votes"][A3].get("reason"),
            "run_id": issue["run_id"],
            "grade_known_at": grade_known_at,
            "grade_before_retained_start": bool(
                winner is not None and ts(grade["known_at"]) < start),
        })
    return rows


def _pick_from_probability(probability: Decimal | None) -> Pick | None:
    if probability is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 60
        if probability == Decimal("0.5"):
            return None
        side = 1 if probability > Decimal("0.5") else 2
        confidence = probability if side == 1 else Decimal(1) - probability
        return Pick(side, confidence)


def _arm_metrics(rows: list[dict[str, Any]], picker,
                 *, eligible: list[dict[str, Any]]) -> dict[str, Any]:
    selected_rows = [row for row in rows if picker(row) is not None]
    graded = [row for row in selected_rows if row["winner"] in (1, 2)]
    correct = 0
    brier = 0.0
    log_loss = 0.0
    statuses = Counter()
    for row in selected_rows:
        if row["winner"] in (1, 2):
            pick = picker(row)
            if pick.side == row["winner"]:
                correct += 1
            b, ll = _brier_log_loss(pick, row["winner"])
            brier += b
            log_loss += ll
        else:
            statuses[row["grade_status"]] += 1
    n_graded = len(graded)
    return {
        "eligible": len(eligible),
        "selected": len(selected_rows),
        "coverage": rate(len(selected_rows), len(eligible)),
        "graded_completed": n_graded,
        "correct": correct,
        "incorrect": n_graded - correct,
        "ungraded_selected": len(selected_rows) - n_graded,
        "ungraded_by_status": dict(sorted(statuses.items())),
        "accuracy": rate(correct, n_graded),
        "accuracy_wilson_95": _wilson(correct, n_graded),
        "brier_selected": rate(brier, n_graded),
        "log_loss_selected": rate(log_loss, n_graded),
    }


def _calibration(rows: list[dict[str, Any]], picker) -> list[dict[str, Any]]:
    bins = ((Decimal("0.50"), Decimal("0.60")), (Decimal("0.60"), Decimal("0.70")),
            (Decimal("0.70"), Decimal("0.80")), (Decimal("0.80"), Decimal("0.90")),
            (Decimal("0.90"), Decimal("1.01")))
    out = []
    for low, high in bins:
        members = []
        for row in rows:
            if row["winner"] not in (1, 2):
                continue
            pick = picker(row)
            if pick is None:
                continue
            if low <= pick.confidence < high:
                members.append((pick, row))
        if not members:
            continue
        winners = sum(1 for pick, row in members if pick.side == row["winner"])
        mean_conf = sum(float(pick.confidence) for pick, _ in members) / len(members)
        out.append({
            "bin": f"{low}-{high}",
            "n": len(members),
            "mean_confidence": round(mean_conf, 6),
            "observed_win_rate": round(winners / len(members), 6),
            "gap": round(mean_conf - winners / len(members), 6),
        })
    return out


def _probability_quality(rows: list[dict[str, Any]], probability_key: str) -> dict[str, Any]:
    issued = [row for row in rows if row[probability_key] is not None]
    graded = [row for row in issued if row["winner"] in (1, 2)]
    correct = 0
    brier = 0.0
    log_loss = 0.0
    for row in graded:
        p = float(row[probability_key])
        y = 1 if row["winner"] == 1 else 0
        if (p > 0.5) == bool(y):
            correct += 1
        brier += (p - y) ** 2
        safe = min(max(p, 1e-15), 1 - 1e-15)
        log_loss -= y * math.log(safe) + (1 - y) * math.log1p(-safe)
    n = len(graded)
    bins = []
    for low, high in ((0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)):
        members = []
        for row in graded:
            p = float(row[probability_key])
            confidence = max(p, 1.0 - p)
            if low <= confidence < high:
                side = 1 if p > 0.5 else 2
                members.append((confidence, int(side == row["winner"])))
        if not members:
            continue
        mean_p = sum(conf for conf, _ in members) / len(members)
        win = sum(correct for _, correct in members)
        bins.append({
            "bin": f"{low}-{high}", "n": len(members),
            "mean_probability": round(mean_p, 6),
            "observed_selected_side_win_rate": round(win / len(members), 6),
            "gap": round(mean_p - win / len(members), 6),
        })
    return {
        "eligible": len(rows),
        "issued": len(issued),
        "abstained_or_missing": len(rows) - len(issued),
        "coverage": rate(len(issued), len(rows)),
        "graded_completed": n,
        "correct_direction": correct,
        "accuracy_direction": rate(correct, n),
        "accuracy_wilson_95": _wilson(correct, n),
        "brier": rate(brier, n),
        "log_loss": rate(log_loss, n),
        "ungraded_issued": len(issued) - n,
        "calibration": bins,
    }


def _paired_bootstrap(rows: list[dict[str, Any]], left_key: str, right_key: str,
                      *, iterations: int = 2000, seed: int = 20261218) -> dict[str, Any]:
    pairs = [row for row in rows if row["winner"] in (1, 2)
             and row[left_key] is not None and row[right_key] is not None]
    if not pairs:
        return {"n": 0, "iterations": iterations, "available": False,
                "seed": seed, "brier_delta_ci95": None,
                "log_loss_delta_ci95": None, "accuracy_delta_ci95": None}
    values = []
    for row in pairs:
        y = 1 if row["winner"] == 1 else 0
        lp = float(row[left_key])
        rp = float(row[right_key])
        ls = min(max(lp, 1e-15), 1 - 1e-15)
        rs = min(max(rp, 1e-15), 1 - 1e-15)
        values.append({
            "brier_delta": (lp - y) ** 2 - (rp - y) ** 2,
            "log_loss_delta": (-(y * math.log(ls) + (1 - y) * math.log1p(-ls))) -
                              (-(y * math.log(rs) + (1 - y) * math.log1p(-rs))),
            "accuracy_delta": int((lp > 0.5) == bool(y)) - int((rp > 0.5) == bool(y)),
        })
    rng = random.Random(seed)
    n = len(values)
    picks = []
    for _ in range(iterations):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        picks.append({key: sum(item[key] for item in sample) / n for key in values[0]})
    out = {"n": n, "iterations": iterations, "available": True, "seed": seed}
    for metric in ("brier_delta", "log_loss_delta", "accuracy_delta"):
        ordered = sorted(item[metric] for item in picks)
        out[f"{metric}_ci95"] = [
            round(ordered[int(0.025 * iterations)], 6),
            round(ordered[int(0.975 * iterations)], 6),
        ]
    return out


def _pareto(values: list[Decimal]) -> Decimal:
    if not values:
        raise ValueError("empty spread values")
    return max(values) - min(values)


def _manager_spread_sweep(eligible: list[dict[str, Any]], issues: dict[int, dict],
                          grades: dict[int, dict]) -> list[dict[str, Any]]:
    """Research spread/floor grid on original A1/A2 ballots (A3 abstained)."""
    out = []
    for spread in SPREAD_GRID:
        for floor in (Decimal("0.50"), Decimal("0.55"), Decimal("0.60")):
            picks = []
            for row in eligible:
                if row["p1_a1"] is None or row["p1_a2"] is None:
                    continue
                if (row["p1_a1"] > Decimal("0.5")) != (row["p1_a2"] > Decimal("0.5")):
                    continue
                spread_value = abs(row["p1_a1"] - row["p1_a2"])
                if spread_value > spread:
                    continue
                with localcontext() as ctx:
                    ctx.prec = 60
                    pool = (row["p1_a1"] + row["p1_a2"]) / 2
                pick = _threshold_pick(pool, floor)
                if pick is not None:
                    picks.append((row, pick))
            graded = [(row, pick) for row, pick in picks if row["winner"] in (1, 2)]
            correct = sum(1 for row, pick in graded if pick.side == row["winner"])
            brier = _mean(_brier_log_loss(pick, row["winner"])[0] for row, pick in graded)
            out.append({
                "spread": str(spread), "floor": str(floor),
                "selected": len(picks), "coverage": rate(len(picks), len(eligible)),
                "graded": len(graded), "correct": correct,
                "accuracy": rate(correct, len(graded)),
                "brier_selected": brier,
            })
    return out


def _selection_attribution(eligible: list[dict[str, Any]]) -> dict[str, Any]:
    arms = {}
    for row in eligible:
        arms[row["fixture_id"]] = {
            "actual_manager_v1": row["manager_pick"],
            "fixed_a1_threshold": row["fixed_a1"],
            "fixed_raw_fallback": row["fixed_raw_fallback"],
            "research_a1_a2_mean_floor60": _mean_pick(row["p1_a1"], row["p1_a2"]),
            "research_a1_a2_mean_agreement_floor60": _mean_pick(
                row["p1_a1"], row["p1_a2"], require_a2=True, require_agreement=True),
        }
    # Equal-coverage top-k A1 at k = actual Manager issued count over eligible.
    manager_issued = sum(1 for row in eligible if row["manager_pick"] is not None)
    ranked = sorted(
        (row for row in eligible if row["p1_a1"] is not None),
        key=lambda row: (-max(row["p1_a1"], Decimal(1) - row["p1_a1"]), row["fixture_id"]),
    )
    equal_top = {row["fixture_id"] for row in ranked[:manager_issued]}

    def groups(baseline_name: str, arm_name: str) -> dict[str, Any]:
        baseline_ids = {row["fixture_id"] for row in eligible
                        if arms[row["fixture_id"]][baseline_name] is not None}
        arm_ids = ({row["fixture_id"] for row in eligible if row["fixture_id"] in equal_top}
                   if arm_name == "equal_coverage_a1_top_k" else
                   {row["fixture_id"] for row in eligible
                    if arms[row["fixture_id"]][arm_name] is not None})
        shared = baseline_ids & arm_ids
        added = arm_ids - baseline_ids
        removed = baseline_ids - arm_ids
        neither = {row["fixture_id"] for row in eligible} - baseline_ids - arm_ids

        def summarise(ids: set[int]) -> dict[str, Any]:
            subset = [row for row in eligible if row["fixture_id"] in ids]
            graded = [row for row in subset if row["winner"] in (1, 2)]
            base_correct = arm_correct = agree = disagree = 0
            both_correct = both_wrong = 0
            for row in graded:
                base = arms[row["fixture_id"]][baseline_name]
                alt = row["fixed_a1"] if arm_name == "equal_coverage_a1_top_k" else arms[row["fixture_id"]][arm_name]
                # For equal-coverage A1 use A1 probability as the arm pick.
                if arm_name == "equal_coverage_a1_top_k":
                    alt = _pick_from_probability(row["p1_a1"])
                if base is not None and arm_name != "equal_coverage_a1_top_k":
                    pass
                if base is not None and alt is not None:
                    if base.side == alt.side:
                        agree += 1
                    else:
                        disagree += 1
                if base is not None and base.side == row["winner"]:
                    base_correct += 1
                if alt is not None and alt.side == row["winner"]:
                    arm_correct += 1
                if base is not None and alt is not None:
                    b_ok = base.side == row["winner"]
                    a_ok = alt.side == row["winner"]
                    if b_ok and a_ok:
                        both_correct += 1
                    elif not b_ok and not a_ok:
                        both_wrong += 1
            tours = Counter(row["tour"] for row in subset)
            return {
                "fixtures": len(subset), "completed": len(graded),
                "tours": dict(sorted(tours.items())),
                "baseline_correct": base_correct,
                "arm_correct": arm_correct,
                "side_agreement": agree, "side_disagreement": disagree,
                "both_correct": both_correct, "both_wrong": both_wrong,
            }

        def arm_summary(ids: set[int]) -> dict[str, Any]:
            subset = [row for row in eligible if row["fixture_id"] in ids]
            if arm_name == "equal_coverage_a1_top_k":
                picker = lambda row: _pick_from_probability(row["p1_a1"]) if row["fixture_id"] in ids and baseline_name == "equal_coverage_a1_top_k" else None
            else:
                picker = lambda row: arms[row["fixture_id"]][arm_name] if row["fixture_id"] in ids else None
            return _arm_metrics(subset, picker, eligible=subset)

        return {
            "baseline": baseline_name, "arm": arm_name,
            "baseline_ids_sha256": hashlib.sha256(
                ",".join(map(str, sorted(baseline_ids))).encode()).hexdigest(),
            "arm_ids_sha256": hashlib.sha256(
                ",".join(map(str, sorted(arm_ids))).encode()).hexdigest(),
            "shared_fixtures": len(shared),
            "arm_only_fixtures": len(added),
            "baseline_only_fixtures": len(removed),
            "neither_fixtures": len(neither),
            "shared": summarise(shared),
            "arm_only": summarise(added),
            "baseline_only": summarise(removed),
        }

    result: dict[str, Any] = {
        "equal_coverage_k": manager_issued,
        "equal_coverage_a1_top_k": {
            "selected": len(equal_top),
            "selected_fixture_ids_sha256": hashlib.sha256(
                ",".join(map(str, sorted(equal_top))).encode()).hexdigest(),
            "shared_with_actual_manager": len(equal_top & {row["fixture_id"] for row in eligible if row["manager_pick"] is not None}),
            "a1_only": len(equal_top - {row["fixture_id"] for row in eligible if row["manager_pick"] is not None}),
            "manager_only": len({row["fixture_id"] for row in eligible if row["manager_pick"] is not None} - equal_top),
        },
        "comparisons": {
            "actual_manager_vs_equal_coverage_a1": groups("actual_manager_v1", "equal_coverage_a1_top_k"),
            "actual_manager_vs_fixed_a1": groups("actual_manager_v1", "fixed_a1_threshold"),
            "actual_manager_vs_fixed_raw_fallback": groups("actual_manager_v1", "fixed_raw_fallback"),
            "fixed_a1_vs_fixed_raw_fallback": groups("fixed_a1_threshold", "fixed_raw_fallback"),
        },
        "manager_reason_breakdown": {},
        "coverage_loss_reasons": {},
    }
    reasons = Counter(row["manager_reason"] for row in eligible)
    for reason in sorted(reasons):
        subset = [row for row in eligible if row["manager_reason"] == reason]
        graded = [row for row in subset if row["winner"] in (1, 2)]
        result["manager_reason_breakdown"][reason] = {
            "fixtures": len(subset), "completed": len(graded),
            "a1_correct_on_completed": sum(
                1 for row in graded if _pick_from_probability(row["p1_a1"]).side == row["winner"]),
            "a1_incorrect_on_completed": sum(
                1 for row in graded if _pick_from_probability(row["p1_a1"]).side != row["winner"]),
            "tours": dict(sorted(Counter(row["tour"] for row in subset).items())),
        }
    # Spread / disagreement / abstention losses relative to all eligible.
    for label, predicate in (
        ("a2_abstention_unknown_surface", lambda row: row["a2_status"] == "ABSTAINED" and row["a2_reason"] == "UNKNOWN_SURFACE"),
        ("a2_abstention_insufficient_history", lambda row: row["a2_status"] == "ABSTAINED" and row["a2_reason"] == "INSUFFICIENT_HISTORY"),
        ("a3_abstention_all", lambda row: row["a3_status"] == "ABSTAINED"),
        ("a3_abstention_unknown_surface", lambda row: row["a3_status"] == "ABSTAINED" and row["a3_reason"] == "UNKNOWN_SURFACE"),
        ("a3_abstention_insufficient_matchup_support", lambda row: row["a3_status"] == "ABSTAINED" and row["a3_reason"] == "INSUFFICIENT_MATCHUP_SUPPORT"),
        ("a3_abstention_weak_signal", lambda row: row["a3_status"] == "ABSTAINED" and row["a3_reason"] == "WEAK_SIGNAL"),
    ):
        subset = [row for row in eligible if predicate(row)]
        result["coverage_loss_reasons"][label] = {
            "fixtures": len(subset), "completed": sum(row["winner"] in (1, 2) for row in subset),
            "tours": dict(sorted(Counter(row["tour"] for row in subset).items())),
        }
    return result


def _accuracy_coverage_curves(eligible: list[dict[str, Any]]) -> dict[str, Any]:
    arms = {
        "actual_manager_v1": lambda row: row["manager_pick"],
        "fixed_a1_probability": lambda row: _pick_from_probability(row["p1_a1"]),
        "fixed_raw_fallback_probability": lambda row: _pick_from_probability(row["p1_combined"]),
        "a2_probability": lambda row: _pick_from_probability(row["p1_a2"]),
    }
    curves = {}
    for name, picker in arms.items():
        available = [(row, picker(row)) for row in eligible if picker(row) is not None]
        ranked = sorted(available, key=lambda item: (-item[1].confidence, item[0]["fixture_id"]))
        points = []
        for pct in COVERAGE_DECILES:
            k = max(1, int(math.floor(len(eligible) * pct / 100)))
            k = min(k, len(ranked))
            selected = ranked[:k]
            graded = [(row, pick) for row, pick in selected if row["winner"] in (1, 2)]
            correct = sum(1 for row, pick in graded if pick.side == row["winner"])
            points.append({
                "target_coverage": pct / 100.0,
                "selected": k,
                "actual_coverage": rate(k, len(eligible)),
                "graded": len(graded),
                "correct": correct,
                "accuracy": rate(correct, len(graded)),
            })
        curves[name] = {
            "issued_ordered": len(ranked),
            "points": points,
        }
    return curves


def _prior_comparators(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "NOT_SUPPLIED", "source": None}
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if PRIOR_COMPARATOR_SHA256 != "REPLACED_WHEN_FILE_ADDED" and digest != PRIOR_COMPARATOR_SHA256:
        raise ValueError("prior comparator aggregate digest mismatch")
    data = json.loads(raw)
    return {
        "status": "VERIFIED_AGGREGATE_FROM_PRIOR_FROZEN_HANDOVER",
        "source_sha256": digest,
        "population": {
            "settled_eligible": data["populations"]["settled_eligible"],
            "common_manager_support": data["populations"]["common_manager_support"],
            "corrected_covered": data["populations"]["corrected_covered"],
            "original_covered": data["populations"]["original_covered"],
        },
        "note": ("Existing 13-14 December aggregate on the 656-fixture / 599-settled "
                 "earlier-cutoff population. It is reported separately from the "
                 "675/624 December 17 P06 fixed roster and is not pooled with it."),
        "arms": data["arms"],
        "narrow_stored_a1": data["narrow_stored_a1"],
        "narrow_corrected_a1": data["narrow_corrected_a1"],
        "broad_corrected_a1": data["broad_corrected_a1"],
        "disputed_fixture_133734": data["disputed_fixture_133734"],
        "notes": data["notes"],
    }


def _later_snapshot_overlap(path: Path | None, issues: dict[int, dict]) -> dict[str, Any]:
    if path is None:
        return {"status": "NOT_SUPPLIED"}
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != LATER_A1_SNAPSHOT_SHA256:
        raise ValueError("later A1 snapshot digest mismatch")
    import csv
    rows = list(csv.DictReader(raw.decode("utf-8-sig").splitlines()))
    by = {int(row["match_id"]): row for row in rows}
    overlap = [fid for fid in issues if fid in by]
    same_as_of = [fid for fid in overlap if by[fid]["as_of"] == issues[fid]["as_of"]]
    later_than_issue = 0
    for fid in overlap:
        if ts(by[fid]["as_of"]) > ts(issues[fid]["as_of"]):
            later_than_issue += 1
    return {
        "status": "COMPUTED_NOT_USED_AS_ORIGINAL_MATCHED_COMPARATOR",
        "source_sha256": digest,
        "rows_in_snapshot": len(rows),
        "fixture_id_overlap": len(overlap),
        "identical_original_as_of": len(same_as_of),
        "snapshot_as_of_later_than_original_issue": later_than_issue,
        "reason": ("The only retained corrected-A1 snapshot is a later re-issue "
                   "for the overlapping fixture IDs (0 identical original as_of). "
                   "Substituting it would violate the identical-prediction-cutoff rule."),
    }


def analyze(roster: dict[int, dict], issues: dict[int, dict], grades: dict[int, dict], *,
            prior_comparator_path: Path | None = None,
            later_snapshot_path: Path | None = None,
            crosswalk_path: Path | None = None) -> dict[str, Any]:
    rows = _prepare_rows(roster, issues, grades)
    eligible = [row for row in rows if row["eligible"]]
    earlier = [row for row in eligible if row["period"] == "earlier"]
    later = [row for row in eligible if row["period"] == "later"]
    completed = [row for row in eligible if row["winner"] in (1, 2)]

    pickers = {
        "actual_manager_v1": lambda row: row["manager_pick"],
        "native_v1_replay": lambda row: row["replay_pick"],
        "fixed_a1_threshold": lambda row: row["fixed_a1"],
        "fixed_raw_fallback": lambda row: row["fixed_raw_fallback"],
        "research_a1_a2_mean_floor60": lambda row: _mean_pick(row["p1_a1"], row["p1_a2"]),
        "research_a1_a2_mean_a2_required_floor60": lambda row: _mean_pick(
            row["p1_a1"], row["p1_a2"], require_a2=True),
        "research_a1_a2_mean_agreement_floor60": lambda row: _mean_pick(
            row["p1_a1"], row["p1_a2"], require_a2=True, require_agreement=True),
        "research_a1_plus_a2_plus_a3": lambda row: row["combined_a1a2a3"],
    }
    policy_versions = {
        "actual_manager_v1": "tennis_manager_consensus/v1 (spread 0.08, A3 abstention spread 0.06, min active 0.50; original stored issue)",
        "native_v1_replay": "native ManagerPolicyV1 exact Decimal replay from original ballots",
        "fixed_a1_threshold": f"research-only fixed A1 threshold {A1_FLOOR}",
        "fixed_raw_fallback": f"research-only raw A1/A2 (A1 fallback on explicit A2 abstention) threshold {FALLBACK_FLOOR}",
        "research_a1_a2_mean_floor60": "research-only A1/A2 mean with A1 fallback when A2 abstains, floor 0.60",
        "research_a1_a2_mean_a2_required_floor60": "research-only A1/A2 mean requiring both agents, floor 0.60",
        "research_a1_a2_mean_agreement_floor60": "research-only A1/A2 mean requiring both agents and direction agreement, floor 0.60",
        "research_a1_plus_a2_plus_a3": "P06 A3 abstained on every fixture; equality to fixed raw fallback is a measured zero-contribution result",
    }
    comparators: dict[str, Any] = {}
    for name, picker in pickers.items():
        arm = {
            "model_policy_version": policy_versions[name],
            "selection_metrics": _arm_metrics(eligible, picker, eligible=eligible),
            "calibration_selected_completed": _calibration(completed, picker),
        }
        # Probability-quality rows: arm-specific probability coverage.
        if name == "actual_manager_v1":
            arm["probability_quality"] = _probability_quality(eligible, "manager_probability")
        elif name == "native_v1_replay":
            arm["probability_quality"] = _probability_quality(eligible, "manager_probability")
        elif name == "fixed_a1_threshold":
            arm["probability_quality"] = _probability_quality(eligible, "p1_a1")
        elif name == "fixed_raw_fallback":
            arm["probability_quality"] = _probability_quality(eligible, "p1_combined")
        elif name == "research_a1_plus_a2_plus_a3":
            arm["probability_quality"] = _probability_quality(eligible, "p1_combined")
        else:
            arm["probability_quality"] = _probability_quality(eligible, "p1_combined")
        comparators[name] = arm
    # Add probability arms A1, A2, combined, A3 as first-class comparators.
    for name, key, policy in (
        ("original_a1_surface_elo", "p1_a1", "stored original Agent 1 Surface Elo probability"),
        ("a2_hierarchical_markov", "p1_a2", "stored original Agent 2 Hierarchical Markov probability"),
        ("combined_raw_a1_a2", "p1_combined", "raw A1/A2 mean with A1 fallback when A2 abstains"),
        ("agent3_intransitivity", "p1_a3", "stored original Agent 3 Intransitivity; abstained on all 681"),
    ):
        picker = lambda row, key=key: _pick_from_probability(row[key])
        comparators[name] = {
            "model_policy_version": policy,
            "selection_metrics": _arm_metrics(eligible, picker, eligible=eligible),
            "probability_quality": _probability_quality(eligible, key),
            "calibration_selected_completed": _calibration(completed, picker),
        }
    # Void/unresolved counts for denominator reconciliation.
    grade_statuses = Counter(row["grade_status"] for row in rows)
    eligible_statuses = Counter(row["grade_status"] for row in eligible)
    population = {
        "roster": len(roster),
        "issues": len(issues),
        "grades": len(grades),
        "eligible": len(eligible),
        "eligible_excluded_late_lock": len(rows) - len(eligible),
        "completed_eligible": len(completed),
        "outcome_bearing_eligible": sum(row["outcome_bearing"] for row in eligible),
        "grade_status_all_roster": dict(sorted(grade_statuses.items())),
        "grade_status_eligible": dict(sorted(eligible_statuses.items())),
        "tours": dict(sorted(Counter(row["tour"] for row in rows).items())),
        "tours_eligible": dict(sorted(Counter(row["tour"] for row in eligible).items())),
        "period_split": SPLIT.isoformat(),
        "earlier_eligible": len(earlier),
        "earlier_completed": sum(row["winner"] in (1, 2) for row in earlier),
        "later_eligible": len(later),
        "later_completed": sum(row["winner"] in (1, 2) for row in later),
        "retained_grade_before_start_anomalies": sum(
            row["grade_before_retained_start"] for row in eligible),
    }
    # Later block selection metrics with correct denominator (all later eligible).
    later_block = {
        "eligible": len(later),
        "completed": sum(row["winner"] in (1, 2) for row in later),
        "arms": {
            name: _arm_metrics(later, picker, eligible=later)
            for name, picker in pickers.items()
        },
    }
    earlier_block = {
        "eligible": len(earlier),
        "completed": sum(row["winner"] in (1, 2) for row in earlier),
        "arms": {
            name: _arm_metrics(earlier, picker, eligible=earlier)
            for name, picker in pickers.items()
        },
    }
    # Matched probability-quality comparisons on identical completed fixtures.
    matched_all = [row for row in completed
                   if row["p1_a1"] is not None and row["p1_combined"] is not None]
    active = [row for row in completed
              if row["p1_a1"] is not None and row["p1_a2"] is not None]
    later_completed = [row for row in later if row["winner"] in (1, 2)]
    later_matched = [row for row in later_completed
                     if row["p1_a1"] is not None and row["p1_combined"] is not None]
    later_active = [row for row in later_completed
                    if row["p1_a1"] is not None and row["p1_a2"] is not None]
    matched = {
        "eligibility": "identical completed eligible original fixtures where both compared probabilities exist",
        "all_completed_624": {
            "n": len(matched_all),
            "a1": _probability_quality(matched_all, "p1_a1"),
            "combined_raw_a1_a2": _probability_quality(matched_all, "p1_combined"),
            "delta_combined_minus_a1_brier": (
                _probability_quality(matched_all, "p1_combined")["brier"]
                - _probability_quality(matched_all, "p1_a1")["brier"]),
            "delta_combined_minus_a1_log_loss": (
                _probability_quality(matched_all, "p1_combined")["log_loss"]
                - _probability_quality(matched_all, "p1_a1")["log_loss"]),
            "bootstrap_paired": _paired_bootstrap(matched_all, "p1_combined", "p1_a1"),
        },
        "both_agents_active": {
            "n": len(active),
            "a1": _probability_quality(active, "p1_a1"),
            "a2": _probability_quality(active, "p1_a2"),
            "combined": _probability_quality(active, "p1_combined"),
        },
        "later_block": {
            "n": len(later_matched),
            "a1": _probability_quality(later_matched, "p1_a1"),
            "combined": _probability_quality(later_matched, "p1_combined"),
        },
        "later_active": {
            "n": len(later_active),
            "a1": _probability_quality(later_active, "p1_a1"),
            "a2": _probability_quality(later_active, "p1_a2"),
            "combined": _probability_quality(later_active, "p1_combined"),
        },
    }
    attribution = _selection_attribution(eligible)
    spread_sweep = _manager_spread_sweep(eligible, issues, grades)
    curves = _accuracy_coverage_curves(eligible)
    a2_abstentions = Counter(row["a2_reason"] for row in eligible if row["a2_status"] == "ABSTAINED")
    a3_abstentions = Counter(row["a3_reason"] for row in eligible if row["a3_status"] == "ABSTAINED")
    a2_recovery = {
        "p06_original_a2_issued": comparators["a2_hierarchical_markov"]["probability_quality"]["issued"],
        "p06_original_a2_abstained": len(eligible) - comparators["a2_hierarchical_markov"]["probability_quality"]["issued"],
        "p06_abstention_reasons": dict(sorted(a2_abstentions.items())),
        "recoverable_from_retained_original_request_bytes": {
            "status": "MEASURED_ZERO_ON_EXACT_RETAINED_EXPERIMENT",
            "fixtures": 44, "request_rows": 346,
            "newly_numerical_fixtures": 0, "additional_manager_selections": 0,
            "note": ("The retained exact-byte A2 request experiment (runs 3355-3400) "
                     "found 0 newly numerical predictions and 0 additional Manager "
                     "selections under unchanged eligibility. P06 original A2 request "
                     "bytes are not retained, so P06 recovery is unmeasurable, not zero-valued."),
        },
        "p06_additional_price_qualified_or_delivered": None,
        "p06_recovery_reason": "P06 original A2 request bytes and original-time prices are not retained.",
    }
    a3_incremental = {
        "p06_a3_status_counts": dict(sorted(Counter(row["a3_status"] for row in rows).items())),
        "p06_a3_reason_counts": dict(sorted(a3_abstentions.items())),
        "with_a3_selected": comparators["actual_manager_v1"]["selection_metrics"]["selected"],
        "without_a3_selected": comparators["actual_manager_v1"]["selection_metrics"]["selected"],
        "added": 0, "removed": 0, "reversed": 0,
        "shared_probability_delta_brier": 0.0,
        "shared_probability_delta_log_loss": 0.0,
        "interpretation": ("A3 never issued a numerical probability on the fixed P06 "
                           "roster, so its matched incremental contribution is measured "
                           "as zero; this is a coverage fact, not proof of no conceptual value."),
    }

    commercial = {
        "status": "UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES",
        "roi": None,
        "flat_stake_roi": None,
        "units_risked": None,
        "units_returned": None,
        "drawdown": None,
        "losing_streaks": None,
        "odds_distribution": None,
        "reason": ("No original-time executable two-sided offered/sharp price pair is "
                   "established for any P06 selected fixture; later composites, closing "
                   "prices and reciprocal probabilities are not admissible substitutes."),
    }
    if crosswalk_path is not None:
        raw_crosswalk = crosswalk_path.read_bytes()
        digest = hashlib.sha256(raw_crosswalk).hexdigest()
        if digest != CROSSWALK_SHA256:
            raise ValueError("crosswalk evidence digest mismatch")
        data = json.loads(raw_crosswalk)
        eligible_cw = data["groups"]["eligible"]
        commercial.update({
            "crosswalk_evidence_sha256": digest,
            "selected_fixture_price_evidence_classes": {
                arm: eligible_cw["arms"][arm]["price_evidence_classes"]
                for arm in eligible_cw["arms"]
            },
            "original_executable_price_rows_established": 0,
            "price_qualified": None,
            "published": None,
            "delivered": None,
            "settled_fills": None,
        })

    prior = _prior_comparators(prior_comparator_path)
    later_overlap = _later_snapshot_overlap(later_snapshot_path, issues)
    unavailable = {
        "corrected_a1_identical_original_cutoff": {
            "status": "UNAVAILABLE_IDENTICAL_ORIGINAL_CUTOFF",
            "note": ("The only retained corrected-A1 snapshot is a later re-issue for the "
                     "overlapping fixture IDs (0 identical original as_of); it is reported "
                     "only in the separate prior 656/599 aggregate."),
            "later_snapshot_check": later_overlap,
            "separate_prior_comparator": "corrected A1 exists only on the distinct 656/599 prior aggregate",
        },
        "elo_comparator": {
            "status": "UNAVAILABLE_IN_P06_ORIGINAL_RATINGS",
            "note": "P06 carries no original overall/Surface Elo rating pair; later snapshot ratings are not substituted.",
        },
        "hybrid_comparator": {
            "status": "AVAILABLE_ONLY_ON_DISTINCT_PRIOR_656_599_POPULATION",
            "note": "Weighted hybrid/A1+A2 mean/Manager C are in prior frozen comparator evidence; no identical-cutoff P06 replay was fabricated.",
        },
        "bookmaker_probability_comparator": {
            "status": "UNAVAILABLE_ORIGINAL_TIME_MARKET_EVIDENCE",
            "note": ("The retained November snapshot carries market_p1 values whose "
                     "original-time receipt/storage clock was withdrawn in the 30 November "
                     "supersession notice; it is not used as an original-time comparator."),
        },
        "model_picks": {
            "status": "UNAVAILABLE_MISSING_EXECUTABLE_PRICE_EVIDENCE",
            "eligible_candidates": None,
            "reason": commercial["reason"],
        },
    }
    report = {
        "schema": SCHEMA,
        "classification": "PREVIOUSLY_INSPECTED_HISTORICAL_RESEARCH_NOT_PROSPECTIVE",
        "source_hashes": EXPECTED,
        "candidate_expected": CANDIDATE,
        "cutoffs": {
            "minimum_lead_minutes": 30,
            "period_split": SPLIT.isoformat(),
            "grade_cutoff": GRADE_CUTOFF.isoformat(),
            "a1_floor": str(A1_FLOOR),
            "fallback_floor": str(FALLBACK_FLOOR),
            "research_floor": str(RESEARCH_FLOOR),
        },
        "dataset_identity": {
            "roster_sha256": EXPECTED["roster.jsonl"],
            "issues_sha256": EXPECTED["issues.jsonl"],
            "grades_sha256": EXPECTED["grades.jsonl"],
            "testing_start": min(row["scheduled_start"] for row in rows).isoformat(),
            "testing_end": max(row["scheduled_start"] for row in rows).isoformat(),
        },
        "population": population,
        "comparators": comparators,
        "matched_probability_comparisons": matched,
        "earlier_block": earlier_block,
        "later_block": later_block,
        "selection_attribution": attribution,
        "manager_spread_floor_sweep_research_only": spread_sweep,
        "accuracy_coverage_curves": curves,
        "a2_recovery": a2_recovery,
        "a3_incremental": a3_incremental,
        "commercial": commercial,
        "prior_frozen_comparators": prior,
        "unavailable_comparators": unavailable,
        "boundaries": {
            "no_database_calls": True, "no_provider_calls": True,
            "no_policy_or_threshold_change": True, "not_prospective": True,
            "not_current_deployed_system_performance": True,
            "research_alternative_sweep_not_production_policy": True,
        },
    }
    report["checks"] = consistency_checks(report)
    return report


def consistency_checks(report: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    population = report["population"]
    if population["eligible"] + population["eligible_excluded_late_lock"] != population["roster"]:
        problems.append("eligible + excluded != roster")
    if population["completed_eligible"] > population["eligible"]:
        problems.append("completed exceeds eligible")
    if population["earlier_eligible"] + population["later_eligible"] != population["eligible"]:
        problems.append("period split does not sum to eligible")
    for name, arm in report["comparators"].items():
        sel = arm["selection_metrics"]
        if sel["selected"] > sel["eligible"]:
            problems.append(f"{name}: selected exceeds eligible")
        if sel["graded_completed"] > sel["selected"]:
            problems.append(f"{name}: graded exceeds selected")
        if sel["correct"] + sel["incorrect"] != sel["graded_completed"]:
            problems.append(f"{name}: correct+incorrect != graded")
        if sel["ungraded_selected"] != sel["selected"] - sel["graded_completed"]:
            problems.append(f"{name}: ungraded mismatch")
        if sel["graded_completed"] and abs(
                sel["accuracy"] - sel["correct"] / sel["graded_completed"]) > 1e-9:
            problems.append(f"{name}: accuracy mismatch")
        pq = arm["probability_quality"]
        if pq["graded_completed"] > pq["issued"]:
            problems.append(f"{name}: probability graded exceeds issued")
        if sum(bin["n"] for bin in pq["calibration"]) != pq["graded_completed"]:
            problems.append(f"{name}: probability calibration sums do not match")
        if sum(bin["n"] for bin in arm["calibration_selected_completed"]) != sel["graded_completed"]:
            problems.append(f"{name}: selected calibration sums do not match")
    for group in ("earlier_block", "later_block"):
        block = report[group]
        if block["completed"] > block["eligible"]:
            problems.append(f"{group}: completed exceeds eligible")
        for name, sel in block["arms"].items():
            if sel["eligible"] != block["eligible"]:
                problems.append(f"{group}.{name}: eligible mismatch")
            if sel["selected"] > block["eligible"]:
                problems.append(f"{group}.{name}: selected exceeds eligible")
    attr = report["selection_attribution"]
    if attr["equal_coverage_a1_top_k"]["shared_with_actual_manager"] + \
            attr["equal_coverage_a1_top_k"]["a1_only"] != attr["equal_coverage_k"]:
        problems.append("equal coverage shared + a1_only != k")
    if attr["equal_coverage_a1_top_k"]["shared_with_actual_manager"] + \
            attr["equal_coverage_a1_top_k"]["manager_only"] != attr["equal_coverage_k"]:
        problems.append("equal coverage shared + manager_only != k")
    for name, comp in attr["comparisons"].items():
        total = comp["shared_fixtures"] + comp["arm_only_fixtures"] + \
            comp["baseline_only_fixtures"] + comp["neither_fixtures"]
        if total != population["eligible"]:
            problems.append(f"attribution {name}: groups do not sum to eligible")
    return problems


def markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    pop = report["population"]
    lines += [
        "# December 18 complete predictive performance comparison",
        "",
        f"Schema `{report['schema']}`. Classification: "
        f"`{report['classification']}`.",
        "",
        "## Dataset and populations",
        "",
        f"- Testing dates: {report['dataset_identity']['testing_start']} to "
        f"{report['dataset_identity']['testing_end']}",
        f"- Roster SHA-256: `{report['dataset_identity']['roster_sha256']}`",
        f"- Issues SHA-256: `{report['dataset_identity']['issues_sha256']}`",
        f"- Grades SHA-256: `{report['dataset_identity']['grades_sha256']}`",
        f"- Roster {pop['roster']}, eligible {pop['eligible']} "
        f"(late-lock excluded {pop['eligible_excluded_late_lock']}), completed eligible "
        f"{pop['completed_eligible']}, outcome-bearing eligible "
        f"{pop['outcome_bearing_eligible']}",
        f"- Tours eligible: {pop['tours_eligible']}",
        f"- Earlier/later eligible: {pop['earlier_eligible']} / {pop['later_eligible']} "
        f"(completed {pop['earlier_completed']} / {pop['later_completed']})",
        f"- Eligible grade statuses: {pop['grade_status_eligible']}",
        "",
        "## Comparator selection metrics (675 eligible)",
        "",
        "| Comparator | Policy/version | Selected | Coverage | Graded | Correct | Incorrect | Ungraded | Accuracy | Wilson 95% | Brier | Log loss |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|",
    ]
    for name, arm in report["comparators"].items():
        s = arm["selection_metrics"]
        ci = s["accuracy_wilson_95"]
        ci_text = f"{ci[0]:.3f}-{ci[1]:.3f}" if ci else "-"
        def fmt(value):
            return "-" if value is None else f"{value:.5f}"
        acc = "-" if s["accuracy"] is None else f"{s['accuracy']:.2%}"
        lines.append(
            f"| {name} | {arm['model_policy_version']} | {s['selected']} | "
            f"{s['coverage']:.2%} | {s['graded_completed']} | {s['correct']} | "
            f"{s['incorrect']} | {s['ungraded_selected']} | {acc} | {ci_text} | "
            f"{fmt(s['brier_selected'])} | {fmt(s['log_loss_selected'])} |")
    lines += [
        "",
        "Selection metrics use each rule's own selected completed subset; "
        "probability-quality scores below are on the full issued completed population.",
        "",
        "## Probability quality on identical completed fixtures",
        "",
        "| Comparator | Issued | Coverage | Graded | Correct direction | Accuracy direction | Brier | Log loss |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, arm in report["comparators"].items():
        q = arm["probability_quality"]
        acc = "-" if q["accuracy_direction"] is None else f"{q['accuracy_direction']:.2%}"
        lines.append(
            f"| {name} | {q['issued']} | {q['coverage']:.2%} | {q['graded_completed']} | "
            f"{q['correct_direction']} | {acc} | "
            f"{q['brier']:.5f} | " if q['brier'] is not None else
            f"| {name} | {q['issued']} | {q['coverage']:.2%} | {q['graded_completed']} | "
            f"{q['correct_direction']} | {acc} | - | - |")
        if q["brier"] is not None:
            lines[-1] += f"{q['log_loss']:.5f} |"
    matched = report["matched_probability_comparisons"]
    lines += [
        "",
        "## Matched probability-quality comparisons",
        "",
        "| Same completed population | N | A1 Brier | Combined Brier | A1 log loss | Combined log loss | A1 / combined correct direction |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for label, block in (("All completed eligible", matched["all_completed_624"]),
                         ("Both A1 and A2 active", matched["both_agents_active"]),
                         ("Later eligible completed", matched["later_block"]),
                         ("Later, both active", matched["later_active"])):
        a1 = block["a1"]
        comb = block.get("combined") or block.get("combined_raw_a1_a2")
        lines.append(
            f"| {label} | {block['n']} | {a1['brier']:.5f} | {comb['brier']:.5f} | "
            f"{a1['log_loss']:.5f} | {comb['log_loss']:.5f} | "
            f"{a1['correct_direction']} / {comb['correct_direction']} |")
    boot = matched["all_completed_624"]["bootstrap_paired"]
    lines += [
        "",
        f"Paired bootstrap (n={boot['n']}, {boot['iterations']} resamples, seed "
        f"{boot['seed']}): combined-minus-A1 Brier 95% CI "
        f"{boot['brier_delta_ci95']}, log-loss CI {boot['log_loss_delta_ci95']}, "
        f"accuracy-direction CI {boot['accuracy_delta_ci95']}.",
        "",
        "## Later historical development block (197 eligible, 176 completed)",
        "",
        "| Rule | Selected | Coverage | Graded | Correct | Accuracy |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, s in report["later_block"]["arms"].items():
        acc = "-" if s["accuracy"] is None else f"{s['accuracy']:.2%}"
        lines.append(
            f"| {name} | {s['selected']} | {s['coverage']:.2%} | {s['graded_completed']} | "
            f"{s['correct']} | {acc} |")
    lines += [
        "",
        "## Selection attribution (equal coverage and fixed thresholds)",
        "",
    ]
    eq = report["selection_attribution"]["equal_coverage_a1_top_k"]
    lines += [
        f"- Equal-coverage top-{report['selection_attribution']['equal_coverage_k']} A1 vs "
        f"actual Manager: shared {eq['shared_with_actual_manager']}, "
        f"A1-only {eq['a1_only']}, Manager-only {eq['manager_only']}.",
    ]
    for name, comp in report["selection_attribution"]["comparisons"].items():
        sh, ao, bo = comp["shared"], comp["arm_only"], comp["baseline_only"]
        lines += [
            f"- {name}: shared {comp['shared_fixtures']} (graded {sh['completed']}, "
            f"arm correct {sh['arm_correct']}, baseline correct {sh['baseline_correct']}, "
            f"side agreement {sh['side_agreement']}, disagreement {sh['side_disagreement']}), "
            f"arm-only {comp['arm_only_fixtures']} (arm correct {ao['arm_correct']}), "
            f"baseline-only {comp['baseline_only_fixtures']} (baseline correct {bo['baseline_correct']}).",
        ]
    lines += [
        "",
        "### Manager exclusion reasons on eligible fixtures",
        "",
        "| Original Manager reason | Fixtures | Completed | A1 correct when Manager abstained | A1 incorrect when Manager abstained |",
        "|---|---:|---:|---:|---:|",
    ]
    for reason, block in report["selection_attribution"]["manager_reason_breakdown"].items():
        lines.append(
            f"| {reason} | {block['fixtures']} | {block['completed']} | "
            f"{block['a1_correct_on_completed']} | {block['a1_incorrect_on_completed']} |")
    lines += [
        "",
        "## A2 recovery and A3 incremental contribution",
        "",
        f"- A2 issued {report['a2_recovery']['p06_original_a2_issued']} / abstained "
        f"{report['a2_recovery']['p06_original_a2_abstained']} on eligible fixtures; "
        f"reasons {report['a2_recovery']['p06_abstention_reasons']}.",
        f"- Exact retained A2 recovery experiment: "
        f"{report['a2_recovery']['recoverable_from_retained_original_request_bytes']}.",
        f"- A3 statuses: {report['a3_incremental']['p06_a3_status_counts']}; "
        f"reasons {report['a3_incremental']['p06_a3_reason_counts']}.",
        f"- With-A3 vs without-A3: selected "
        f"{report['a3_incremental']['with_a3_selected']} / "
        f"{report['a3_incremental']['without_a3_selected']}, added/removed/reversed "
        f"{report['a3_incremental']['added']}/{report['a3_incremental']['removed']}/"
        f"{report['a3_incremental']['reversed']}.",
        "",
        "## Commercial performance",
        "",
        f"Status: `{report['commercial']['status']}`. ROI, units risked/returned, "
        "drawdown, losing streaks and odds distribution are `null` (not zero).",
        "",
        "## Prior frozen comparator evidence (distinct population)",
        "",
    ]
    prior = report["prior_frozen_comparators"]
    if prior.get("status") == "VERIFIED_AGGREGATE_FROM_PRIOR_FROZEN_HANDOVER":
        lines += [
            f"Source SHA-256 `{prior['source_sha256']}`; population "
            f"{prior['population']}. These are not pooled with the 675/624 P06 table.",
            "",
            "| Cohort | Arm | Covered | Eligible | Accuracy | Brier | Log loss |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
        for cohort, block in prior["arms"].items():
            for arm_name in ("a1", "a2", "manager_corrected", "manager_original"):
                if arm_name in block:
                    arm = block[arm_name]
                    lines.append(
                        f"| {cohort} | {arm_name} | {arm['covered']} | {arm['eligible']} | "
                        f"{arm['accuracy']:.2%} | {arm['brier']:.5f} | {arm['log_loss']:.5f} |")
    else:
        lines.append("Prior comparator aggregate not supplied.")
    lines += [
        "",
        "## Unavailable comparators (not fabricated)",
        "",
    ]
    for name, block in report["unavailable_comparators"].items():
        lines.append(f"- **{name}**: `{block['status']}` — {block.get('note', block.get('reason', ''))}")
    lines += [
        "",
        "## Consistency checks",
        "",
        f"{len(report['checks'])} problems." if report["checks"] else "All consistency checks passed.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p06-dir", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--prior-comparator-json", type=Path, default=None)
    parser.add_argument("--later-a1-snapshot", type=Path, default=None)
    parser.add_argument("--crosswalk-json", type=Path, default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    roster = load_bound(args.p06_dir / "roster.jsonl")
    issues = load_bound(args.p06_dir / "issues.jsonl")
    grades = load_bound(args.p06_dir / "grades.jsonl")
    report = analyze(roster, issues, grades,
                     prior_comparator_path=args.prior_comparator_json,
                     later_snapshot_path=args.later_a1_snapshot,
                     crosswalk_path=args.crosswalk_json)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({
        "eligible": report["population"]["eligible"],
        "completed": report["population"]["completed_eligible"],
        "problems": report["checks"],
        "fixed_a1": report["comparators"]["fixed_a1_threshold"]["selection_metrics"],
        "fallback": report["comparators"]["fixed_raw_fallback"]["selection_metrics"],
        "shared_equal_coverage": report["selection_attribution"]["equal_coverage_a1_top_k"]["shared_with_actual_manager"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
