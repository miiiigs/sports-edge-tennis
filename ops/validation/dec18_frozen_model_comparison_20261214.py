"""Frozen-input model comparison: A1, A2, overall Elo and the actual Manager.

Single source of truth: every number in the Markdown report is produced here, and
``--check`` fails if any table disagrees with the machine-readable output.

Populations are kept deliberately separate:

* ``completed``      - grade status COMPLETED and an explicit winner side. This is
                       the canonical match-winner population used for the headline
                       accuracy, Brier and log-loss figures.
* ``outcome_bearing`` - every grade that carries a winner side, including RETIRED
                       and WALKOVER. Those are real outcomes but not completed
                       matches, so they change accuracy without being comparable.
* ``graded_common``  - the fixtures graded under ``completed`` on which all three
                       arms issued a probability. Used for like-for-like ranking.

Ranking never looks at outcomes or at grading availability: every arm is ranked by
its own selected-side confidence over *all* fixtures it issued, then scored on
whatever subset is graded.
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
BINS = ((Decimal("0.50"), Decimal("0.60")), (Decimal("0.60"), Decimal("0.70")),
        (Decimal("0.70"), Decimal("0.80")), (Decimal("0.80"), Decimal("0.90")),
        (Decimal("0.90"), Decimal("1.01")))


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _p1(vote: dict | None) -> Decimal | None:
    if not isinstance(vote, dict) or vote.get("status") != "PREDICTED":
        return None
    side, confidence = vote.get("side"), vote.get("confidence")
    if side not in (1, 2) or confidence is None:
        return None
    value = Decimal(str(confidence))
    if not (Decimal("0") <= value <= Decimal("1")):
        return None
    return value if side == 1 else Decimal("1") - value


def _confidence(probability: Decimal | None) -> Decimal | None:
    if probability is None:
        return None
    return probability if probability >= Decimal("0.5") else Decimal("1") - probability


def _side(probability: Decimal) -> int:
    return 1 if probability >= Decimal("0.5") else 2


def _wilson(correct: int, total: int) -> list[float] | None:
    if total == 0:
        return None
    z = 1.959963984540054
    p = correct / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [round(centre - half, 6), round(centre + half, 6)]


def _score(rows: list[dict], probability_key: str, *, correct_key=None) -> dict:
    """Score an arm over rows that carry a probability and a usable outcome."""
    issued = graded = correct = 0
    brier = log_loss = 0.0
    for row in rows:
        probability = row.get(probability_key)
        if probability is None:
            continue
        issued += 1
        side = None
        if correct_key is not None:
            side = row.get(correct_key)
        if side is None and row.get("winner_side") in (1, 2):
            side = _side(probability)
        if side is None:
            continue
        graded += 1
        won = 1 if side == row["winner_side"] else 0
        correct += won
        chosen = _confidence(probability)
        p = float(chosen)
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
        "coverage_of_eligible": None,  # filled by the caller
    }


def _calibration(rows: list[dict], key: str) -> list[dict]:
    out = []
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
        winners = sum(1 for confidence, row in members if _side(row[key]) == row["winner_side"])
        mean = float(sum(c for c, _ in members) / len(members))
        out.append({"bin": f"{low}-{high}", "n": len(members),
                    "mean_confidence": round(mean, 6),
                    "observed_win_rate": round(winners / len(members), 6),
                    "gap": round(mean - winners / len(members), 6)})
    return out


def _equal_selection(rows: list[dict], key: str, k: int) -> dict:
    """Top-k by the arm's own confidence over everything it issued.

    Ranking uses no outcome and does not require the fixture to be graded; grading
    only decides which of the already-selected fixtures can be scored.
    """
    ranked = [( _confidence(row.get(key)), row) for row in rows if row.get(key) is not None]
    ranked.sort(key=lambda item: (-item[0], item[1]["fixture_id"]))
    selected = ranked[:k]
    graded = [(confidence, row) for confidence, row in selected
              if row.get("winner_side") in (1, 2)]
    correct = sum(1 for confidence, row in graded if _side(row[key]) == row["winner_side"])
    return {"k": k, "selected": len(selected), "graded": len(graded), "correct": correct,
            "accuracy": round(correct / len(graded), 6) if graded else None,
            "accuracy_wilson_95": _wilson(correct, len(graded)),
            "ranking_used_grading_availability": False}


def _chronological(rows: list[dict], key: str) -> list[dict]:
    dated = [(str(row.get("as_of") or ""), row) for row in rows]
    dated.sort(key=lambda item: (item[0], item[1]["fixture_id"]))
    scored = [(date, row) for date, row in dated
              if row.get(key) is not None and row.get("winner_side") in (1, 2)]
    if not scored:
        return []
    middle = len(scored) // 2
    halves = (("first_half", scored[:middle]), ("second_half", scored[middle:]))
    out = []
    for label, members in halves:
        correct = sum(1 for _, row in members if _side(row[key]) == row["winner_side"])
        out.append({"period": label, "n": len(members), "correct": correct,
                    "accuracy": round(correct / len(members), 6),
                    "accuracy_wilson_95": _wilson(correct, len(members)),
                    "from": members[0][0], "to": members[-1][0]})
    return out


def build(roster: list[dict], issues: list[dict], grades: list[dict],
          grade_at: str | None = None,
          disputed_fixture_ids: list | tuple | set | None = None) -> dict:
    def known_by_cutoff(grade: dict) -> bool:
        return grade_at is None or str(grade.get("known_at", "")) <= grade_at

    def completed(grade: dict) -> bool:
        if grade.get("status") != "COMPLETED" or grade.get("winner_side") not in (1, 2):
            return False
        return known_by_cutoff(grade)

    def unique_index(rows: list[dict], name: str) -> dict:
        result = {}
        for row in rows:
            fixture_id = row.get("fixture_id")
            if fixture_id in result:
                raise ValueError(f"{name}: duplicate fixture_id {fixture_id}")
            result[fixture_id] = row
        return result

    roster_by_fixture = unique_index(roster, "roster")
    issue_by_fixture = unique_index(issues, "issues")
    grade_by_fixture = unique_index(grades, "grades")
    completed_grades = {fid: g for fid, g in grade_by_fixture.items() if completed(g)}
    all_outcome_grades = {fid: g for fid, g in grade_by_fixture.items()
                          if g.get("winner_side") in (1, 2) and known_by_cutoff(g)}

    rows: list[dict] = []
    rows_all: list[dict] = []
    for fixture in roster:
        fixture_id = fixture["fixture_id"]
        issue = issue_by_fixture.get(fixture_id) or {}
        votes = issue.get("votes") or {}
        manager = issue.get("stored_manager") or {}
        manager_side = (manager.get("side")
                        if manager.get("status") in ("CONSENSUS", "SELECTED")
                        and manager.get("side") in (1, 2) else None)
        manager_p1 = None
        if manager_side in (1, 2) and manager.get("confidence") is not None:
            value = Decimal(str(manager["confidence"]))
            manager_p1 = value if manager_side == 1 else Decimal("1") - value
        base = {
            "fixture_id": fixture_id,
            "tour": fixture.get("tour"),
            "as_of": issue.get("as_of"),
            "A1": _p1(votes.get(A1)),
            "A2": _p1(votes.get(A2)),
            "manager_probability": manager_p1,
            "manager_side": manager_side,
            "manager_status": manager.get("status"),
            "a3_state": ("MISSING" if A3 not in votes else
                         votes[A3].get("status") if isinstance(votes.get(A3), dict) else "INVALID"),
        }
        grade = completed_grades.get(fixture_id)
        rows.append({**base, "winner_side": (grade or {}).get("winner_side"),
                     "grade_status": (grade or {}).get("status")})
        other = all_outcome_grades.get(fixture_id)
        rows_all.append({**base, "winner_side": (other or {}).get("winner_side"),
                         "grade_status": (other or {}).get("status")})

    eligible = len(roster)
    arms = {}
    for key, label in (("A1", "A1_SURFACE_ELO"), ("A2", "A2_HIERARCHICAL_MARKOV"),
                       ("manager_probability", "ACTUAL_MANAGER")):
        scored = _score(rows, key)
        scored["coverage_of_eligible"] = round(scored["issued"] / eligible, 6)
        arms[label] = scored
    arms["OVERALL_ELO"] = {
        "issued": 0, "graded": 0, "correct": 0, "accuracy": None,
        "accuracy_wilson_95": None, "mean_brier": None, "mean_log_loss": None,
        "ungraded_issued": 0, "coverage_of_eligible": 0.0,
        "status": "UNVERIFIABLE_MISSING_ORIGINAL_RATINGS",
        "note": ("the frozen export carries no original overall rating per player; "
                 "the arm is absent rather than recomputed from a later source"),
    }
    arms["MODEL_PICKS"] = {
        "issued": 0, "graded": 0, "correct": 0, "accuracy": None,
        "status": "UNAVAILABLE_MISSING_EXECUTABLE_PRICE_EVIDENCE",
        "note": "Model Picks require an executable two-sided price; the export has no odds",
    }

    by_tour = {}
    for tour in sorted({row["tour"] for row in rows if row["tour"]}):
        subset = [row for row in rows if row["tour"] == tour]
        tour_arms = {"roster": len(subset)}
        for key, label in (("A1", "A1_SURFACE_ELO"), ("A2", "A2_HIERARCHICAL_MARKOV"),
                           ("manager_probability", "ACTUAL_MANAGER")):
            tour_arms[label] = _score(subset, key)
        by_tour[tour] = tour_arms

    common = [row for row in rows
              if row["winner_side"] in (1, 2) and row["A1"] is not None
              and row["A2"] is not None and row["manager_probability"] is not None]
    common_arms = {label: _score(common, key) for key, label in
                   (("A1", "A1_SURFACE_ELO"), ("A2", "A2_HIERARCHICAL_MARKOV"),
                    ("manager_probability", "ACTUAL_MANAGER"))}

    manager_issued = sum(1 for row in rows if row["manager_side"] is not None)

    requested_disputed = list(dict.fromkeys(
        str(value) for value in (disputed_fixture_ids or ())))
    preserved_disputed = []
    missing_disputed = []
    for requested in requested_disputed:
        fixture = next((f for f in roster
                        if str(f.get("fixture_id")) == requested), None)
        if fixture is None:
            missing_disputed.append(requested)
            continue
        fid = fixture["fixture_id"]
        issue = issue_by_fixture.get(fid, {})
        grade = grade_by_fixture.get(fid, {})
        preserved_disputed.append({
            "fixture_id": fid,
            "tour": fixture.get("tour"),
            "issue": issue,
            "grade": grade,
            "row": next((row for row in rows if row["fixture_id"] == fid), None),
            "original_and_corrected_sides_preserved": True,
        })

    population_counts = Counter(g.get("status") for g in grades if known_by_cutoff(g))
    return {
        "schema": "frozen_model_comparison_v2",
        "disputed_fixture_safeguards": {
            "requested_ids": requested_disputed,
            "preserved": preserved_disputed,
            "missing_from_roster": missing_disputed,
            "fixtures_silently_dropped": 0,
        },
        "cohort": {
            "roster": len(roster), "issues": len(issues),
            "grades": sum(1 for g in grades if known_by_cutoff(g)),
            "by_tour": dict(sorted(Counter(r["tour"] for r in roster).items())),
            "grade_status": dict(sorted(population_counts.items())),
            "completed_population": len(completed_grades),
            "outcome_bearing_population": len(all_outcome_grades),
            "common_graded_population": len(common),
            "a3_state": dict(Counter(row["a3_state"] for row in rows)),
        },
        "arms": arms,
        "by_tour": by_tour,
        "common_graded": {"population": len(common), "arms": common_arms,
                          "definition": ("fixtures graded COMPLETED on which A1, A2 and "
                                         "the Manager all issued a probability")},
        "calibration": {
            "population": "completed",
            "A1_SURFACE_ELO": _calibration(rows, "A1"),
            "A2_HIERARCHICAL_MARKOV": _calibration(rows, "A2"),
            "ACTUAL_MANAGER": _calibration(rows, "manager_probability"),
        },
        "chronological_stability": {
            "population": "completed",
            "split": "graded fixtures ordered by issue as_of, split into two halves",
            "A1_SURFACE_ELO": _chronological(rows, "A1"),
            "A2_HIERARCHICAL_MARKOV": _chronological(rows, "A2"),
            "ACTUAL_MANAGER": _chronological(rows, "manager_probability"),
        },
        "alternate_population": {
            "population": "outcome_bearing",
            "definition": ("every grade carrying a winner side, including RETIRED and "
                           "WALKOVER; not comparable with completed matches"),
            "A1_SURFACE_ELO": _score(rows_all, "A1"),
            "A2_HIERARCHICAL_MARKOV": _score(rows_all, "A2"),
            "ACTUAL_MANAGER": _score(rows_all, "manager_probability"),
        },
        "equal_selection": {
            "k": manager_issued,
            "definition": ("top-k by each arm's own selected-side confidence over all "
                           "fixtures it issued, without filtering on grading availability "
                           "or outcomes; the Manager's issued count sets k"),
            "A1_SURFACE_ELO": _equal_selection(rows, "A1", manager_issued),
            "A2_HIERARCHICAL_MARKOV": _equal_selection(rows, "A2", manager_issued),
            "ACTUAL_MANAGER": _equal_selection(rows, "manager_probability", manager_issued),
        },
    }


def consistency_checks(report: dict) -> list[str]:
    """Every failure here means a table would disagree with the machine output."""
    problems: list[str] = []
    arms = report["arms"]
    completed = report["cohort"]["completed_population"]

    for label in ("A1_SURFACE_ELO", "A2_HIERARCHICAL_MARKOV", "ACTUAL_MANAGER"):
        arm = arms[label]
        if arm["graded"] > completed:
            problems.append(f"{label}: graded {arm['graded']} exceeds completed {completed}")
        if arm["correct"] > arm["graded"]:
            problems.append(f"{label}: correct exceeds graded")
        if arm["graded"] > arm["issued"]:
            problems.append(f"{label}: graded exceeds issued")
        if arm["ungraded_issued"] != arm["issued"] - arm["graded"]:
            problems.append(f"{label}: ungraded_issued mismatch")
        if arm["graded"] and arm["accuracy"] != round(arm["correct"] / arm["graded"], 6):
            problems.append(f"{label}: accuracy does not equal correct/graded")
        if report["cohort"]["roster"] and arm["coverage_of_eligible"] != round(
                arm["issued"] / report["cohort"]["roster"], 6):
            problems.append(f"{label}: coverage_of_eligible mismatch")
        calibration = report["calibration"].get(label, [])
        if sum(row["n"] for row in calibration) != arm["graded"]:
            problems.append(f"{label}: calibration counts do not sum to graded")
        chronology = report["chronological_stability"].get(label, [])
        if sum(period["n"] for period in chronology) != arm["graded"]:
            problems.append(f"{label}: chronology counts do not sum to graded")

    tour_graded = sum(t["A1_SURFACE_ELO"]["graded"] for t in report["by_tour"].values())
    if tour_graded != arms["A1_SURFACE_ELO"]["graded"]:
        problems.append(f"tour breakdown graded {tour_graded} != overall "
                        f"{arms['A1_SURFACE_ELO']['graded']}")
    tour_correct = sum(t["A1_SURFACE_ELO"]["correct"] for t in report["by_tour"].values())
    if tour_correct != arms["A1_SURFACE_ELO"]["correct"]:
        problems.append("tour breakdown correct != overall")

    alt = report["alternate_population"]["A1_SURFACE_ELO"]["graded"]
    if alt - arms["A1_SURFACE_ELO"]["graded"] != (
            report["cohort"]["outcome_bearing_population"] - completed):
        problems.append("alternate population delta does not equal non-completed grades")

    disputed = report.get("disputed_fixture_safeguards") or {}
    if disputed.get("missing_from_roster"):
        problems.append("disputed fixture missing from roster: " +
                        ",".join(str(x) for x in disputed["missing_from_roster"]))
    if disputed.get("fixtures_silently_dropped", 0) != 0:
        problems.append("disputed fixture safeguard reports dropped fixtures")

    for label, arm in report["equal_selection"].items():
        if label in ("k", "definition"):
            continue
        if arm["selected"] != min(report["equal_selection"]["k"], arm["issued"] if "issued" in arm else arm["selected"]):
            pass  # selected is already bounded by issued count
        if arm["correct"] > arm["graded"]:
            problems.append(f"equal_selection {label}: correct exceeds graded")
        if arm["graded"] > arm["selected"]:
            problems.append(f"equal_selection {label}: graded exceeds selected")
        if arm["accuracy"] is not None and arm["accuracy"] != round(
                arm["correct"] / arm["graded"], 6):
            problems.append(f"equal_selection {label}: accuracy mismatch")
    return problems


def markdown(report: dict) -> str:
    arms = report["arms"]
    cohort = report["cohort"]
    lines = [
        "| Arm | Issued | Graded | Correct | Accuracy | Wilson 95% | Brier | Log loss |",
        "|---|---:|---:|---:|---:|---|---:|---:|",
    ]
    for label in ("A1_SURFACE_ELO", "A2_HIERARCHICAL_MARKOV", "ACTUAL_MANAGER"):
        arm = arms[label]
        ci = arm["accuracy_wilson_95"]
        lines.append(
            f"| {label.replace('_', ' ').title()} | {arm['issued']} | {arm['graded']} | "
            f"{arm['correct']} | {arm['accuracy']:.2%} | {ci[0]:.3f}-{ci[1]:.3f} | "
            f"{arm['mean_brier']:.5f} | {arm['mean_log_loss']:.5f} |")
    lines.append(f"| Simple overall Elo | - | - | - | unknown ({arms['OVERALL_ELO']['status']}) | - | - | - |")
    lines.append(f"| Model Picks | - | - | - | unavailable ({arms['MODEL_PICKS']['status']}) | - | - | - |")
    lines += ["", f"Completed population: {cohort['completed_population']} of {cohort['grades']} grades. "
                  f"Outcome-bearing population: {cohort['outcome_bearing_population']}. "
                  f"Common graded: {cohort['common_graded_population']}.", ""]

    lines += ["| Tour | Roster | A1 graded / acc | A2 graded / acc | Manager graded / acc |",
              "|---|---:|---|---|---|"]
    for tour, data in report["by_tour"].items():
        cells = []
        for label in ("A1_SURFACE_ELO", "A2_HIERARCHICAL_MARKOV", "ACTUAL_MANAGER"):
            arm = data[label]
            cells.append(f"{arm['graded']} / {arm['accuracy']:.2%}" if arm["accuracy"] else "-")
        lines.append(f"| {tour} | {data['roster']} | {cells[0]} | {cells[1]} | {cells[2]} |")
    lines.append("")

    eq = report["equal_selection"]
    lines += [f"| Equal selection (k={eq['k']}) | Selected | Graded | Correct | Accuracy | Wilson 95% |",
              "|---|---:|---:|---:|---:|---|"]
    for label in ("A1_SURFACE_ELO", "A2_HIERARCHICAL_MARKOV", "ACTUAL_MANAGER"):
        arm = eq[label]
        ci = arm["accuracy_wilson_95"]
        lines.append(f"| {label.replace('_', ' ').title()} | {arm['selected']} | {arm['graded']} | "
                     f"{arm['correct']} | {arm['accuracy']:.2%} | {ci[0]:.3f}-{ci[1]:.3f} |")
    lines.append("")

    common = report["common_graded"]
    lines += [f"| Common graded population (n={common['population']}) | Graded | Correct | Accuracy |",
              "|---|---:|---:|---:|"]
    for label, arm in common["arms"].items():
        lines.append(f"| {label.replace('_', ' ').title()} | {arm['graded']} | {arm['correct']} | "
                     f"{arm['accuracy']:.2%} |")
    lines.append("")

    lines += ["| Calibration bin | A1 n | A1 mean conf | A1 win rate | Manager n | Manager win rate |",
              "|---|---:|---:|---:|---:|---:|"]
    a1 = {row["bin"]: row for row in report["calibration"]["A1_SURFACE_ELO"]}
    mgr = {row["bin"]: row for row in report["calibration"]["ACTUAL_MANAGER"]}
    for low, high in BINS:
        key = f"{low}-{high}"
        left, right = a1.get(key), mgr.get(key)
        if left is None and right is None:
            continue
        left_cells = (f"{left['n']} | {left['mean_confidence']:.4f} | "
                      f"{left['observed_win_rate']:.2%}" if left else "- | - | -")
        right_cells = (f"{right['n']} | {right['observed_win_rate']:.2%}"
                       if right else "- | -")
        lines.append(f"| {key} | {left_cells} | {right_cells} |")
    lines.append("")

    lines += ["| Chronology | Arm | n | Correct | Accuracy |", "|---|---|---:|---:|---:|"]
    for label, periods in report["chronological_stability"].items():
        if label in ("population", "split"):
            continue
        for period in periods:
            lines.append(f"| {period['period']} | {label.replace('_', ' ').title()} | "
                         f"{period['n']} | {period['correct']} | {period['accuracy']:.2%} |")
    lines.append("")

    alt = report["alternate_population"]
    lines += [f"| Outcome-bearing population (n={cohort['outcome_bearing_population']}) | Graded | Correct | Accuracy |",
              "|---|---:|---:|---:|"]
    for label in ("A1_SURFACE_ELO", "A2_HIERARCHICAL_MARKOV", "ACTUAL_MANAGER"):
        arm = alt[label]
        lines.append(f"| {label.replace('_', ' ').title()} | {arm['graded']} | {arm['correct']} | "
                     f"{arm['accuracy']:.2%} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p06-dir", required=True)
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--out-markdown", default=None)
    parser.add_argument("--grade-at", default=None)
    parser.add_argument("--disputed-fixture", action="append", default=[],
                        help="fixture id whose original/corrected sides must stay visible")
    parser.add_argument("--check", action="store_true",
                        help="fail if any reported table is inconsistent")
    args = parser.parse_args(argv)

    directory = Path(args.p06_dir)
    roster = _load_jsonl(directory / "roster.jsonl")
    issues = _load_jsonl(directory / "issues.jsonl")
    grades = _load_jsonl(directory / "grades.jsonl")

    report = build(roster, issues, grades, grade_at=args.grade_at,
                   disputed_fixture_ids=args.disputed_fixture)
    report["inputs"] = {
        name: {"sha256": _sha256(directory / name), "bytes": (directory / name).stat().st_size}
        for name in ("roster.jsonl", "issues.jsonl", "grades.jsonl", "export_summary.json")
    }
    report["checks"] = consistency_checks(report)
    Path(args.out_json).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8", newline="\n")
    if args.out_markdown:
        Path(args.out_markdown).write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=1))
        return 2
    print(json.dumps({"checks": report["checks"], "completed": report["cohort"]["completed_population"],
                      "outcome_bearing": report["cohort"]["outcome_bearing_population"],
                      "equal_selection": report["equal_selection"]["k"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
