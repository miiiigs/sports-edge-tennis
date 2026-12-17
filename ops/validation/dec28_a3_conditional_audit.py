"""December 28 A3 denominator reconciliation and conditional shadow audit.

Part 1 reconciles 607 versus 613 insufficient-support counts offline from the
fixed P06 export (eligible 30-minute screen versus full roster).
Part 2 evaluates predeclared conditional/uncertainty-weighted A3 shadow rules on
the retained loopback snapshot.  It does not tune thresholds or promote A3.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import dec22_a3_research as dec22  # noqa: E402
from dec17_integrated_selection_scorecard import (  # noqa: E402
    A1, A2, A3, EXPECTED, load_bound, p_one, present_grade, stored_pick, ts, vote,
)
from sports_edge_tennis.data import agent3_history as a3h  # noqa: E402
from sports_edge_tennis.validation.agent3_conditional_policy import (  # noqa: E402
    PREDECLARED_POLICIES,
    conditional_a3_contribution,
    reconcile_a3_reason_counts,
)
from sports_edge_tennis.validation.agent3_research_soft_network import (  # noqa: E402
    ResearchMatch,
    SoftNetworkConfig,
    SoftNetworkIndex,
    calibrated_probability,
    fit_logistic_scale,
    predict_soft_network,
)
from sports_edge_tennis.validation.manager_research_candidate import (  # noqa: E402
    select_candidate,
)

SCHEMA = "DEC28_A3_CONDITIONAL_AND_DENOMINATOR_AUDIT_V1"
VARIANTS = {
    "conservative_edge050_shared2_ess1": SoftNetworkConfig(
        edge_min=0.50, min_common_opponents=2, min_kish_ess=1.0,
        allow_unknown_surface=False),
    "conservative_unknown_surface_allowed": SoftNetworkConfig(
        edge_min=0.50, min_common_opponents=2, min_kish_ess=1.0,
        allow_unknown_surface=True),
}


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires loopback snapshot database, got host={host!r}")


def denominator_reconciliation(p06_dir: Path) -> dict[str, Any]:
    roster = load_bound(p06_dir / "roster.jsonl")
    issues = load_bound(p06_dir / "issues.jsonl")
    full: Counter[str] = Counter()
    eligible: Counter[str] = Counter()
    excluded = []
    for fid, fixture in sorted(roster.items()):
        issue = issues[fid]
        reason = issue["votes"][A3].get("reason") or "NONE"
        full[reason] += 1
        lock = ts(issue["locked_at"])
        start = ts(fixture["scheduled_start"])
        if lock <= start - __import__("datetime").timedelta(minutes=30):
            eligible[reason] += 1
        else:
            excluded.append({
                "fixture_id": fid, "reason": reason, "tour": fixture["tour"],
                "locked_at": issue["locked_at"],
                "scheduled_start": fixture["scheduled_start"],
            })
    reconciled = reconcile_a3_reason_counts(dict(full), dict(eligible), excluded)
    return {
        **reconciled,
        "excluded_fixtures": excluded,
        "explanation": (
            "613 is the full 681-row roster count; 607 is the 675-eligible "
            "30-minute-cutoff count. The difference is exactly the six excluded "
            "late-lock fixtures, all INSUFFICIENT_MATCHUP_SUPPORT."),
    }


def _metric_summary(rows: list[dict], p1_key: str) -> dict[str, Any]:
    return dec22._metrics(rows, p1_key)


def _candidate_summary(rows: list[dict], p1_key: str) -> dict[str, Any]:
    selected = []
    for row in rows:
        selection = select_candidate({"p1_a1": row[p1_key], "p1_a2": row["a2_p1"]})
        if selection is not None:
            selected.append((row, selection))
    graded = [(row, sel) for row, sel in selected if row["winner"] in (1, 2)]
    correct = sum(1 for row, sel in graded if sel.side == row["winner"])
    return {
        "selected": len(selected),
        "coverage": len(selected) / len(rows) if rows else None,
        "graded": len(graded),
        "correct": correct,
        "accuracy": correct / len(graded) if graded else None,
    }


def analyze_snapshot(conn: psycopg.Connection, p06_dir: Path) -> dict[str, Any]:
    roster = load_bound(p06_dir / "roster.jsonl")
    issues = load_bound(p06_dir / "issues.jsonl")
    grades = load_bound(p06_dir / "grades.jsonl")
    conn.execute("SET default_transaction_read_only=on")
    max_cutoff = max(dec22._parse_time(issue["as_of"]) for issue in issues.values())
    raw_history = a3h.load_agent3_history(conn, cutoff=max_cutoff)
    matches = []
    for obs in raw_history:
        if obs.outcome_status != "COMPLETED" or obs.winner_side not in (1, 2):
            continue
        visible_at = max(dec22._utc(obs.result_source_observed_at),
                         dec22._utc(obs.result_as_of),
                         dec22._utc(obs.version_source_observed_at),
                         dec22._utc(obs.version_as_of))
        if visible_at >= max_cutoff:
            continue
        matches.append(ResearchMatch(
            match_id=obs.match_id, player_1_id=obs.player_1_id,
            player_2_id=obs.player_2_id, winner_side=obs.winner_side,
            surface=obs.surface, match_start_at=obs.match_start_at,
            visible_at=visible_at))
    index = SoftNetworkIndex(matches)
    targets = dec22._load_targets(conn, issues)
    rows = []
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        eligible = lock <= start - __import__("datetime").timedelta(minutes=30)
        if not eligible:
            continue
        winner = present_grade(grade, lock)
        votes = {agent: vote(agent, body) for agent, body in issue["votes"].items()}
        a1 = p_one(votes[A1])
        a2 = p_one(votes[A2])
        manager = stored_pick(issue["stored_manager"])
        target = targets[fid]
        rows.append({
            "fixture_id": fid, "tour": fixture["tour"],
            "period": "earlier" if lock < dec22.SPLIT else "later",
            "lock": lock, "as_of": asof, "run_id": issue["run_id"],
            "winner": winner, "a1_p1": a1, "a1_side": votes[A1].selection_side
            if votes[A1].prediction_status == "PREDICTED" else None,
            "a2_p1": a2, "a2_side": votes[A2].selection_side
            if votes[A2].prediction_status == "PREDICTED" else None,
            "manager_side": manager.side if manager else None,
            "manager_status": issue["stored_manager"]["status"],
            "manager_reason": issue["stored_manager"]["reason"],
            "target": target,
        })
    results_by_variant: dict[str, dict[str, Any]] = {}
    for name, config in VARIANTS.items():
        for row in rows:
            target = row["target"]
            result = predict_soft_network(
                index, player_1_id=target["player_1_id"],
                player_2_id=target["player_2_id"], surface=target["surface"],
                cutoff=target["cutoff"], config=config)
            issued = result["status"] == "EXPERIMENTAL_PREDICTION"
            row[f"{name}_p1"] = Decimal(str(result["player_1_probability"])) if issued else None
            row[f"{name}_side"] = result.get("selection_side")
            row[f"{name}_reason"] = result.get("reason")
            row[f"{name}_score"] = result.get("diagnostics", {}).get("score")
            row[f"{name}_kish"] = result.get("diagnostics", {}).get("kish_ess", 0.0)
        fit_rows = [row for row in rows
                    if row["period"] == "earlier" and row["winner"] in (1, 2)
                    and row[f"{name}_score"] is not None]
        slope = fit_logistic_scale(
            [(float(row[f"{name}_score"]), 1 if row["winner"] == 1 else 0)
             for row in fit_rows], initial=0.85, l2=0.1) if len(fit_rows) >= 10 else 0.85
        for row in rows:
            score = row[f"{name}_score"]
            if row[f"{name}_p1"] is None or score is None:
                row[f"{name}_cal_p1"] = None
            else:
                row[f"{name}_cal_p1"] = calibrated_probability(float(score), slope)
        issued_rows = [row for row in rows if row[f"{name}_p1"] is not None]
        completed_issued = [row for row in issued_rows if row["winner"] in (1, 2)]
        policy_reports = {}
        for policy in PREDECLARED_POLICIES:
            for row in rows:
                cal_p1 = row[f"{name}_cal_p1"]
                side = row[f"{name}_side"]
                confidence = max(cal_p1, 1.0 - cal_p1) if cal_p1 is not None else None
                decision = conditional_a3_contribution(
                    a1_p1=float(row["a1_p1"]),
                    a3_calibrated_p1=cal_p1, a3_side=side,
                    a3_confidence=confidence,
                    kish_ess=float(row[f"{name}_kish"] or 0.0),
                    policy=policy)
                row[f"cond_{policy.name}_used"] = decision["used"]
                row[f"cond_{policy.name}_p1"] = Decimal(str(decision["blended_p1"])) \
                    if decision["used"] else None
                row[f"cond_{policy.name}_reason"] = decision["reason"]
                row[f"cond_{policy.name}_weight"] = decision["weight"]
            used_rows = [row for row in rows if row[f"cond_{policy.name}_used"]]
            used_completed = [row for row in used_rows if row["winner"] in (1, 2)]
            manager_changed = added = added_graded = added_correct = 0
            for row in rows:
                used = row[f"cond_{policy.name}_used"]
                a3_p1 = row[f"{name}_cal_p1"] if used else None
                a3_side = row[f"{name}_side"] if used else None
                decision = dec22._manager_decision(row, a3_p1, a3_side)
                if (decision["status"], decision["reason"], decision["side"]) != (
                        row["manager_status"], row["manager_reason"], row["manager_side"]):
                    manager_changed += 1
                if decision["side"] is not None and row["manager_side"] is None:
                    added += 1
                    if row["winner"] in (1, 2):
                        added_graded += 1
                        if decision["side"] == row["winner"]:
                            added_correct += 1
            policy_reports[policy.name] = {
                "policy": policy.as_dict(),
                "used_fixtures": len(used_rows),
                "used_completed": len(used_completed),
                "used_fixture_ids_sha256": __import__("hashlib").sha256(
                    ",".join(map(str, sorted(row["fixture_id"] for row in used_rows))).encode()
                ).hexdigest(),
                "reason_counts_all_eligible": dict(sorted(Counter(
                    row[f"cond_{policy.name}_reason"] for row in rows).items())),
                "on_conditionally_used_completed": {
                    "n": len(used_completed),
                    "a1_only": _metric_summary(used_completed, "a1_p1"),
                    "conditional_blend": _metric_summary(
                        used_completed, f"cond_{policy.name}_p1"),
                    "calibrated_a3_only": _metric_summary(
                        used_completed, f"{name}_cal_p1"),
                    "brier_delta_blend_minus_a1": (
                        _metric_summary(used_completed, f"cond_{policy.name}_p1")["brier"]
                        - _metric_summary(used_completed, "a1_p1")["brier"]
                        if used_completed else None),
                    "log_loss_delta_blend_minus_a1": (
                        _metric_summary(used_completed, f"cond_{policy.name}_p1")["log_loss"]
                        - _metric_summary(used_completed, "a1_p1")["log_loss"]
                        if used_completed else None),
                },
                "manager_research_candidate_before": _candidate_summary(rows, "a1_p1"),
                "manager_v1_changed_decisions": manager_changed,
                "manager_v1_added_selections": added,
                "manager_v1_added_graded": added_graded,
                "manager_v1_added_correct": added_correct,
            }
            # Candidate summary after must use blended A1 only where used; else
            # original A1.  The helper above receives cond p1 (None otherwise),
            # so construct explicit rows for clarity.
            after_rows = [{
                **row,
                "p1_a1": row[f"cond_{policy.name}_p1"]
                if row[f"cond_{policy.name}_used"] else row["a1_p1"],
            } for row in rows]
            policy_reports[policy.name]["manager_research_candidate_after"] = (
                _candidate_summary(after_rows, "p1_a1"))
        results_by_variant[name] = {
            "config": config.__dict__,
            "calibration_slope": slope,
            "a3_issued": len(issued_rows),
            "a3_issued_fixture_ids_sha256": __import__("hashlib").sha256(
                ",".join(map(str, sorted(row["fixture_id"] for row in issued_rows))).encode()
            ).hexdigest(),
            "policies": policy_reports,
        }
    return {
        "loaded_history_rows": len(raw_history),
        "completed_visible_match_rows": len(matches),
        "eligible_rows": len(rows),
        "variants": results_by_variant,
    }


def consistency_checks(report: dict[str, Any]) -> list[str]:
    problems = []
    reconciliation = report["denominator_reconciliation"]
    if not reconciliation["difference_explained_by_eligible_denominator"]:
        problems.append("A3 reason denominator reconciliation failed")
    if reconciliation["full_roster_counts"].get("INSUFFICIENT_MATCHUP_SUPPORT") != 613:
        problems.append("expected 613 full-roster insufficient-support count")
    if reconciliation["eligible_counts"].get("INSUFFICIENT_MATCHUP_SUPPORT") != 607:
        problems.append("expected 607 eligible insufficient-support count")
    for name, block in report["conditional_evaluation"]["variants"].items():
        for policy_name, item in block["policies"].items():
            if item["manager_v1_added_correct"] > item["manager_v1_added_graded"]:
                problems.append(f"{name}/{policy_name}: added correct exceeds graded")
            if item["on_conditionally_used_completed"]["n"] != item["used_completed"]:
                problems.append(f"{name}/{policy_name}: used completed denominator mismatch")
    if report["boundaries"]["production_agent3_changed"] is not False:
        problems.append("production A3 changed flag must be false")
    return problems


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 28 Agent 3 denominator reconciliation and conditional shadow audit",
        "",
        f"Schema `{report['schema']}`. Classification `{report['classification']}`. "
        "A3 remains a research/shadow component; no production change.",
        "",
        "## 607 versus 613 denominator reconciliation",
        "",
        f"{report['denominator_reconciliation']}",
        "",
        "## Conditional shadow rules on retained reconstruction",
        "",
    ]
    for name, block in report["conditional_evaluation"]["variants"].items():
        lines += [
            f"### {name} (slope {block['calibration_slope']:.6f})",
            "",
            "| Policy | Used / completed | A1 Brier on used | Blend Brier | Brier delta | Log-loss delta | Candidate before sel/acc | Candidate after sel/acc | Manager v1 added correct/graded |",
            "|---|---:|---:|---:|---:|---:|---|---|---:|",
        ]
        for policy_name, item in block["policies"].items():
            used = item["on_conditionally_used_completed"]
            before = item["manager_research_candidate_before"]
            after = item["manager_research_candidate_after"]
            lines.append(
                f"| {policy_name} | {item['used_fixtures']} / {item['used_completed']} | "
                f"{used['a1_only']['brier']} | {used['conditional_blend']['brier']} | "
                f"{used['brier_delta_blend_minus_a1']} | "
                f"{used['log_loss_delta_blend_minus_a1']} | "
                f"{before['selected']} / {before['accuracy']} | "
                f"{after['selected']} / {after['accuracy']} | "
                f"{item['manager_v1_added_correct']} / {item['manager_v1_added_graded']} |")
        lines.append("")
    lines += ["## Consistency checks", "",
              "All consistency checks passed." if not report["checks"]
              else "\n".join(f"- {item}" for item in report["checks"]), ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--p06-dir", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    _assert_loopback(args.dsn)
    reconciliation = denominator_reconciliation(args.p06_dir)
    with psycopg.connect(args.dsn) as conn:
        conditional = analyze_snapshot(conn, args.p06_dir)
    report = {
        "schema": SCHEMA,
        "classification": "RETROSPECTIVE_RESEARCH_RECONSTRUCTION_NOT_ORIGINAL_ISSUED",
        "source_hashes": EXPECTED,
        "denominator_reconciliation": reconciliation,
        "conditional_evaluation": conditional,
        "boundaries": {
            "production_agent3_changed": False,
            "no_threshold_relaxation_in_production": True,
            "no_new_threshold_search_against_p06": True,
            "predeclared_policy_count": len(PREDECLARED_POLICIES),
            "no_provider_calls": True,
            "no_database_writes": True,
            "no_promotion": True,
        },
    }
    report["checks"] = consistency_checks(report)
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
        "reconciliation": report["denominator_reconciliation"],
        "variants": {
            name: {policy: {
                "used": item["used_fixtures"],
                "brier_delta": item["on_conditionally_used_completed"][
                    "brier_delta_blend_minus_a1"],
                "candidate_before": item["manager_research_candidate_before"],
                "candidate_after": item["manager_research_candidate_after"],
            } for policy, item in block["policies"].items()}
            for name, block in conditional["variants"].items()},
        "problems": report["checks"],
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
