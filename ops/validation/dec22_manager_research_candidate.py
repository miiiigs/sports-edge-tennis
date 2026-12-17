"""December 22 Manager research candidate: fit, freeze, verify and compare.

Research only.  The production Manager policy, thresholds, publication and
Model Picks are unchanged.  The candidate is fitted on the earlier historical
P06 block (lock before 2026-11-14T00:00:00Z), frozen, then evaluated on the
later historical block and the full fixed roster.  The later block is
previously inspected historical development, not independent validation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

from dec17_integrated_selection_scorecard import (
    A1, A2, A3, A1_FLOOR, EXPECTED, FALLBACK_FLOOR, SPLIT,
    load_bound, p_one, present_grade, replay, stored_pick, ts, vote,
)
from sports_edge_tennis.validation.manager_research_candidate import (
    FROZEN_CONFIG, RIDGE_L2, VERSION, candidate_probability, feature_vector,
    fit_ridge_logistic, select_candidate, sigmoid, quantize_probability,
)
from decimal import Decimal

SCHEMA = "DEC22_MANAGER_RESEARCH_CANDIDATE_V1"
FAMILIES = ("a1_cal", "a1_cal_tour", "pool_weights", "pool_weights_common",
            "a1_a2_diff", "a1_spread", "a1_agree", "a1_a2_full")
RIDGE_GRID = (0.01, 0.1, 1.0, 10.0)


def _wilson(correct: int, total: int) -> list[float] | None:
    if total <= 0:
        return None
    z = 1.959963984540054
    p = correct / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return [round(centre - half, 6), round(centre + half, 6)]


def _features(row: dict, kind: str) -> list[float]:
    a1, a2 = row["a1"], row["a2"]
    active = 1.0 if a2 is not None else 0.0
    l1 = math.log(min(max(a1, 1e-6), 1 - 1e-6) /
                  (1 - min(max(a1, 1e-6), 1 - 1e-6)))
    if kind == "a1_cal":
        return [l1]
    if kind == "a1_cal_tour":
        return [l1, (1.0 if row["tour"] == "ATP_MAIN" else 0.0) * l1]
    if kind == "pool_weights":
        l2 = (math.log(min(max(a2, 1e-6), 1 - 1e-6) /
                       (1 - min(max(a2, 1e-6), 1 - 1e-6)))
              if a2 is not None else l1)
        return [active * l1, active * l2, (1 - active) * l1]
    if kind == "pool_weights_common":
        l2 = (math.log(min(max(a2, 1e-6), 1 - 1e-6) /
                       (1 - min(max(a2, 1e-6), 1 - 1e-6)))
              if a2 is not None else 0.0)
        return [l1, active * l2]
    if kind == "a1_a2_diff":
        l2 = (math.log(min(max(a2, 1e-6), 1 - 1e-6) /
                       (1 - min(max(a2, 1e-6), 1 - 1e-6)))
              if a2 is not None else l1)
        return [l1, active * (l2 - l1)]
    if kind == "a1_spread":
        spread = abs(a1 - a2) if a2 is not None else 0.0
        return [l1, active * spread * l1]
    if kind == "a1_agree":
        agree = 1.0 if (a2 is not None and (a1 > 0.5) == (a2 > 0.5)) else 0.0
        disagree = 1.0 if (a2 is not None and not ((a1 > 0.5) == (a2 > 0.5))) else 0.0
        return [l1, disagree * l1, agree * l1]
    if kind == "a1_a2_full":
        l2 = (math.log(min(max(a2, 1e-6), 1 - 1e-6) /
                       (1 - min(max(a2, 1e-6), 1 - 1e-6)))
              if a2 is not None else l1)
        spread = abs(a1 - a2) if a2 is not None else 0.0
        disagree = 1.0 if (a2 is not None and not ((a1 > 0.5) == (a2 > 0.5))) else 0.0
        return [l1, active * (l2 - l1), active * spread * l1, disagree * l1]
    raise ValueError(kind)


def _fit_generic(rows: list[dict], kind: str, l2: float) -> list[float]:
    X = [_features(row, kind) for row in rows]
    y = [1.0 if row["winner"] == 1 else 0.0 for row in rows]
    d = len(X[0])
    beta = [0.0] * d
    for _ in range(80):
        grad = [0.0] * d
        hess = [[0.0] * d for _ in range(d)]
        for x, outcome in zip(X, y):
            z = sum(b * v for b, v in zip(beta, x))
            p = 1.0 / (1.0 + math.exp(-max(-35.0, min(35.0, z))))
            error = p - outcome
            weight = p * (1 - p) + 1e-9
            for i in range(d):
                grad[i] += error * x[i]
                for j in range(d):
                    hess[i][j] += weight * x[i] * x[j]
        for i in range(d):
            grad[i] += l2 * beta[i]
            hess[i][i] += l2
        # Gaussian elimination.
        A = [row[:] + [grad[i]] for i, row in enumerate(hess)]
        for col in range(d):
            pivot = max(range(col, d), key=lambda r: abs(A[r][col]))
            A[col], A[pivot] = A[pivot], A[col]
            if abs(A[col][col]) < 1e-12:
                return beta
            for r in range(col + 1, d):
                factor = A[r][col] / A[col][col]
                for c in range(col, d + 1):
                    A[r][c] -= factor * A[col][c]
        step = [0.0] * d
        for i in reversed(range(d)):
            step[i] = (A[i][d] - sum(A[i][j] * step[j] for j in range(i + 1, d))) / A[i][i]
        beta = [b - s for b, s in zip(beta, step)]
        if max(abs(s) for s in step) < 1e-10:
            break
    return beta


def _predict_generic(row: dict, kind: str, beta: list[float]) -> Decimal:
    z = sum(b * v for b, v in zip(beta, _features(row, kind)))
    p = 1.0 / (1.0 + math.exp(-max(-35.0, min(35.0, z))))
    return quantize_probability(p)


def _threshold_generic(rows: list[dict], kind: str, beta: list[float]) -> float:
    values = []
    for row in rows:
        p1 = _predict_generic(row, kind, beta)
        if p1 == Decimal("0.5"):
            continue
        confidence = max(p1, Decimal(1) - p1)
        values.append((confidence, 1 if p1 > Decimal("0.5") else 2, row))
    best = None
    for threshold in sorted({float(c) for c, _, _ in values}, reverse=True):
        selected = [(side, row) for c, side, row in values if float(c) >= threshold - 1e-12]
        coverage = len(selected) / len(rows)
        if not (0.40 <= coverage <= 0.50):
            continue
        graded = [(side, row) for side, row in selected if row["winner"] in (1, 2)]
        if not graded:
            continue
        correct = sum(1 for side, row in graded if side == row["winner"])
        key = (correct / len(graded), coverage, threshold)
        if best is None or key > best[0]:
            best = (key, threshold)
    return best[1] - 1e-12 if best else 0.5


def _metrics_from_picks(rows: list[dict], picker) -> dict[str, Any]:
    selected = []
    for row in rows:
        pick = picker(row)
        if pick is not None:
            selected.append((row, pick))
    graded = [(row, pick) for row, pick in selected if row["winner"] in (1, 2)]
    correct = sum(1 for row, pick in graded if pick[0] == row["winner"])
    brier = log_loss = 0.0
    for row, pick in graded:
        won = 1 if pick[0] == row["winner"] else 0
        confidence = float(pick[1])
        brier += (confidence - won) ** 2
        safe = min(max(confidence, 1e-15), 1 - 1e-15)
        log_loss -= won * math.log(safe) + (1 - won) * math.log1p(-safe)
    n = len(graded)
    return {
        "eligible": len(rows), "selected": len(selected),
        "coverage": (len(selected) / len(rows)) if rows else None,
        "graded_completed": n, "correct": correct, "incorrect": n - correct,
        "ungraded_selected": len(selected) - n,
        "accuracy": (correct / n) if n else None,
        "accuracy_wilson_95": _wilson(correct, n),
        "brier_selected": (brier / n) if n else None,
        "log_loss_selected": (log_loss / n) if n else None,
    }


def _probability_metrics(rows: list[dict], key: str) -> dict[str, Any]:
    issued = [row for row in rows if row.get(key) is not None]
    graded = [row for row in issued if row["winner"] in (1, 2)]
    if not graded:
        return {"issued": len(issued), "graded": 0, "brier": None, "log_loss": None,
                "accuracy": None, "calibration": []}
    correct = 0
    brier = log_loss = 0.0
    for row in graded:
        p = float(row[key])
        y = 1 if row["winner"] == 1 else 0
        if (p > 0.5) == bool(y):
            correct += 1
        brier += (p - y) ** 2
        safe = min(max(p, 1e-15), 1 - 1e-15)
        log_loss -= y * math.log(safe) + (1 - y) * math.log1p(-safe)
    bins = []
    for low, high in ((0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)):
        members = []
        for row in graded:
            p = float(row[key])
            conf = max(p, 1 - p)
            if low <= conf < high:
                side = 1 if p > 0.5 else 2
                members.append((conf, int(side == row["winner"])))
        if members:
            mean_conf = sum(c for c, _ in members) / len(members)
            win_rate = sum(w for _, w in members) / len(members)
            bins.append({"bin": f"{low}-{high}", "n": len(members),
                         "mean_confidence": round(mean_conf, 6),
                         "observed_win_rate": round(win_rate, 6),
                         "gap": round(mean_conf - win_rate, 6)})
    return {
        "issued": len(issued), "graded": len(graded), "correct_direction": correct,
        "accuracy": correct / len(graded), "brier": brier / len(graded),
        "log_loss": log_loss / len(graded), "calibration": bins,
    }


def _calibration_selected(rows: list[dict], picker) -> list[dict]:
    bins = []
    for low, high in ((0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)):
        members = []
        for row in rows:
            if row["winner"] not in (1, 2):
                continue
            pick = picker(row)
            if pick is None:
                continue
            confidence = float(pick[1])
            if low <= confidence < high:
                members.append((confidence, int(pick[0] == row["winner"])))
        if members:
            mean_conf = sum(c for c, _ in members) / len(members)
            rate = sum(w for _, w in members) / len(members)
            bins.append({"bin": f"{low}-{high}", "n": len(members),
                         "mean_confidence": round(mean_conf, 6),
                         "observed_win_rate": round(rate, 6),
                         "gap": round(mean_conf - rate, 6)})
    return bins


def _bootstrap_accuracy(rows: list[dict], picker, iterations=2000, seed=20261222):
    graded = [(row, picker(row)) for row in rows
              if row["winner"] in (1, 2) and picker(row) is not None]
    if not graded:
        return None
    rng = random.Random(seed)
    values = []
    for _ in range(iterations):
        sample = [graded[rng.randrange(len(graded))] for _ in range(len(graded))]
        values.append(sum(1 for row, pick in sample if pick[0] == row["winner"]) / len(sample))
    values.sort()
    return [round(values[int(0.025 * iterations)], 6), round(values[int(0.975 * iterations)], 6)]


def _membership(rows: list[dict], left_picker, right_picker) -> dict[str, Any]:
    left = {row["fixture_id"] for row in rows if left_picker(row) is not None}
    right = {row["fixture_id"] for row in rows if right_picker(row) is not None}
    out = {"left": len(left), "right": len(right), "shared": len(left & right),
           "left_only": len(left - right), "right_only": len(right - left)}
    for label, ids in (("shared", left & right), ("left_only", left - right),
                       ("right_only", right - left)):
        subset = [row for row in rows if row["fixture_id"] in ids]
        graded = [row for row in subset if row["winner"] in (1, 2)]
        out[label] = {
            "fixtures": len(subset), "completed": len(graded),
            "left_correct": sum(1 for row in graded if left_picker(row) and left_picker(row)[0] == row["winner"]),
            "right_correct": sum(1 for row in graded if right_picker(row) and right_picker(row)[0] == row["winner"]),
        }
    return out


def _stability(rows: list[dict], picker) -> dict[str, Any]:
    """Coverage and accuracy dispersion across four chronological blocks.

    Fixture identities are disjoint across time blocks, so Jaccard overlap is
    not meaningful; stability is measured by fixed-floor selection rate and
    graded accuracy across time.
    """
    ordered = sorted(rows, key=lambda row: (row["lock"], row["fixture_id"]))
    blocks = [ordered[i * len(ordered) // 4:(i + 1) * len(ordered) // 4] for i in range(4)]
    metrics = [_metrics_from_picks(block, picker) for block in blocks]
    coverages = [round(m["coverage"], 6) for m in metrics]
    accuracies = [round(m["accuracy"], 6) if m["accuracy"] is not None else None for m in metrics]
    return {
        "chronological_blocks": 4,
        "selected_per_block": [m["selected"] for m in metrics],
        "graded_per_block": [m["graded_completed"] for m in metrics],
        "coverage_per_block": coverages,
        "accuracy_per_block": accuracies,
        "coverage_range": round(max(coverages) - min(coverages), 6),
        "accuracy_range": (round(max(a for a in accuracies if a is not None)
                                 - min(a for a in accuracies if a is not None), 6)
                           if any(a is not None for a in accuracies) else None),
    }


def load_rows(p06_dir: Path) -> list[dict[str, Any]]:
    roster = load_bound(p06_dir / "roster.jsonl")
    issues = load_bound(p06_dir / "issues.jsonl")
    grades = load_bound(p06_dir / "grades.jsonl")
    rows = []
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        if asof > lock:
            raise ValueError("cutoff after lock")
        eligible = lock <= start - timedelta(minutes=30)
        winner = present_grade(grade, lock) if eligible else None
        votes = {a: vote(a, b) for a, b in issue["votes"].items()}
        a1, a2 = p_one(votes[A1]), p_one(votes[A2])
        original = stored_pick(issue["stored_manager"])
        status, reason, replay_pick = replay(issue, votes)
        if (status, reason, replay_pick.side if replay_pick else None) != (
                issue["stored_manager"]["status"], issue["stored_manager"]["reason"],
                original.side if original else None):
            raise ValueError("native manager replay mismatch")
        pool = None if a1 is None else (a1 if a2 is None else (a1 + a2) / 2)
        rows.append({
            "fixture_id": fid, "tour": fixture["tour"], "eligible": eligible,
            "lock": lock, "as_of": asof, "period": "earlier" if lock < SPLIT else "later",
            "winner": winner, "a1": float(a1) if a1 is not None else None,
            "a2": float(a2) if a2 is not None else None,
            "p1_a1": a1, "p1_a2": a2, "p1_pool": pool,
            "manager_pick": (original.side, original.confidence) if original else None,
            "manager_reason": issue["stored_manager"]["reason"],
            "fixed_a1_pick": ((1, max(a1, Decimal(1) - a1)) if a1 > Decimal("0.5") else
                              (2, max(a1, Decimal(1) - a1))) if a1 is not None and
            max(a1, Decimal(1) - a1) >= A1_FLOOR and a1 != Decimal("0.5") else None,
            "fallback_pick": ((1, max(pool, Decimal(1) - pool)) if pool > Decimal("0.5") else
                              (2, max(pool, Decimal(1) - pool))) if pool is not None and
            max(pool, Decimal(1) - pool) >= FALLBACK_FLOOR and pool != Decimal("0.5") else None,
        })
    return rows


def candidate_pick(row: dict) -> tuple[int, Decimal] | None:
    selection = select_candidate(row)
    return (selection.side, selection.confidence) if selection is not None else None


def analyze(p06_dir: Path) -> dict[str, Any]:
    rows = [row for row in load_rows(p06_dir) if row["eligible"]]
    early = sorted([row for row in rows if row["period"] == "earlier"],
                   key=lambda row: (row["lock"], row["fixture_id"]))
    late = sorted([row for row in rows if row["period"] == "later"],
                  key=lambda row: (row["lock"], row["fixture_id"]))
    early_completed = [row for row in early if row["winner"] in (1, 2)]
    # Verify frozen coefficients are the deterministic earlier-only fit.
    fitted = fit_ridge_logistic(
        [(row["a1"], row["a2"], 1 if row["winner"] == 1 else 0) for row in early_completed],
        l2=FROZEN_CONFIG.ridge_l2)
    if max(abs(a - b) for a, b in zip(fitted, FROZEN_CONFIG.coefficients)) > 1e-9:
        raise ValueError("frozen coefficients do not reproduce earlier-development fit")
    # Verify frozen selection floor under declared rule.
    best_floor = None
    early_values = [(float(candidate_probability(row)), row) for row in early]
    for threshold in sorted({max(p, 1 - p) for p, _ in early_values}, reverse=True):
        selected = [(p, row) for p, row in early_values
                    if abs(p - 0.5) > 1e-15 and max(p, 1 - p) >= threshold - 1e-12]
        coverage = len(selected) / len(early)
        if not (0.40 <= coverage <= 0.50):
            continue
        graded = [(p, row) for p, row in selected if row["winner"] in (1, 2)]
        if not graded:
            continue
        correct = 0
        for p, row in graded:
            if (1 if p > 0.5 else 2) == row["winner"]:
                correct += 1
        key = (correct / len(graded), coverage, threshold)
        if best_floor is None or key > best_floor[0]:
            best_floor = (key, threshold, coverage)
    if best_floor is None or abs(best_floor[1] - float(FROZEN_CONFIG.floor)) > 1e-9:
        raise ValueError(f"frozen floor mismatch: {best_floor} vs {FROZEN_CONFIG.floor}")
    # Chronological CV on earlier development block (4 folds).
    folds = [early[i * len(early) // 4:(i + 1) * len(early) // 4] for i in range(4)]
    cv_rows = []
    for family in FAMILIES:
        for l2 in RIDGE_GRID:
            total_sel = total_graded = total_correct = 0
            fold_acc = []
            fold_cov = []
            for i, fold in enumerate(folds):
                train = [row for j, other in enumerate(folds) if j != i for row in other]
                beta = _fit_generic([row for row in train if row["winner"] in (1, 2)],
                                    family, l2)
                threshold = _threshold_generic(train, family, beta)
                selected = []
                for row in fold:
                    p1 = _predict_generic(row, family, beta)
                    conf = max(float(p1), 1 - float(p1))
                    if p1 != Decimal("0.5") and conf >= threshold - 1e-12:
                        selected.append((row, (1 if p1 > Decimal("0.5") else 2, conf)))
                graded = [(row, pick) for row, pick in selected if row["winner"] in (1, 2)]
                correct = sum(1 for row, pick in graded if pick[0] == row["winner"])
                total_sel += len(selected)
                total_graded += len(graded)
                total_correct += correct
                fold_acc.append(round(correct / len(graded), 4) if graded else None)
                fold_cov.append(round(len(selected) / len(fold), 4))
            cv_rows.append({
                "family": family, "ridge_l2": l2,
                "cv_accuracy": round(total_correct / total_graded, 6) if total_graded else None,
                "cv_coverage": round(total_sel / len(early), 6),
                "cv_graded": total_graded, "cv_correct": total_correct,
                "fold_accuracy": fold_acc, "fold_coverage": fold_cov,
            })
    cv_rows.sort(key=lambda item: (-(item["cv_accuracy"] or 0), item["cv_coverage"]))
    frozen_cv_row = next(
        (row for row in cv_rows if row["family"] == "a1_a2_diff"
         and row["ridge_l2"] == FROZEN_CONFIG.ridge_l2), None)
    comparators = {
        "actual_manager_v1": lambda row: row["manager_pick"],
        "fixed_a1_threshold": lambda row: row["fixed_a1_pick"],
        "fixed_raw_fallback": lambda row: row["fallback_pick"],
        "research_manager_evidence_weighted_v1": candidate_pick,
    }
    metrics = {}
    for name, picker in comparators.items():
        metrics[name] = {
            "all": _metrics_from_picks(rows, picker),
            "earlier": _metrics_from_picks(early, picker),
            "later": _metrics_from_picks(late, picker),
            "by_tour": {
                tour: _metrics_from_picks([row for row in rows if row["tour"] == tour], picker)
                for tour in ("ATP_MAIN", "CHALLENGER")
            },
            "calibration_selected_completed": _calibration_selected(rows, picker),
            "bootstrap_accuracy_ci95": _bootstrap_accuracy(rows, picker),
        }
    # Probability-quality rows: candidate probability on all eligible.
    for row in rows:
        row["candidate_p1"] = candidate_probability(row)
    probability_quality = {
        "original_a1": _probability_metrics(rows, "a1"),
        "original_a2": _probability_metrics(rows, "a2"),
        "raw_a1_a2_fallback": _probability_metrics(rows, "p1_pool"),
        "research_manager_evidence_weighted_v1": _probability_metrics(rows, "candidate_p1"),
        "later_original_a1": _probability_metrics(late, "a1"),
        "later_research_manager_evidence_weighted_v1": _probability_metrics(late, "candidate_p1"),
    }
    membership = {
        "candidate_vs_actual_manager": _membership(rows, candidate_pick, lambda r: r["manager_pick"]),
        "candidate_vs_fixed_a1": _membership(rows, candidate_pick, lambda r: r["fixed_a1_pick"]),
        "candidate_vs_raw_fallback": _membership(rows, candidate_pick, lambda r: r["fallback_pick"]),
    }
    candidate_all = metrics["research_manager_evidence_weighted_v1"]["all"]
    candidate_later = metrics["research_manager_evidence_weighted_v1"]["later"]
    objective_met = bool(
        candidate_all["accuracy"] is not None
        and 0.72 <= candidate_all["accuracy"] <= 0.76
        and 0.40 <= candidate_all["coverage"] <= 0.50)
    report = {
        "schema": SCHEMA,
        "candidate_version": VERSION,
        "classification": "PREVIOUSLY_INSPECTED_HISTORICAL_RESEARCH_NOT_INDEPENDENT_VALIDATION",
        "source_hashes": EXPECTED,
        "population": {
            "eligible": len(rows), "completed": sum(1 for row in rows if row["winner"] in (1, 2)),
            "earlier_eligible": len(early),
            "earlier_completed": len(early_completed),
            "later_eligible": len(late),
            "later_completed": sum(1 for row in late if row["winner"] in (1, 2)),
            "split_utc": SPLIT.isoformat(),
        },
        "frozen_configuration": {
            "version": FROZEN_CONFIG.version,
            "features": list(FROZEN_CONFIG.feature_names),
            "coefficients": list(FROZEN_CONFIG.coefficients),
            "floor": str(FROZEN_CONFIG.floor),
            "ridge_l2": FROZEN_CONFIG.ridge_l2,
            "threshold_rule": FROZEN_CONFIG.threshold_rule,
            "fit_population": "earlier historical P06 completed fixtures only",
            "refit_matches_frozen": True,
            "floor_matches_declared_rule": True,
            "probability_quantum": FROZEN_CONFIG.probability_quantum,
        },
        "chronological_cv_leaderboard": cv_rows,
        "cv_best_row": cv_rows[0],
        "frozen_candidate_cv_row": frozen_cv_row,
        "frozen_selection_note": (
            "Frozen candidate uses the predeclared moderate ridge l2=1.0 "
            "a1_a2_diff family; its chronological CV result is reported "
            "alongside the full leaderboard without using the later block."),
        "selection_stability": _stability(rows, candidate_pick),
        "comparators": metrics,
        "probability_quality": probability_quality,
        "membership": membership,
        "target_check": {
            "historical_target": "approximately 72-75% graded accuracy at 40-50% coverage",
            "candidate_all_accuracy": candidate_all["accuracy"],
            "candidate_all_coverage": candidate_all["coverage"],
            "candidate_later_accuracy": candidate_later["accuracy"],
            "candidate_later_coverage": candidate_later["coverage"],
            "target_met_on_historical_all": objective_met,
            "not_a_promotion_or_live_claim": True,
        },
        "boundaries": {
            "production_policy_changed": False,
            "independent_validation_available": False,
            "no_provider_or_database_calls": True,
            "no_threshold_tuning_on_later_block": True,
        },
    }
    report["checks"] = consistency_checks(report)
    return report


def consistency_checks(report: dict[str, Any]) -> list[str]:
    problems = []
    pop = report["population"]
    if pop["earlier_eligible"] + pop["later_eligible"] != pop["eligible"]:
        problems.append("period split does not equal eligible")
    for name, block in report["comparators"].items():
        for subset in ("all", "earlier", "later"):
            m = block[subset]
            if m["graded_completed"] > m["selected"] or m["selected"] > m["eligible"]:
                problems.append(f"{name}.{subset}: denominator order invalid")
            if m["correct"] + m["incorrect"] != m["graded_completed"]:
                problems.append(f"{name}.{subset}: correct+incorrect mismatch")
            if m["graded_completed"] and abs(m["accuracy"] - m["correct"] / m["graded_completed"]) > 1e-9:
                problems.append(f"{name}.{subset}: accuracy mismatch")
    if not report["frozen_configuration"]["refit_matches_frozen"]:
        problems.append("frozen config refit mismatch")
    return problems


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 22 Manager research candidate",
        "",
        f"Candidate `{report['candidate_version']}`. Classification: "
        f"`{report['classification']}`. No production policy change.",
        "",
        f"Population: {report['population']['eligible']} eligible / "
        f"{report['population']['completed']} completed; earlier "
        f"{report['population']['earlier_eligible']} / {report['population']['earlier_completed']}; "
        f"later {report['population']['later_eligible']} / {report['population']['later_completed']}.",
        "",
        "## Frozen configuration",
        "",
        f"- Features: `{report['frozen_configuration']['features']}`",
        f"- Coefficients: `{report['frozen_configuration']['coefficients']}`",
        f"- Selection floor: `{report['frozen_configuration']['floor']}`",
        f"- Ridge L2: `{report['frozen_configuration']['ridge_l2']}`",
        f"- Frozen on: {report['frozen_configuration']['fit_population']}",
        f"- Refit verification: `{report['frozen_configuration']['refit_matches_frozen']}`",
        "",
        "## Before/after comparison",
        "",
        "| Arm | All selected / cov / acc | Earlier acc / cov | Later acc / cov | All Brier | All log loss |",
        "|---|---|---|---|---:|---:|",
    ]
    for name, block in report["comparators"].items():
        a, e, l = block["all"], block["earlier"], block["later"]
        def pct(v):
            return "-" if v is None else f"{v:.2%}"
        def num(v):
            return "-" if v is None else f"{v:.5f}"
        lines.append(
            f"| {name} | {a['selected']} / {pct(a['coverage'])} / {pct(a['accuracy'])} | "
            f"{pct(e['accuracy'])} / {pct(e['coverage'])} | {pct(l['accuracy'])} / {pct(l['coverage'])} | "
            f"{num(a['brier_selected'])} | {num(a['log_loss_selected'])} |")
    lines += [
        "",
        "## Probability quality on all eligible completed fixtures",
        "",
        "| Arm | Issued | Graded | Brier | Log loss | Direction accuracy |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, q in report["probability_quality"].items():
        lines.append(
            f"| {name} | {q['issued']} | {q['graded']} | "
            f"{q['brier'] if q['brier'] is not None else '-'} | "
            f"{q['log_loss'] if q['log_loss'] is not None else '-'} | "
            f"{q['accuracy'] if q['accuracy'] is not None else '-'} |")
    lines += [
        "",
        "## Membership transitions",
        "",
    ]
    for name, m in report["membership"].items():
        lines.append(
            f"- {name}: left {m['left']}, right {m['right']}, shared {m['shared']}, "
            f"left-only {m['left_only']}, right-only {m['right_only']}; shared correct "
            f"{m['shared']['left_correct']} / {m['shared']['right_correct']}")
    lines += [
        "",
        "## Selection stability",
        "",
        f"{report['selection_stability']}",
        "",
        "## Target check",
        "",
        f"{report['target_check']}",
        "",
        "## Consistency checks",
        "",
        "All consistency checks passed." if not report["checks"]
        else "\n".join(f"- {p}" for p in report["checks"]),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p06-dir", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    report = analyze(args.p06_dir)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
                             encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({
        "candidate_all": report["comparators"]["research_manager_evidence_weighted_v1"]["all"],
        "candidate_later": report["comparators"]["research_manager_evidence_weighted_v1"]["later"],
        "problems": report["checks"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
