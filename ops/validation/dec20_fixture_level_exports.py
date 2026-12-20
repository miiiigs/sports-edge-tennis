"""Fixture-level exports for the December 20 Brian handover package.

Produces denominator-preserving fixture CSVs (no player names) for:

* the P06 integrated comparison (fixed A1, raw fallback, original Manager and
  frozen research Manager candidate);
* all eight retrospective Agent 2 availability variants plus the development-only
  selective participation policy;
* the two Agent 3 soft-network variants and three predeclared conditional rules.

The script reuses the accepted December 22/28 analysis modules.  It is read-only
against a loopback retained snapshot and performs no provider calls.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import dec22_a2_research as a2base  # noqa: E402
import dec22_a3_research as a3base  # noqa: E402
import dec22_manager_research_candidate as mgr  # noqa: E402
import dec28_a2_selective_policy as a2sel  # noqa: E402
import dec28_a3_conditional_audit as a3cond  # noqa: E402
from dec17_integrated_selection_scorecard import (  # noqa: E402
    A1, A2, A3, SPLIT, load_bound, p_one, present_grade, stored_pick, ts, vote,
)
from sports_edge_tennis.data import agent3_history as a3h  # noqa: E402
from sports_edge_tennis.data import agent2_history as a2h  # noqa: E402
from sports_edge_tennis.data.model_identity import resolve_model_player_ids  # noqa: E402
from sports_edge_tennis.manager.consensus import evaluate_consensus  # noqa: E402
from sports_edge_tennis.manager.contracts import ManagerPolicyV1  # noqa: E402
from sports_edge_tennis.validation.agent2_research_availability import (  # noqa: E402
    predict_combined_research_fallback,
    predict_sparse_history_fallback,
    predict_unknown_surface_overall_fallback,
)
from sports_edge_tennis.validation.agent2_selective_participation import (  # noqa: E402
    extract_support,
    participation_decision,
    policy_grid,
)
from sports_edge_tennis.validation.agent3_conditional_policy import (  # noqa: E402
    PREDECLARED_POLICIES,
    conditional_a3_contribution,
)
from sports_edge_tennis.validation.agent3_research_soft_network import (  # noqa: E402
    ResearchMatch,
    SoftNetworkIndex,
    calibrated_probability,
    fit_logistic_scale,
    predict_soft_network,
)
from sports_edge_tennis.validation.manager_research_candidate import (  # noqa: E402
    candidate_probability,
    select_candidate,
)

SCHEMA = "DEC20_FIXTURE_LEVEL_EXPORTS_V1"
SPARSE_GRID = ((1, 20, 20), (1, 50, 50), (1, 100, 100),
               (2, 50, 50), (2, 100, 100), (3, 100, 100))


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires loopback snapshot database, got host={host!r}")


def _s(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float):
        return f"{value:.10f}".rstrip("0").rstrip(".") if math.isfinite(value) else ""
    return str(value)


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _s(row.get(k)) for k in fieldnames})


def _pick_fields(pick) -> tuple[int | None, Decimal | None]:
    return (pick.side, pick.confidence) if pick is not None else (None, None)


def export_p06_comparison(p06_dir: Path) -> tuple[list[dict], dict]:
    rows_all = mgr.load_rows(p06_dir)
    by_id = {row["fixture_id"]: row for row in rows_all}
    roster = load_bound(p06_dir / "roster.jsonl")
    issues = load_bound(p06_dir / "issues.jsonl")
    grades = load_bound(p06_dir / "grades.jsonl")
    out = []
    for fid in sorted(roster):
        row = by_id[fid]
        issue = issues[fid]
        fixture = roster[fid]
        grade = grades.get(fid)
        eligible = row["eligible"]
        winner = row["winner"]
        votes = {a: vote(a, b) for a, b in issue["votes"].items()}
        cand_prob = candidate_probability(row) if eligible else None
        cand_sel = select_candidate(row) if eligible else None
        m_pick = row["manager_pick"]
        f_a1 = row["fixed_a1_pick"]
        f_fb = row["fallback_pick"]

        def correct(pick) -> str:
            if not eligible or pick is None or winner not in (1, 2):
                return ""
            return str(int(pick[0] == winner))

        out.append({
            "fixture_id": fid,
            "tour": fixture["tour"],
            "scheduled_start_utc": fixture["scheduled_start"],
            "locked_at_utc": issue["locked_at"],
            "issue_as_of_utc": issue["as_of"],
            "original_run_id": issue["run_id"],
            "eligible": str(eligible),
            "period": row["period"],
            "grade_status": grade["status"] if grade else "MISSING",
            "grade_known_at": grade.get("known_at") if grade else None,
            "winner_side": winner if winner in (1, 2) else None,
            "a1_status": votes[A1].prediction_status,
            "a1_side": votes[A1].selection_side,
            "a1_p1": row["p1_a1"] if eligible else None,
            "a2_status": votes[A2].prediction_status,
            "a2_reason": issue["votes"][A2].get("reason"),
            "a2_side": votes[A2].selection_side,
            "a2_p1": row["p1_a2"] if eligible else None,
            "a3_status": votes[A3].prediction_status,
            "a3_reason": issue["votes"][A3].get("reason"),
            "manager_status": issue["stored_manager"]["status"],
            "manager_reason": issue["stored_manager"]["reason"],
            "manager_selected": str(m_pick is not None),
            "manager_side": m_pick[0] if m_pick else None,
            "manager_confidence": m_pick[1] if m_pick else None,
            "manager_correct": correct(m_pick),
            "fixed_a1_selected": str(f_a1 is not None),
            "fixed_a1_side": f_a1[0] if f_a1 else None,
            "fixed_a1_confidence": f_a1[1] if f_a1 else None,
            "fixed_a1_correct": correct(f_a1),
            "raw_fallback_selected": str(f_fb is not None),
            "raw_fallback_side": f_fb[0] if f_fb else None,
            "raw_fallback_confidence": f_fb[1] if f_fb else None,
            "raw_fallback_correct": correct(f_fb),
            "manager_candidate_probability": cand_prob,
            "manager_candidate_selected": str(cand_sel is not None),
            "manager_candidate_side": cand_sel.side if cand_sel else None,
            "manager_candidate_confidence": cand_sel.confidence if cand_sel else None,
            "manager_candidate_correct": (
                str(int(cand_sel.side == winner))
                if eligible and cand_sel is not None and winner in (1, 2) else ""),
        })
    eligible = [r for r in out if r["eligible"] == "True"]
    completed = [r for r in eligible if r["winner_side"] in (1, 2)]
    def counts(sel_key: str, side_key: str, correct_key: str) -> dict:
        selected = [r for r in eligible if r[sel_key] == "True"]
        graded = [r for r in selected if r["winner_side"] in (1, 2)]
        return {"selected": len(selected), "graded": len(graded),
                "correct": sum(1 for r in graded if r[correct_key] == "1")}
    summary = {
        "roster_rows": len(out), "eligible": len(eligible), "completed": len(completed),
        "manager": counts("manager_selected", "manager_side", "manager_correct"),
        "fixed_a1": counts("fixed_a1_selected", "fixed_a1_side", "fixed_a1_correct"),
        "raw_fallback": counts("raw_fallback_selected", "raw_fallback_side",
                               "raw_fallback_correct"),
        "manager_candidate": counts("manager_candidate_selected", "manager_candidate_side",
                                    "manager_candidate_correct"),
    }
    return out, summary


def _manager_result(row: dict, a3_p1: Decimal | None, a3_side: int | None) -> dict:
    return a3base._manager_decision(row, a3_p1, a3_side)


def export_a2(p06_dir: Path, dsn: str) -> tuple[list[dict], dict, dict]:
    _assert_loopback(dsn)
    roster, issues, grades = a2base._load_p06(p06_dir)
    with psycopg.connect(dsn) as conn:
        requests, surfaces, mapped_players, observation_count, meta_count = \
            a2base._reconstruct_requests(conn, issues)
        conn.rollback()
    rows = []
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        eligible = lock <= start - timedelta(minutes=30)
        winner = present_grade(grade, lock) if eligible else None
        votes = {agent: vote(agent, body) for agent, body in issue["votes"].items()}
        rows.append({
            "fixture_id": fid, "tour": fixture["tour"], "eligible": eligible,
            "period": "earlier" if lock < SPLIT else "later", "lock": lock,
            "winner": winner, "run_id": issue["run_id"], "as_of": asof,
            "orig_a1": p_one(votes[A1]), "orig_a2": p_one(votes[A2]),
            "orig_a1_side": votes[A1].selection_side if votes[A1].prediction_status == "PREDICTED" else None,
            "orig_a2_side": votes[A2].selection_side if votes[A2].prediction_status == "PREDICTED" else None,
            "orig_a2_status": votes[A2].prediction_status,
            "orig_a2_reason": issue["votes"][A2].get("reason"),
            "support": extract_support(requests[fid]),
        })
    variant_results: dict[str, dict[int, dict]] = {
        "unknown_surface_overall_fallback": {
            fid: predict_unknown_surface_overall_fallback(requests[fid]).__dict__
            for fid in requests},
        "combined_surface_and_sparse_fallback": {
            fid: predict_combined_research_fallback(requests[fid]).__dict__
            for fid in requests},
    }
    for m, s, r in SPARSE_GRID:
        variant_results[f"sparse_m{m}_s{s}_r{r}"] = {
            fid: predict_sparse_history_fallback(
                requests[fid], min_matches=m, min_service_points=s,
                min_return_points=r, allow_unknown_surface=False).__dict__
            for fid in requests}
    variant_names = list(variant_results)
    # Reproduce the development-only selected policy exactly as December 28.
    grid = policy_grid()
    base_name = "combined_surface_and_sparse_fallback"
    base_variant = variant_results[base_name]
    grid_rows = []
    for index, policy in enumerate(grid):
        aug, _ = a2sel._apply_policy(rows, base_variant, {}, policy)
        eligible_aug = [r for r in aug if r["eligible"]]
        earlier = [r for r in eligible_aug if r["period"] == "earlier"]
        earlier_candidate_rows = [{
            **r, "a2_selective": r["a2_variant_p1"] if r["a2_source"] == "RESEARCH_FALLBACK" else r["orig_a2"],
        } for r in earlier]
        cand = a2sel._candidate_metrics(earlier_candidate_rows, "a2_selective")
        rec = a2sel._recovered_metrics(earlier)
        grid_rows.append({"index": index, "policy": policy, "candidate": cand,
                          "recovered": rec,
                          "eligible_objective": rec["recovered_completed"] >= 5})
    eligible_grid = [g for g in grid_rows if g["eligible_objective"]]
    selected_row = max(eligible_grid, key=lambda item: (
        item["candidate"]["accuracy"] or 0.0, item["candidate"]["coverage"] or 0.0,
        item["recovered"]["recovered_accuracy"] or 0.0,
        -item["recovered"]["recovered_fixtures"])) if eligible_grid else grid_rows[0]
    selected_policy = selected_row["policy"]
    augmented, decisions = a2sel._apply_policy(rows, base_variant, {}, selected_policy)
    decision_by_fid = {d["fixture_id"]: d for d in decisions}
    eligible = [r for r in augmented if r["eligible"]]
    out = []
    for row in augmented:
        fid = row["fixture_id"]
        rec_row = {
            "fixture_id": fid, "tour": row["tour"], "eligible": str(row["eligible"]),
            "period": row["period"], "winner_side": row["winner"] if row["winner"] in (1, 2) else None,
            "orig_a1_p1": row["orig_a1"], "orig_a1_side": row["orig_a1_side"],
            "orig_a2_status": row["orig_a2_status"], "orig_a2_reason": row["orig_a2_reason"],
            "orig_a2_p1": row["orig_a2"], "orig_a2_side": row["orig_a2_side"],
            "support_min_matches": row["support"].min_prior_matches,
            "support_min_service_points": row["support"].min_overall_service_points,
            "support_min_return_points": row["support"].min_overall_return_points,
        }
        for name in variant_names:
            result = variant_results[name][fid]
            applied = (result["status"] == "PREDICTED" and row["orig_a2_status"] == "ABSTAINED")
            rec_row[f"{name}_status"] = result.get("status")
            rec_row[f"{name}_method"] = result.get("method")
            rec_row[f"{name}_side"] = result.get("selection_side")
            rec_row[f"{name}_p1"] = result.get("player_1_probability")
            rec_row[f"{name}_applied"] = str(bool(applied))
        dec = decision_by_fid.get(fid)
        rec_row["selective_policy_participate"] = (
            str(bool(dec["participate"])) if dec is not None else "")
        rec_row["selective_policy_reason"] = dec["reason"] if dec is not None else (
            "ORIGINAL_PREDICTED" if row["orig_a2_status"] == "PREDICTED" else "NO_RESEARCH_PREDICTION")
        rec_row["a2_selective_p1"] = (
            row["a2_variant_p1"] if row["a2_source"] == "RESEARCH_FALLBACK" else row["orig_a2"])
        rec_row["a2_selective_source"] = (
            "ORIGINAL_P06" if row["orig_a2_status"] == "PREDICTED" else
            "RESEARCH_FALLBACK" if row["a2_source"] == "RESEARCH_FALLBACK" else "ORIGINAL_ABSTAINED")
        cand_before = select_candidate({"p1_a1": row["orig_a1"], "p1_a2": row["orig_a2"]})
        cand_after = select_candidate({"p1_a1": row["orig_a1"], "p1_a2": rec_row["a2_selective_p1"]})
        rec_row["manager_candidate_before_selected"] = str(cand_before is not None)
        rec_row["manager_candidate_before_side"] = cand_before.side if cand_before else None
        rec_row["manager_candidate_after_selected"] = str(cand_after is not None)
        rec_row["manager_candidate_after_side"] = cand_after.side if cand_after else None
        out.append(rec_row)
    fields = list(out[0].keys())
    summary = {
        "eligible": len(eligible), "observation_count_loaded": observation_count,
        "target_metadata_rows": meta_count,
        "selected_policy": selected_policy.as_dict(),
        "grid_size": len(grid),
        "variants": {},
        "selective_all": a2sel._recovered_metrics(eligible),
        "selective_candidate_after": a2sel._candidate_metrics(
            [{**r, "a2_selective": r["a2_variant_p1"]} for r in eligible],
            "a2_selective"),
    }
    for name in variant_names:
        selected = [r for r in eligible
                    if variant_results[name][r["fixture_id"]]["status"] == "PREDICTED"
                    and r["orig_a2_status"] == "ABSTAINED"]
        comp = [r for r in selected if r["winner"] in (1, 2)]
        summary["variants"][name] = {
            "recovered_fixtures": len(selected), "recovered_completed": len(comp),
            "recovered_correct": sum(
                1 for r in comp
                if (1 if Decimal(str(variant_results[name][r["fixture_id"]]["player_1_probability"])) > Decimal("0.5") else 2) == r["winner"])
        }
    return out, fields, summary


def export_a3(p06_dir: Path, dsn: str) -> tuple[list[dict], dict, dict]:
    _assert_loopback(dsn)
    roster = load_bound(p06_dir / "roster.jsonl")
    issues = load_bound(p06_dir / "issues.jsonl")
    grades = load_bound(p06_dir / "grades.jsonl")
    with psycopg.connect(dsn) as conn:
        conn.execute("SET default_transaction_read_only=on")
        max_cutoff = max(a3base._parse_time(issue["as_of"]) for issue in issues.values())
        raw_history = a3h.load_agent3_history(conn, cutoff=max_cutoff)
        matches = []
        for obs in raw_history:
            if obs.outcome_status != "COMPLETED" or obs.winner_side not in (1, 2):
                continue
            visible_at = max(a3base._utc(obs.result_source_observed_at),
                             a3base._utc(obs.result_as_of),
                             a3base._utc(obs.version_source_observed_at),
                             a3base._utc(obs.version_as_of))
            if visible_at >= max_cutoff:
                continue
            matches.append(ResearchMatch(
                match_id=obs.match_id, player_1_id=obs.player_1_id,
                player_2_id=obs.player_2_id, winner_side=obs.winner_side,
                surface=obs.surface, match_start_at=obs.match_start_at,
                visible_at=visible_at))
        index = SoftNetworkIndex(matches)
        targets = a3base._load_targets(conn, issues)
        conn.rollback()
    rows = []
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        if lock > start - timedelta(minutes=30):
            continue
        winner = present_grade(grade, lock)
        votes = {agent: vote(agent, body) for agent, body in issue["votes"].items()}
        a1, a2 = p_one(votes[A1]), p_one(votes[A2])
        manager = stored_pick(issue["stored_manager"])
        rows.append({
            "fixture_id": fid, "tour": fixture["tour"],
            "period": "earlier" if lock < SPLIT else "later",
            "lock": lock, "as_of": asof, "run_id": issue["run_id"],
            "winner": winner, "a1_p1": a1, "a1_side": votes[A1].selection_side
            if votes[A1].prediction_status == "PREDICTED" else None,
            "a2_p1": a2, "a2_side": votes[A2].selection_side
            if votes[A2].prediction_status == "PREDICTED" else None,
            "manager_side": manager.side if manager else None,
            "manager_status": issue["stored_manager"]["status"],
            "manager_reason": issue["stored_manager"]["reason"],
            "target": targets[fid],
        })
    out_rows = []
    summary_variants = {}
    for name, config in a3cond.VARIANTS.items():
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
        fit_rows = [r for r in rows if r["period"] == "earlier" and r["winner"] in (1, 2)
                    and r[f"{name}_score"] is not None]
        slope = fit_logistic_scale(
            [(float(r[f"{name}_score"]), 1 if r["winner"] == 1 else 0) for r in fit_rows],
            initial=0.85, l2=0.1) if len(fit_rows) >= 10 else 0.85
        for row in rows:
            score = row[f"{name}_score"]
            row[f"{name}_cal_p1"] = (
                calibrated_probability(float(score), slope)
                if row[f"{name}_p1"] is not None and score is not None else None)
        for policy in PREDECLARED_POLICIES:
            used_rows = []
            for row in rows:
                cal_p1 = row[f"{name}_cal_p1"]
                side = row[f"{name}_side"]
                confidence = max(cal_p1, 1.0 - cal_p1) if cal_p1 is not None else None
                decision = conditional_a3_contribution(
                    a1_p1=float(row["a1_p1"]), a3_calibrated_p1=cal_p1,
                    a3_side=side, a3_confidence=confidence,
                    kish_ess=float(row[f"{name}_kish"] or 0.0), policy=policy)
                pname = f"{name}__{policy.name}"
                row[f"cond_{pname}_used"] = decision["used"]
                row[f"cond_{pname}_reason"] = decision["reason"]
                row[f"cond_{pname}_weight"] = decision["weight"]
                row[f"cond_{pname}_p1"] = decision["blended_p1"] if decision["used"] else None
                if decision["used"]:
                    used_rows.append(row)
            summary_variants.setdefault(name, {"slope": slope, "policies": {}})
            summary_variants[name]["policies"][policy.name] = {
                "used_fixtures": len(used_rows),
                "used_completed": sum(1 for r in used_rows if r["winner"] in (1, 2)),
            }
    for row in rows:
        # Manager decisions after conditional A3 use for each policy/variant.
        out = {
            "fixture_id": row["fixture_id"], "tour": row["tour"], "period": row["period"],
            "winner_side": row["winner"] if row["winner"] in (1, 2) else None,
            "a1_p1": row["a1_p1"], "a1_side": row["a1_side"],
            "a2_p1": row["a2_p1"], "a2_side": row["a2_side"],
            "original_manager_status": row["manager_status"],
            "original_manager_reason": row["manager_reason"],
            "original_manager_side": row["manager_side"],
        }
        for name in a3cond.VARIANTS:
            out[f"{name}_a3_p1"] = row[f"{name}_p1"]
            out[f"{name}_a3_side"] = row[f"{name}_side"]
            out[f"{name}_a3_reason"] = row[f"{name}_reason"]
            out[f"{name}_a3_score"] = row[f"{name}_score"]
            out[f"{name}_a3_kish_ess"] = row[f"{name}_kish"]
            out[f"{name}_a3_calibrated_p1"] = row[f"{name}_cal_p1"]
            for policy in PREDECLARED_POLICIES:
                pname = f"{name}__{policy.name}"
                out[f"cond_{pname}_used"] = str(bool(row[f"cond_{pname}_used"]))
                out[f"cond_{pname}_reason"] = row[f"cond_{pname}_reason"]
                out[f"cond_{pname}_weight"] = row[f"cond_{pname}_weight"]
                out[f"cond_{pname}_p1"] = row[f"cond_{pname}_p1"]
                used = bool(row[f"cond_{pname}_used"])
                decision = _manager_result(
                    row, row[f"{name}_cal_p1"] if used else None,
                    row[f"{name}_side"] if used else None)
                out[f"cond_{pname}_manager_status"] = decision["status"]
                out[f"cond_{pname}_manager_reason"] = decision["reason"]
                out[f"cond_{pname}_manager_side"] = decision["side"]
        out_rows.append(out)
    return out_rows, list(out_rows[0].keys()), {
        "eligible_rows": len(rows), "loaded_history_rows": len(raw_history),
        "completed_visible_match_rows": len(matches), "variants": summary_variants,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p06-dir", type=Path, required=True)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    p06_rows, p06_summary = export_p06_comparison(args.p06_dir)
    p06_fields = list(p06_rows[0].keys())
    _write_csv(args.out_dir / "p06_integrated_comparison_fixtures.csv", p06_fields, p06_rows)
    a2_rows, a2_fields, a2_summary = export_a2(args.p06_dir, args.dsn)
    _write_csv(args.out_dir / "a2_retrospective_variants_fixtures.csv", a2_fields, a2_rows)
    a3_rows, a3_fields, a3_summary = export_a3(args.p06_dir, args.dsn)
    _write_csv(args.out_dir / "a3_conditional_shadow_fixtures.csv", a3_fields, a3_rows)
    problems = []
    expected_p06 = {
        "roster_rows": 681, "eligible": 675, "completed": 624,
    }
    for key, value in expected_p06.items():
        if p06_summary[key] != value:
            problems.append(f"P06 {key}: {p06_summary[key]} != {value}")
    if (p06_summary["manager"]["selected"], p06_summary["manager"]["graded"],
            p06_summary["manager"]["correct"]) != (138, 128, 82):
        problems.append("P06 original Manager counts mismatch")
    if (p06_summary["fixed_a1"]["selected"], p06_summary["fixed_a1"]["graded"],
            p06_summary["fixed_a1"]["correct"]) != (294, 275, 201):
        problems.append("P06 fixed A1 counts mismatch")
    if (p06_summary["raw_fallback"]["selected"], p06_summary["raw_fallback"]["graded"],
            p06_summary["raw_fallback"]["correct"]) != (311, 290, 213):
        problems.append("P06 raw fallback counts mismatch")
    if (p06_summary["manager_candidate"]["selected"], p06_summary["manager_candidate"]["graded"],
            p06_summary["manager_candidate"]["correct"]) != (275, 257, 193):
        problems.append("P06 manager candidate counts mismatch")
    if a2_summary["selective_all"]["recovered_fixtures"] != 67:
        problems.append("A2 selective recovered fixture count mismatch")
    if (a2_summary["selective_all"]["recovered_completed"],
            a2_summary["selective_all"]["recovered_correct"]) != (63, 39):
        problems.append("A2 selective recovered accuracy mismatch")
    if (a2_summary["selective_candidate_after"]["selected"],
            a2_summary["selective_candidate_after"]["graded"],
            a2_summary["selective_candidate_after"]["correct"]) != (271, 252, 192):
        problems.append("A2 selective manager candidate counts mismatch")
    if a3_summary["variants"]["conservative_edge050_shared2_ess1"]["policies"][
            "A1_AGREEMENT_EQUAL_WEIGHT"]["used_fixtures"] != 62:
        problems.append("A3 conservative used fixture count mismatch")
    if a3_summary["variants"]["conservative_unknown_surface_allowed"]["policies"][
            "A1_AGREEMENT_EQUAL_WEIGHT"]["used_fixtures"] != 87:
        problems.append("A3 unknown-surface used fixture count mismatch")
    files = {}
    for name in ("p06_integrated_comparison_fixtures.csv",
                 "a2_retrospective_variants_fixtures.csv",
                 "a3_conditional_shadow_fixtures.csv"):
        p = args.out_dir / name
        files[name] = {"bytes": p.stat().st_size,
                       "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
    summary = {
        "schema": SCHEMA,
        "classification": "RETROSPECTIVE_HISTORICAL_FIXTURE_LEVEL_EXPORTS_NO_PLAYER_NAMES",
        "source_hashes": {
            "roster.jsonl": "01e85039548e570309b9e25114c05e6a2286caa751de44ee364b579951566b2b",
            "issues.jsonl": "53283010f1ac2f02d3fe5b28284d7691bc5721aacc6a8465b153d4c4e8ae0e59",
            "grades.jsonl": "d360f2ba3597cbae393f2d47b922d47897189b245ab4558a2907863e667eeeb9",
        },
        "files": files,
        "p06_integrated": p06_summary,
        "a2": a2_summary,
        "a3": a3_summary,
        "checks": problems,
        "boundaries": {
            "no_provider_calls": True, "no_database_writes": True,
            "no_production_policy_change": True, "no_promotion": True,
            "not_prospective_validation": True, "no_player_names_in_exports": True,
        },
    }
    (args.out_dir / "dec20_fixture_level_export_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    if args.check and problems:
        print(json.dumps(problems, indent=2))
        return 2
    print(json.dumps({"files": files, "problems": problems}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
