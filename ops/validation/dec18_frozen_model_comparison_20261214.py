"""Frozen-input model comparison: A1, A2, overall Elo and the actual Manager.

Uses the 13 December P06 export (681-fixture frozen roster, 681 original issues,
663 grades) exactly as supplied. No database, no provider, no network.

What is compared on the *same* fixtures:

* A1 - Agent 1 surface Elo vote, oriented to player one.
* A2 - Agent 2 hierarchical Markov vote, oriented to player one.
* overall Elo - ``1 / (1 + 10 ** ((r2 - r1) / 400))`` on the original ratings.
* actual Manager - the stored Manager status/side/confidence, never recomputed.

Facts that would need input the frozen export does not carry are reported as
missing, not estimated. In particular the export has no original overall ratings,
so the Elo arm is reported as unverifiable rather than filled from a later source.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from decimal import Decimal
from pathlib import Path

A1 = "AGENT_1_SURFACE_ELO"
A2 = "AGENT_2_HIERARCHICAL_MARKOV"
A3 = "AGENT_3_INTRANSITIVITY"


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _p1(vote: dict | None) -> Decimal | None:
    """Orientation-preserving player-one probability from a selected-side vote."""
    if not isinstance(vote, dict) or vote.get("status") != "PREDICTED":
        return None
    side, confidence = vote.get("side"), vote.get("confidence")
    if side not in (1, 2) or confidence is None:
        return None
    value = Decimal(str(confidence))
    if not (Decimal("0") <= value <= Decimal("1")):
        return None
    return value if side == 1 else Decimal("1") - value


def _wilson(correct: int, total: int) -> list[float] | None:
    if total == 0:
        return None
    z = 1.959963984540054
    p = correct / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [round(centre - half, 6), round(centre + half, 6)]


def _arm(rows: list[dict], key: str) -> dict:
    """Score one arm: issued selections, graded join, accuracy, Brier, log loss."""
    issued = graded = correct = 0
    brier = log_loss = 0.0
    for row in rows:
        probability = row.get(key)
        if probability is None:
            continue
        issued += 1
        if row.get("winner_side") is None:
            continue
        graded += 1
        outcome = 1 if row["winner_side"] == 1 else 0
        guess = 1 if probability >= Decimal("0.5") else 0
        correct += int(guess == outcome)
        # Probability of the side actually selected by the arm, not of player one.
        chosen = probability if probability >= Decimal("0.5") else Decimal("1") - probability
        p = float(chosen)
        won = 1 if guess == outcome else 0
        brier += (p - won) ** 2
        p = min(max(p, 1e-12), 1 - 1e-12)
        log_loss -= math.log(p if won else 1 - p)
    return {
        "issued": issued,
        "graded": graded,
        "correct": correct,
        "accuracy": round(correct / graded, 6) if graded else None,
        "accuracy_wilson_95": _wilson(correct, graded),
        "mean_brier": round(brier / graded, 6) if graded else None,
        "mean_log_loss": round(log_loss / graded, 6) if graded else None,
        "ungraded_issued": issued - graded,
    }



BINS = ((Decimal("0.50"), Decimal("0.60")), (Decimal("0.60"), Decimal("0.70")),
        (Decimal("0.70"), Decimal("0.80")), (Decimal("0.80"), Decimal("0.90")),
        (Decimal("0.90"), Decimal("1.01")))


def _confidence(probability: Decimal | None) -> Decimal | None:
    """Selected-side confidence; ranking only, never outcome-informed."""
    if probability is None:
        return None
    return probability if probability >= Decimal("0.5") else Decimal("1") - probability


def _calibration(rows: list[dict], key: str) -> list[dict]:
    """Reliability bins on the selected-side probability. No threshold is tuned."""
    bins = []
    for low, high in BINS:
        members = []
        for row in rows:
            confidence = _confidence(row.get(key))
            if confidence is None or row.get("winner_side") not in (1, 2):
                continue
            if low <= confidence < high:
                members.append((confidence, row))
        if not members:
            continue
        winners = sum(1 for confidence, row in members
                      if (1 if row["winner_side"] == 1 else 2) ==
                      (1 if row[key] >= Decimal("0.5") else 2))
        bins.append({
            "bin": f"{low}-{high}",
            "n": len(members),
            "mean_confidence": round(float(sum(c for c, _ in members) / len(members)), 6),
            "observed_win_rate": round(winners / len(members), 6),
            "gap": round(float(sum(c for c, _ in members) / len(members)) - winners / len(members), 6),
        })
    return bins


def _equal_coverage(rows: list[dict], key: str, k: int) -> dict:
    """Top-k by confidence among graded fixtures: same denominator for every arm.

    Selection uses only the model's own confidence, never the outcome, so this is
    an equal-coverage comparison rather than an outcome-optimised threshold.
    """
    ranked = [( _confidence(row.get(key)), row) for row in rows
              if _confidence(row.get(key)) is not None and row.get("winner_side") in (1, 2)]
    ranked.sort(key=lambda item: (-item[0], item[1]["fixture_id"]))
    chosen = ranked[:k]
    correct = 0
    for confidence, row in chosen:
        side = 1 if row[key] >= Decimal("0.5") else 2
        correct += int(side == row["winner_side"])
    return {"k": k, "selected": len(chosen), "correct": correct,
            "accuracy": round(correct / len(chosen), 6) if chosen else None}


def build(roster: list[dict], issues: list[dict], grades: list[dict],
          grade_at: str | None = None) -> dict:
    """Score the arms. ``grade_at`` keeps the replay's own grading definition."""
    def eligible_grade(grade: dict) -> bool:
        if grade.get("status") != "COMPLETED" or grade.get("winner_side") not in (1, 2):
            return False
        if grade_at is None:
            return True
        return str(grade.get("known_at", "")) <= grade_at

    grade_by_fixture = {g["fixture_id"]: g for g in grades if eligible_grade(g)}
    issue_by_fixture = {i["fixture_id"]: i for i in issues}
    roster_ids = {r["fixture_id"] for r in roster}

    rows: list[dict] = []
    for fixture in roster:
        fixture_id = fixture["fixture_id"]
        issue = issue_by_fixture.get(fixture_id)
        grade = grade_by_fixture.get(fixture_id)
        votes = (issue or {}).get("votes") or {}
        manager = (issue or {}).get("stored_manager") or {}
        manager_side = (manager.get("side")
                        if manager.get("status") in ("CONSENSUS", "SELECTED")
                        and manager.get("side") in (1, 2) else None)
        manager_p1 = None
        if manager_side in (1, 2) and manager.get("confidence") is not None:
            value = Decimal(str(manager["confidence"]))
            manager_p1 = value if manager_side == 1 else Decimal("1") - value
        rows.append({
            "fixture_id": fixture_id,
            "tour": fixture.get("tour"),
            "has_issue": issue is not None,
            "A1": _p1(votes.get(A1)),
            "A2": _p1(votes.get(A2)),
            "a3_state": ("MISSING" if A3 not in votes else
                         votes[A3].get("status") if isinstance(votes.get(A3), dict) else "INVALID"),
            "manager_status": manager.get("status"),
            "manager_side": manager_side,
            "manager_probability": manager_p1,
            "winner_side": (grade or {}).get("winner_side"),
            "grade_status": (grade or {}).get("status"),
        })

    by_tour: Counter = Counter()
    for row in rows:
        by_tour[row["tour"]] += 1

    manager_issued = [r for r in rows if r["manager_side"] is not None]
    manager_graded = [r for r in manager_issued if r["winner_side"] in (1, 2)]
    manager_correct = sum(1 for r in manager_graded if r["manager_side"] == r["winner_side"])

    agreement = Counter()
    for row in rows:
        if row["A1"] is None or row["A2"] is None:
            agreement["UNCOMPARABLE"] += 1
            continue
        a1_side = 1 if row["A1"] >= Decimal("0.5") else 2
        a2_side = 1 if row["A2"] >= Decimal("0.5") else 2
        agreement["AGREE" if a1_side == a2_side else "DISAGREE"] += 1

    by_tour: dict = {}
    for tour in sorted({row["tour"] for row in rows if row["tour"]}):
        subset = [row for row in rows if row["tour"] == tour]
        manager_subset = [row for row in subset if row["manager_side"] is not None]
        manager_graded_subset = [row for row in manager_subset
                                 if row["winner_side"] in (1, 2)]
        by_tour[tour] = {
            "roster": len(subset),
            "A1_SURFACE_ELO": _arm(subset, "A1"),
            "A2_HIERARCHICAL_MARKOV": _arm(subset, "A2"),
            "ACTUAL_MANAGER": {
                "issued": len(manager_subset),
                "graded": len(manager_graded_subset),
                "correct": sum(1 for row in manager_graded_subset
                               if row["manager_side"] == row["winner_side"]),
                "accuracy": (round(sum(1 for row in manager_graded_subset
                                       if row["manager_side"] == row["winner_side"])
                                   / len(manager_graded_subset), 6)
                             if manager_graded_subset else None),
            },
        }

    # Manager equal-coverage k: the number of fixtures the shipped Manager actually
    # issued, so every arm is measured on the same denominator without touching
    # any outcome.
    manager_k = len([r for r in rows if r["manager_side"] is not None])

    return {
        "schema": "frozen_model_comparison_v1",
        "by_tour": by_tour,
        "calibration": {
            "A1_SURFACE_ELO": _calibration(rows, "A1"),
            "A2_HIERARCHICAL_MARKOV": _calibration(rows, "A2"),
            "ACTUAL_MANAGER": _calibration(rows, "manager_probability"),
        },
        "equal_coverage": {
            "definition": ("top-k by the arm's own selected-side confidence among graded "
                           "fixtures; k equals the Manager's issued count. No outcome and "
                           "no evaluation-set threshold is used to choose the cut."),
            "k": manager_k,
            "A1_SURFACE_ELO": _equal_coverage(rows, "A1", manager_k),
            "A2_HIERARCHICAL_MARKOV": _equal_coverage(rows, "A2", manager_k),
            "ACTUAL_MANAGER": _equal_coverage(rows, "manager_probability", manager_k),
        },
        "model_picks": {
            "status": "UNAVAILABLE_MISSING_EXECUTABLE_PRICE_EVIDENCE",
            "note": ("Model Picks are publication-eligible selections and require an "
                     "executable two-sided offered price at decision time. The frozen "
                     "export carries no odds, so the arm is missing rather than zero."),
            "issued": 0,
        },
        "cohort": {
            "roster": len(roster),
            "issues": len(issues),
            "grades": len(grades),
            "issues_only_for_roster": sum(1 for f in issue_by_fixture if f not in roster_ids),
            "grades_only_for_roster": sum(1 for f in grade_by_fixture if f not in roster_ids),
            "by_tour": dict(sorted(by_tour.items())),
        },
        "arms": {
            "A1_SURFACE_ELO": _arm(rows, "A1"),
            "A2_HIERARCHICAL_MARKOV": _arm(rows, "A2"),
            "ACTUAL_MANAGER": {
                "issued": len(manager_issued),
                "graded": len(manager_graded),
                "correct": manager_correct,
                "accuracy": round(manager_correct / len(manager_graded), 6) if manager_graded else None,
                "accuracy_wilson_95": _wilson(manager_correct, len(manager_graded)),
                "ungraded_issued": len(manager_issued) - len(manager_graded),
                "status_counts": dict(Counter(r["manager_status"] for r in rows)),
            },
            "OVERALL_ELO": {
                "issued": 0,
                "graded": 0,
                "correct": 0,
                "accuracy": None,
                "status": "UNVERIFIABLE_MISSING_ORIGINAL_RATINGS",
                "note": ("The frozen P06 export carries no original overall rating per player. "
                         "The Elo arm is left absent rather than recomputed from a later rating source."),
            },
        },
        "a3_state_counts": dict(Counter(r["a3_state"] for r in rows)),
        "a1_a2_orientation": dict(agreement),
        "manager_reason_counts": dict(Counter(
            (issue_by_fixture[r["fixture_id"]].get("stored_manager") or {}).get("reason")
            for r in rows if r["has_issue"])),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p06-dir", required=True)
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--grade-at", default=None,
                        help="ISO-8601 UTC cutoff; only COMPLETED grades known by then score")
    args = parser.parse_args(argv)

    directory = Path(args.p06_dir)
    roster = _load_jsonl(directory / "roster.jsonl")
    issues = _load_jsonl(directory / "issues.jsonl")
    grades = _load_jsonl(directory / "grades.jsonl")

    report = build(roster, issues, grades, grade_at=args.grade_at)
    report["inputs"] = {
        name: {"sha256": _sha256(directory / name), "bytes": (directory / name).stat().st_size}
        for name in ("roster.jsonl", "issues.jsonl", "grades.jsonl", "export_summary.json")
    }
    Path(args.out_json).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8", newline="\n")
    print(json.dumps(report["arms"], indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
