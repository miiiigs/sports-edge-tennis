"""December 28 selective Agent 2 research integration experiment.

Builds on the December 22 retrospective snapshot reconstruction.  It reports
every A2 variant's exact configuration, denominators, accuracy and coverage,
then fits a small research-only participation policy on the earlier historical
block only and evaluates it on the later/all blocks.  Production A2 gates are
preserved and no retrospective prediction is described as original-issued.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import dec22_a2_research as base  # noqa: E402
from dec17_integrated_selection_scorecard import (  # noqa: E402
    A1, A2, A3, EXPECTED, SPLIT, load_bound, p_one, present_grade, stored_pick, ts, vote,
)
from sports_edge_tennis.validation.agent2_research_availability import (  # noqa: E402
    predict_combined_research_fallback,
    predict_sparse_history_fallback,
    predict_unknown_surface_overall_fallback,
)
from sports_edge_tennis.validation.agent2_selective_participation import (  # noqa: E402
    A2ParticipationPolicy,
    extract_support,
    participation_decision,
    policy_grid,
)
from sports_edge_tennis.validation.manager_research_candidate import (  # noqa: E402
    select_candidate,
)

SCHEMA = "DEC28_A2_SELECTIVE_POLICY_EXPERIMENT_V1"
SPARSE_GRID = ((1, 20, 20), (1, 50, 50), (1, 100, 100),
               (2, 50, 50), (2, 100, 100), (3, 100, 100))


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires loopback snapshot database, got host={host!r}")


def _r(v: Any, digits: int = 6) -> float | None:
    return None if v is None else round(float(v), digits)


def _candidate_metrics(rows: list[dict], key: str) -> dict[str, Any]:
    selected = []
    for row in rows:
        sel = select_candidate({"p1_a1": row["orig_a1"], "p1_a2": row.get(key)})
        if sel is not None:
            selected.append((row, sel))
    graded = [(row, sel) for row, sel in selected if row["winner"] in (1, 2)]
    correct = sum(1 for row, sel in graded if sel.side == row["winner"])
    return {
        "selected": len(selected),
        "coverage": len(selected) / len(rows) if rows else None,
        "graded": len(graded),
        "correct": correct,
        "accuracy": correct / len(graded) if graded else None,
    }


def _recovered_metrics(rows: list[dict]) -> dict[str, Any]:
    recovered = [row for row in rows if row["a2_source"] == "RESEARCH_FALLBACK"]
    completed = [row for row in recovered if row["winner"] in (1, 2)]
    correct = sum(1 for row in completed
                  if (1 if row["a2_variant_p1"] > Decimal("0.5") else 2) == row["winner"])
    return {
        "recovered_fixtures": len(recovered),
        "recovered_completed": len(completed),
        "recovered_correct": correct,
        "recovered_accuracy": correct / len(completed) if completed else None,
    }


def _evaluate_variant(rows: list[dict], variant_results: dict[int, dict]) -> dict[str, Any]:
    augmented = []
    for row in rows:
        result = variant_results[row["fixture_id"]]
        if (row["orig_a2_status"] == "ABSTAINED"
                and result["status"] == "PREDICTED"):
            augmented.append({
                **row,
                "a2_variant_p1": result["player_1_probability"],
                "a2_variant_side": result["selection_side"],
                "a2_source": "RESEARCH_FALLBACK",
            })
        else:
            augmented.append({
                **row,
                "a2_variant_p1": row["orig_a2"],
                "a2_variant_side": row["orig_a2_side"],
                "a2_source": "ORIGINAL_P06",
            })
    eligible = [row for row in augmented if row["eligible"]]
    metrics = base._prob_metrics(eligible, "a2_variant_p1")
    rec = _recovered_metrics(eligible)
    before = _candidate_metrics(eligible, "orig_a2")
    after_rows = [{
        **row,
        "a2_selective": (row["a2_variant_p1"]
                         if row["a2_source"] == "RESEARCH_FALLBACK" else row["orig_a2"]),
    } for row in eligible]
    after = _candidate_metrics(after_rows, "a2_selective")
    return {
        "a2_metrics_all": metrics,
        "a2_metrics_earlier": base._prob_metrics(
            [row for row in eligible if row["period"] == "earlier"], "a2_variant_p1"),
        "a2_metrics_later": base._prob_metrics(
            [row for row in eligible if row["period"] == "later"], "a2_variant_p1"),
        **rec,
        "remaining_a2_abstained": len(eligible) - metrics["issued"],
        "manager_research_candidate_before": before,
        "manager_research_candidate_after": after,
    }


def _apply_policy(rows: list[dict], base_variant: dict[int, dict],
                  row_results: dict[int, dict], policy: A2ParticipationPolicy) -> tuple[list[dict], list[dict]]:
    augmented = []
    decisions = []
    for row in rows:
        result = base_variant[row["fixture_id"]]
        if row["orig_a2_status"] == "ABSTAINED" and result["status"] == "PREDICTED":
            decision = participation_decision(
                a1_p1=row["orig_a1"], a2_result=result,
                support=row["support"], policy=policy)
            decisions.append({"fixture_id": row["fixture_id"], **decision})
            if decision["participate"]:
                a2_p1 = result["player_1_probability"]
                source = "RESEARCH_FALLBACK"
            else:
                a2_p1 = None
                source = "ORIGINAL_ABSTAINED"
        else:
            a2_p1 = row["orig_a2"]
            source = "ORIGINAL_P06" if a2_p1 is not None else "ORIGINAL_ABSTAINED"
        augmented.append({**row, "a2_variant_p1": a2_p1, "a2_source": source})
    eligible = [row for row in augmented if row["eligible"]]
    return eligible, decisions


def analyze(conn: psycopg.Connection, p06_dir: Path) -> dict[str, Any]:
    roster, issues, grades = base._load_p06(p06_dir)
    requests, surfaces, mapped_players, observation_count, meta_count = base._reconstruct_requests(
        conn, issues)
    rows = []
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        eligible = lock <= start - timedelta(minutes=30)
        winner = present_grade(grade, lock) if eligible else None
        votes = {agent: vote(agent, body) for agent, body in issue["votes"].items()}
        orig_a1 = p_one(votes[A1])
        orig_a2 = p_one(votes[A2])
        rows.append({
            "fixture_id": fid, "tour": fixture["tour"], "eligible": eligible,
            "period": "earlier" if lock < SPLIT else "later", "lock": lock,
            "winner": winner, "run_id": issue["run_id"], "as_of": asof,
            "orig_a1": orig_a1, "orig_a2": orig_a2,
            "orig_a1_side": votes[A1].selection_side if votes[A1].prediction_status == "PREDICTED" else None,
            "orig_a2_side": votes[A2].selection_side if votes[A2].prediction_status == "PREDICTED" else None,
            "orig_a2_status": votes[A2].prediction_status,
            "orig_a2_reason": issue["votes"][A2].get("reason"),
            "support": extract_support(requests[fid]),
        })
    variant_results: dict[str, dict[int, dict]] = {}
    variant_results["unknown_surface_overall_fallback"] = {
        fid: predict_unknown_surface_overall_fallback(requests[fid]).__dict__
        for fid in requests}
    variant_results["combined_surface_and_sparse_fallback"] = {
        fid: predict_combined_research_fallback(requests[fid]).__dict__
        for fid in requests}
    for m, s, r in SPARSE_GRID:
        variant_results[f"sparse_m{m}_s{s}_r{r}"] = {
            fid: predict_sparse_history_fallback(
                requests[fid], min_matches=m, min_service_points=s,
                min_return_points=r, allow_unknown_surface=False).__dict__
            for fid in requests}
    variants = {}
    configs = {
        "unknown_surface_overall_fallback": {
            "method": "unknown_surface_overall_fallback",
            "surface_unknown_allowed": True,
            "original_production_minimums_preserved": True,
        },
        "combined_surface_and_sparse_fallback": {
            "method": "unknown_surface_overall_fallback_then_sparse",
            "surface_unknown_allowed": True,
            "sparse_min_matches": 1, "sparse_min_service_points": 50,
            "sparse_min_return_points": 50,
        },
        **{f"sparse_m{m}_s{s}_r{r}": {
            "method": "sparse_history_hierarchical_fallback",
            "surface_unknown_allowed": False,
            "sparse_min_matches": m, "sparse_min_service_points": s,
            "sparse_min_return_points": r,
        } for m, s, r in SPARSE_GRID},
    }
    for name, results in variant_results.items():
        variants[name] = {"config": configs[name], **_evaluate_variant(rows, results)}
    eligible_rows = [row for row in rows if row["eligible"]]
    base_name = "combined_surface_and_sparse_fallback"
    base_variant = variant_results[base_name]
    grid = policy_grid()
    grid_result = []
    for index, policy in enumerate(grid):
        augmented, decisions = _apply_policy(rows, base_variant, {}, policy)
        eligible_aug = [row for row in augmented if row["eligible"]]
        earlier = [row for row in eligible_aug if row["period"] == "earlier"]
        # candidate uses original where original issued, selected fallback otherwise
        earlier_for_candidate = [{
            **row,
            "a2_selective": row["a2_variant_p1"] if row["a2_source"] == "RESEARCH_FALLBACK"
            else row["orig_a2"],
        } for row in earlier]
        cand = _candidate_metrics(earlier_for_candidate, "a2_selective")
        rec = _recovered_metrics(earlier)
        grid_result.append({
            "index": index,
            "policy": policy.as_dict(),
            "earlier_recovered": rec,
            "earlier_candidate": cand,
            "eligible_objective": bool(rec["recovered_completed"] >= 5),
        })
    eligible_grid = [item for item in grid_result if item["eligible_objective"]]
    if not eligible_grid:
        selected_row = grid_result[0]
    else:
        selected_row = max(eligible_grid, key=lambda item: (
            item["earlier_candidate"]["accuracy"] or 0.0,
            item["earlier_candidate"]["coverage"] or 0.0,
            item["earlier_recovered"]["recovered_accuracy"] or 0.0,
            -item["earlier_recovered"]["recovered_fixtures"]))
    selected_policy = grid[selected_row["index"]]
    augmented, decisions = _apply_policy(rows, base_variant, {}, selected_policy)
    eligible_aug = [row for row in augmented if row["eligible"]]
    all_metrics = {
        "selected_policy": selected_policy.as_dict(),
        "policy_fitted_on": "earlier historical P06 block only; later block untouched by fit",
        "decision_reason_counts": dict(sorted(Counter(
            decision["reason"] for decision in decisions).items())),
        "participating_recovered_fixtures": sum(
            1 for decision in decisions if decision["participate"]),
        "all": {
            **{k: v for k, v in _recovered_metrics(eligible_aug).items()},
            "a2_metrics": base._prob_metrics(eligible_aug, "a2_variant_p1"),
            "manager_candidate": _candidate_metrics(
                [{**row, "a2_selective": row["a2_variant_p1"]} for row in eligible_aug],
                "a2_selective"),
        },
        "earlier": {
            **{k: v for k, v in _recovered_metrics(
                [row for row in eligible_aug if row["period"] == "earlier"]).items()},
            "manager_candidate": _candidate_metrics(
                [{**row, "a2_selective": row["a2_variant_p1"]}
                 for row in eligible_aug if row["period"] == "earlier"], "a2_selective"),
        },
        "later": {
            **{k: v for k, v in _recovered_metrics(
                [row for row in eligible_aug if row["period"] == "later"]).items()},
            "manager_candidate": _candidate_metrics(
                [{**row, "a2_selective": row["a2_variant_p1"]}
                 for row in eligible_aug if row["period"] == "later"], "a2_selective"),
        },
        "grid_size": len(grid),
        "development_eligible_policies": len(eligible_grid),
        "policy_grid_leaderboard": sorted(
            grid_result, key=lambda item: (
                -(item["earlier_candidate"]["accuracy"] or 0.0),
                -(item["earlier_candidate"]["coverage"] or 0.0),
                item["index"]))[:20],
    }
    report = {
        "schema": SCHEMA,
        "classification": "RETROSPECTIVE_RESEARCH_RECONSTRUCTION_NOT_ORIGINAL_ISSUED",
        "source_hashes": EXPECTED,
        "snapshot": {
            "observation_count_loaded": observation_count,
            "target_metadata_rows": meta_count,
            "note": "same retrospective reconstruction as December 22; not original request bytes",
        },
        "variants": variants,
        "selective_policy": all_metrics,
        "boundaries": {
            "production_agent2_changed": False,
            "original_p06_predictions_never_lost": True,
            "no_threshold_relaxation_in_production": True,
            "no_provider_calls": True,
            "no_database_writes": True,
            "not_original_time_recovery_claim": True,
            "no_promotion": True,
        },
    }
    report["checks"] = consistency_checks(report)
    return report


def consistency_checks(report: dict[str, Any]) -> list[str]:
    problems = []
    for name, block in report["variants"].items():
        all_m = block["a2_metrics_all"]
        if all_m["issued"] < 521:
            problems.append(f"{name}: original issued predictions lost")
        if all_m["correct"] + all_m["incorrect"] != all_m["graded"]:
            problems.append(f"{name}: graded sum mismatch")
        if block["recovered_correct"] > block["recovered_completed"]:
            problems.append(f"{name}: recovered correct exceeds completed")
    selected = report["selective_policy"]
    if selected["grid_size"] != 48:
        problems.append("unexpected policy grid size")
    if selected["participating_recovered_fixtures"] > 80:
        problems.append("selective recovered count exceeds source combined variant recoveries")
    if report["boundaries"]["production_agent2_changed"] is not False:
        problems.append("production Agent 2 changed flag must be false")
    return problems


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 28 selective Agent 2 integration research",
        "",
        f"Schema `{report['schema']}`. Classification `{report['classification']}`. "
        "Production A2 gates unchanged; no promotion.",
        "",
        "## Every retrospective A2 availability variant",
        "",
        "| Variant | Issued / coverage | Graded / correct / accuracy | Recovered / completed / correct / acc | Remaining abstained | Candidate before sel/acc | Candidate after sel/acc |",
        "|---|---:|---|---:|---:|---|---|",
    ]
    for name, block in report["variants"].items():
        m = block["a2_metrics_all"]
        before = block["manager_research_candidate_before"]
        after = block["manager_research_candidate_after"]
        lines.append(
            f"| {name} | {m['issued']} / {_r(m['issued']/675,4)} | "
            f"{m['graded']} / {m['correct']} / {_r(m['accuracy'],4)} | "
            f"{block['recovered_fixtures']} / {block['recovered_completed']} / "
            f"{block['recovered_correct']} / {_r(block['recovered_accuracy'],4)} | "
            f"{block['remaining_a2_abstained']} | {before['selected']} / {_r(before['accuracy'],4)} | "
            f"{after['selected']} / {_r(after['accuracy'],4)} |")
    sel = report["selective_policy"]
    lines += [
        "",
        "## Development-only selective participation policy",
        "",
        f"- Policy: `{sel['selected_policy']}`",
        f"- Grid size: {sel['grid_size']}; development-eligible policies: {sel['development_eligible_policies']}",
        f"- Decision reasons all eligible: `{sel['decision_reason_counts']}`",
        f"- Participating recovered fixtures: {sel['participating_recovered_fixtures']}",
        "",
        "| Split | Recovered / completed / correct / acc | Manager candidate selected / graded / correct / acc |",
        "|---|---|---|",
    ]
    for split in ("earlier", "all", "later"):
        block = sel[split]
        cand = block["manager_candidate"]
        lines.append(
            f"| {split} | {block['recovered_fixtures']} / {block['recovered_completed']} / "
            f"{block['recovered_correct']} / {_r(block['recovered_accuracy'],4)} | "
            f"{cand['selected']} / {cand['graded']} / {cand['correct']} / {_r(cand['accuracy'],4)} |")
    lines += ["", "## Consistency checks", "",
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
    with psycopg.connect(args.dsn) as conn:
        report = analyze(conn, args.p06_dir)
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
        "variants": {name: {
            "issued": block["a2_metrics_all"]["issued"],
            "accuracy": block["a2_metrics_all"]["accuracy"],
            "recovered": block["recovered_fixtures"],
            "candidate_after": block["manager_research_candidate_after"]}
            for name, block in report["variants"].items()},
        "selective_policy": report["selective_policy"]["selected_policy"],
        "selective_all": report["selective_policy"]["all"],
        "problems": report["checks"],
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
