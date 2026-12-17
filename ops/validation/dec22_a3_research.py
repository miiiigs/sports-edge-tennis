"""December 22 Agent 3 soft common-opponent research evaluation on P06.

Reads the retained loopback PostgreSQL snapshot read-only.  Reconstructs a
transparent soft common-opponent network alternative from visible historical
completed matches and compares it with the original P06 production A3 (which
abstained on all 681 fixtures).  This is retrospective research, not original
issued production A3 and not a production policy change.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg

from dec17_integrated_selection_scorecard import (
    A1, A2, A3, EXPECTED, SPLIT, load_bound, p_one, present_grade, stored_pick, ts, vote,
)
from sports_edge_tennis.data import agent3_history as a3h
from sports_edge_tennis.data.model_identity import resolve_model_player_ids
from sports_edge_tennis.manager.consensus import evaluate_consensus
from sports_edge_tennis.manager.contracts import ManagerPolicyV1
from sports_edge_tennis.validation.agent3_research_soft_network import (
    ResearchMatch, SoftNetworkConfig, SoftNetworkIndex, VERSION as A3_RESEARCH_VERSION,
    calibrated_probability, fit_logistic_scale, predict_soft_network,
)
from sports_edge_tennis.validation.manager_research_candidate import select_candidate

SCHEMA = "DEC22_A3_RESEARCH_SOFT_NETWORK_EXPERIMENT_V1"
VARIANTS = {
    "conservative_edge050_shared2_ess1": SoftNetworkConfig(
        edge_min=0.50, min_common_opponents=2, min_kish_ess=1.0,
        allow_unknown_surface=False),
    "conservative_unknown_surface_allowed": SoftNetworkConfig(
        edge_min=0.50, min_common_opponents=2, min_kish_ess=1.0,
        allow_unknown_surface=True),
    "relaxed_edge025_shared2_ess1": SoftNetworkConfig(
        edge_min=0.25, min_common_opponents=2, min_kish_ess=1.0,
        allow_unknown_surface=False),
    "strict_edge050_shared3_ess2": SoftNetworkConfig(
        edge_min=0.50, min_common_opponents=3, min_kish_ess=2.0,
        allow_unknown_surface=False),
}


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires loopback snapshot database, got host={host!r}")


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _wilson(correct: int, total: int) -> list[float] | None:
    if total <= 0:
        return None
    z = 1.959963984540054
    p = correct / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return [round(centre - half, 6), round(centre + half, 6)]


def _metrics(rows: list[dict], p1_key: str, *, side_key: str | None = None) -> dict[str, Any]:
    issued = [row for row in rows if row.get(p1_key) is not None]
    graded = [row for row in issued if row["winner"] in (1, 2)]
    if not graded:
        return {"eligible": len(rows), "issued": len(issued),
                "abstained": len(rows) - len(issued), "graded": 0,
                "correct": 0, "accuracy": None, "brier": None, "log_loss": None,
                "calibration": []}
    correct = 0
    brier = log_loss = 0.0
    for row in graded:
        p = float(row[p1_key])
        y = 1 if row["winner"] == 1 else 0
        side = row.get(side_key) if side_key else (1 if p > 0.5 else 2)
        if side == row["winner"]:
            correct += 1
        brier += (p - y) ** 2
        safe = min(max(p, 1e-15), 1 - 1e-15)
        log_loss -= y * math.log(safe) + (1 - y) * math.log1p(-safe)
    bins = []
    for low, high in ((0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)):
        members = []
        for row in graded:
            p = float(row[p1_key])
            conf = max(p, 1 - p)
            if low <= conf < high:
                side = row.get(side_key) if side_key else (1 if p > 0.5 else 2)
                members.append((conf, int(side == row["winner"])))
        if members:
            mean_conf = sum(c for c, _ in members) / len(members)
            rate = sum(w for _, w in members) / len(members)
            bins.append({"bin": f"{low}-{high}", "n": len(members),
                         "mean_confidence": round(mean_conf, 6),
                         "observed_win_rate": round(rate, 6),
                         "gap": round(mean_conf - rate, 6)})
    return {
        "eligible": len(rows), "issued": len(issued), "abstained": len(rows) - len(issued),
        "graded": len(graded), "correct": correct, "incorrect": len(graded) - correct,
        "accuracy": correct / len(graded), "accuracy_wilson_95": _wilson(correct, len(graded)),
        "brier": brier / len(graded), "log_loss": log_loss / len(graded),
        "calibration": bins,
    }


def _manager_policy_v1() -> ManagerPolicyV1:
    return ManagerPolicyV1(
        manager_policy_version_id=1, policy_key="tennis_manager_consensus",
        policy_version="v1",
        three_agent_max_probability_spread=Decimal("0.080000"),
        agent3_abstention_max_probability_spread=Decimal("0.060000"),
        min_active_agent_probability=Decimal("0.500000"),
        allow_agent3_abstention=True,
    )


class _Vote:
    def __init__(self, agent_code: str, status: str, side: int | None,
                 confidence: Decimal | None):
        from sports_edge_tennis.agents.contracts import AGENT_PROBABILITY_REPRESENTATIONS
        self.agent_code = agent_code
        self.prediction_status = status
        self.selection_side = side
        self.win_probability = confidence
        self.probability_representation = (
            AGENT_PROBABILITY_REPRESENTATIONS[agent_code]
            if status == "PREDICTED" and confidence is not None else None)


def _make_vote(agent: str, p1: Decimal | None, side: int | None):
    if p1 is None or side is None:
        return _Vote(agent, "ABSTAINED", None, None)
    p1 = p1 if isinstance(p1, Decimal) else Decimal(str(p1))
    confidence = p1 if side == 1 else Decimal(1) - p1
    return _Vote(agent, "PREDICTED", side, confidence)


def _manager_decision(row: dict, a3_p1: Decimal | None, a3_side: int | None) -> dict[str, Any]:
    votes = (
        _make_vote(A1, row["a1_p1"], row["a1_side"]),
        _make_vote(A2, row["a2_p1"], row["a2_side"]),
        _make_vote(A3, a3_p1, a3_side),
    )
    result = evaluate_consensus(votes, match_id=row["fixture_id"],
                                prediction_run_id=row["run_id"], policy=_manager_policy_v1(),
                                as_of=row["as_of"])
    return {"status": result.manager_status, "reason": result.reason_code,
            "side": result.selected_side,
            "confidence": result.consensus_probability}


def _load_targets(conn: psycopg.Connection, issues: dict[int, dict]):
    fids = list(issues)
    cutoffs = [_parse_time(issues[fid]["as_of"]) for fid in fids]
    rows = conn.execute("""
        WITH q(fid, cutoff) AS (
            SELECT * FROM unnest(%s::bigint[], %s::timestamptz[])
        )
        SELECT q.fid, mv.match_start_at, mv.surface::text, te.surface::text,
               mv.player_1_id, mv.player_2_id, mv.as_of
        FROM q
        JOIN matches m ON m.match_id = q.fid
        JOIN tournament_editions te ON te.tournament_edition_id = m.tournament_edition_id
        JOIN LATERAL (
            SELECT * FROM match_versions mv
            WHERE mv.match_id = q.fid AND mv.as_of <= q.cutoff
              AND mv.source_observed_at <= q.cutoff AND mv.ingested_at <= q.cutoff
            ORDER BY mv.as_of DESC, mv.source_observed_at DESC, mv.match_version_id DESC
            LIMIT 1
        ) mv ON TRUE
        ORDER BY q.cutoff, q.fid
    """, (fids, cutoffs)).fetchall()
    by_cutoff: dict[datetime, set[int]] = {}
    for row in rows:
        by_cutoff.setdefault(_parse_time(issues[row[0]]["as_of"]), set()).update((row[4], row[5]))
    mappings = {cutoff: resolve_model_player_ids(conn, player_ids=ids, as_of=cutoff)
                for cutoff, ids in by_cutoff.items()}
    out = {}
    for row in rows:
        fid = row[0]
        cutoff = _parse_time(issues[fid]["as_of"])
        mapping = mappings[cutoff]
        p1 = mapping.get(row[4], row[4])
        p2 = mapping.get(row[5], row[5])
        out[fid] = {
            "cutoff": cutoff, "surface": row[2] or row[3],
            "match_version_surface": row[2], "tournament_surface": row[3],
            "player_1_id": p1, "player_2_id": p2,
        }
    return out


def analyze(conn: psycopg.Connection, p06_dir: Path) -> dict[str, Any]:
    roster = load_bound(p06_dir / "roster.jsonl")
    issues = load_bound(p06_dir / "issues.jsonl")
    grades = load_bound(p06_dir / "grades.jsonl")
    conn.execute("SET default_transaction_read_only=on")
    max_cutoff = max(_parse_time(issue["as_of"]) for issue in issues.values())
    raw_history = a3h.load_agent3_history(conn, cutoff=max_cutoff)
    matches = []
    for obs in raw_history:
        if obs.outcome_status != "COMPLETED" or obs.winner_side not in (1, 2):
            continue
        visible_at = max(_utc(obs.result_source_observed_at), _utc(obs.result_as_of),
                         _utc(obs.version_source_observed_at), _utc(obs.version_as_of))
        if visible_at >= max_cutoff:
            continue
        matches.append(ResearchMatch(
            match_id=obs.match_id, player_1_id=obs.player_1_id,
            player_2_id=obs.player_2_id, winner_side=obs.winner_side,
            surface=obs.surface, match_start_at=obs.match_start_at,
            visible_at=visible_at))
    index = SoftNetworkIndex(matches)
    targets = _load_targets(conn, issues)
    rows = []
    original_a3_reasons = Counter()
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        eligible = lock <= start - timedelta(minutes=30)
        winner = present_grade(grade, lock) if eligible else None
        votes = {agent: vote(agent, body) for agent, body in issue["votes"].items()}
        original_a3_reasons[issue["votes"][A3].get("reason") or "NONE"] += 1
        a1 = p_one(votes[A1])
        a2 = p_one(votes[A2])
        a1_side = votes[A1].selection_side if votes[A1].prediction_status == "PREDICTED" else None
        a2_side = votes[A2].selection_side if votes[A2].prediction_status == "PREDICTED" else None
        manager = stored_pick(issue["stored_manager"])
        target = targets[fid]
        rows.append({
            "fixture_id": fid, "tour": fixture["tour"], "eligible": eligible,
            "period": "earlier" if lock < SPLIT else "later", "lock": lock,
            "as_of": asof, "run_id": issue["run_id"], "winner": winner,
            "a1_p1": a1, "a1_side": a1_side, "a2_p1": a2, "a2_side": a2_side,
            "manager_side": manager.side if manager else None,
            "manager_status": issue["stored_manager"]["status"],
            "manager_reason": issue["stored_manager"]["reason"],
            "target": target,
        })
    eligible = [row for row in rows if row["eligible"]]
    variant_reports = {}
    for name, config in VARIANTS.items():
        for row in eligible:
            target = row["target"]
            result = predict_soft_network(
                index, player_1_id=target["player_1_id"],
                player_2_id=target["player_2_id"], surface=target["surface"],
                cutoff=target["cutoff"], config=config)
            row[f"a3_{name}_p1"] = (
                result.get("player_1_probability") if result["status"] == "EXPERIMENTAL_PREDICTION"
                else None)
            row[f"a3_{name}_side"] = result.get("selection_side")
            row[f"a3_{name}_reason"] = result.get("reason")
            row[f"a3_{name}_diagnostics"] = result.get("diagnostics", {})
            row[f"a3_{name}_score"] = result.get("diagnostics", {}).get("score")
            if result["status"] == "EXPERIMENTAL_PREDICTION":
                a3_side = result["selection_side"]
                a3_p1 = Decimal(str(result["player_1_probability"]))
                row[f"blend_{name}_p1"] = (
                    (float(row["a1_p1"]) + float(a3_p1)) / 2.0)
                # A1/A2 raw fallback blended with A3 where A3 active.
                pool = float(row["a1_p1"]) if row["a2_p1"] is None else (
                    (float(row["a1_p1"]) + float(row["a2_p1"])) / 2.0)
                row[f"a1a2a3_{name}_p1"] = (pool + float(a3_p1)) / 2.0
            else:
                row[f"blend_{name}_p1"] = None
                row[f"a1a2a3_{name}_p1"] = None
        issued = [row for row in eligible if row[f"a3_{name}_p1"] is not None]
        completed_issued = [row for row in issued if row["winner"] in (1, 2)]
        a1_on_issued = _metrics(completed_issued, "a1_p1")
        blend_on_issued = _metrics(completed_issued, f"blend_{name}_p1")
        a1a2_on_issued = _metrics(completed_issued, "a2_p1")
        # Manager v1 and candidate-esque add-on effect using research A3.
        changed = 0
        added = []
        for row in eligible:
            new_decision = _manager_decision(
                row, row.get(f"a3_{name}_p1"), row.get(f"a3_{name}_side"))
            if (new_decision["status"], new_decision["reason"], new_decision["side"]) != (
                    row["manager_status"], row["manager_reason"], row["manager_side"]):
                changed += 1
            if new_decision["side"] is not None and row["manager_side"] is None:
                added.append((row, new_decision))
        added_graded = [row for row, _ in added if row["winner"] in (1, 2)]
        added_correct = sum(1 for row, decision in added
                            if row["winner"] in (1, 2) and decision["side"] == row["winner"])
        # Development-only calibration of the soft-network score on the earlier
        # historical block (no later-block outcome used).
        fit_rows = [row for row in eligible
                    if row["period"] == "earlier" and row["winner"] in (1, 2)
                    and row.get(f"a3_{name}_score") is not None]
        slope = fit_logistic_scale(
            [(float(row[f"a3_{name}_score"]), 1 if row["winner"] == 1 else 0)
             for row in fit_rows], initial=0.85, l2=0.1) if len(fit_rows) >= 10 else 0.85
        for row in eligible:
            score = row.get(f"a3_{name}_score")
            if row.get(f"a3_{name}_p1") is None or score is None:
                row[f"a3_{name}_calibrated_p1"] = None
            else:
                row[f"a3_{name}_calibrated_p1"] = calibrated_probability(float(score), slope)
            if row[f"a3_{name}_calibrated_p1"] is not None:
                row[f"blend_calibrated_{name}_p1"] = (
                    (float(row["a1_p1"]) + row[f"a3_{name}_calibrated_p1"]) / 2.0)
            else:
                row[f"blend_calibrated_{name}_p1"] = None
        candidate_before = []
        candidate_after = []
        for row in eligible:
            original_sel = select_candidate({"p1_a1": row["a1_p1"], "p1_a2": row["a2_p1"]})
            if original_sel is not None:
                candidate_before.append((row, original_sel))
            a1_for_candidate = (Decimal(str(row[f"blend_calibrated_{name}_p1"]))
                                if row[f"a3_{name}_calibrated_p1"] is not None
                                else row["a1_p1"])
            after_sel = select_candidate({"p1_a1": a1_for_candidate, "p1_a2": row["a2_p1"]})
            if after_sel is not None:
                candidate_after.append((row, after_sel))
        def candidate_summary(selected_pairs):
            graded = [(r, s) for r, s in selected_pairs if r["winner"] in (1, 2)]
            correct = sum(1 for r, s in graded if s.side == r["winner"])
            return {"selected": len(selected_pairs), "coverage": len(selected_pairs) / len(eligible),
                    "graded": len(graded), "correct": correct,
                    "accuracy": correct / len(graded) if graded else None}
        candidate_before_summary = candidate_summary(candidate_before)
        candidate_after_summary = candidate_summary(candidate_after)
        variant_reports[name] = {
            "config": config.__dict__,
            "a3_research_metrics": _metrics(eligible, f"a3_{name}_p1"),
            "a3_research_metrics_earlier": _metrics(
                [row for row in eligible if row["period"] == "earlier"], f"a3_{name}_p1"),
            "a3_research_metrics_later": _metrics(
                [row for row in eligible if row["period"] == "later"], f"a3_{name}_p1"),
            "issued_fixture_ids_sha256": hashlib.sha256(
                ",".join(map(str, sorted(row["fixture_id"] for row in issued))).encode()).hexdigest(),
            "on_a3_issued_completed": {
                "n": len(completed_issued),
                "a1_only": a1_on_issued,
                "a1_plus_a3_equal_blend": blend_on_issued,
                "a1a2_pool_only": a1a2_on_issued,
                "a1a2_plus_a3_equal_blend": _metrics(completed_issued, f"a1a2a3_{name}_p1"),
                "brier_delta_blend_minus_a1": (
                    blend_on_issued["brier"] - a1_on_issued["brier"]
                    if blend_on_issued["brier"] is not None else None),
                "log_loss_delta_blend_minus_a1": (
                    blend_on_issued["log_loss"] - a1_on_issued["log_loss"]
                    if blend_on_issued["log_loss"] is not None else None),
            },
            "calibrated_on_earlier": {
                "slope": slope,
                "a3_calibrated_metrics": _metrics(eligible, f"a3_{name}_calibrated_p1"),
                "on_issued_completed": {
                    "n": len(completed_issued),
                    "a1_only": a1_on_issued,
                    "a3_calibrated_only": _metrics(completed_issued, f"a3_{name}_calibrated_p1"),
                    "a1_plus_calibrated_a3_equal_blend": _metrics(
                        completed_issued, f"blend_calibrated_{name}_p1"),
                    "brier_delta_blend_minus_a1": (
                        _metrics(completed_issued, f"blend_calibrated_{name}_p1")["brier"]
                        - a1_on_issued["brier"]),
                    "log_loss_delta_blend_minus_a1": (
                        _metrics(completed_issued, f"blend_calibrated_{name}_p1")["log_loss"]
                        - a1_on_issued["log_loss"]),
                },
            },
            "manager_candidate_before": candidate_before_summary,
            "manager_candidate_with_calibrated_a3": candidate_after_summary,
            "manager_v1_changed_decisions": changed,
            "manager_v1_added_selections": len(added),
            "manager_v1_added_correct": added_correct,
            "manager_v1_added_graded": len(added_graded),
            "manager_v1_added_fixture_ids_sha256": hashlib.sha256(
                ",".join(map(str, sorted(row["fixture_id"] for row, _ in added))).encode()).hexdigest(),
            "reason_counts": dict(sorted(Counter(
                row[f"a3_{name}_reason"] or "NONE" for row in eligible).items())),
        }
    report = {
        "schema": SCHEMA,
        "research_module_version": A3_RESEARCH_VERSION,
        "classification": "RETROSPECTIVE_RESEARCH_RECONSTRUCTION_NOT_ORIGINAL_ISSUED",
        "source_hashes": EXPECTED,
        "snapshot": {
            "loaded_history_rows": len(raw_history),
            "completed_visible_match_rows": len(matches),
            "indexed_match_count": index.match_count,
            "target_rows": len(eligible),
            "original_a3_reason_counts": dict(sorted(original_a3_reasons.items())),
        },
        "variants": variant_reports,
        "boundaries": {
            "production_agent3_changed": False,
            "no_threshold_relaxation_in_production": True,
            "no_provider_calls": True,
            "no_database_writes": True,
            "not_original_issued_a3": True,
        },
    }
    report["checks"] = consistency_checks(report)
    return report


def consistency_checks(report: dict[str, Any]) -> list[str]:
    problems = []
    for name, block in report["variants"].items():
        m = block["a3_research_metrics"]
        if m["issued"] > m["eligible"]:
            problems.append(f"{name}: issued exceeds eligible")
        if m["correct"] + m["incorrect"] != m["graded"]:
            problems.append(f"{name}: graded sum mismatch")
        on = block["on_a3_issued_completed"]
        if on["n"] != on["a1_only"]["graded"]:
            problems.append(f"{name}: issued completed mismatch")
        if block["manager_v1_added_correct"] > block["manager_v1_added_graded"]:
            problems.append(f"{name}: added correct exceeds graded")
        cal = block["calibrated_on_earlier"]
        if not (cal["slope"] > 0 and math.isfinite(cal["slope"])):
            problems.append(f"{name}: invalid calibration slope")
        own = cal["a3_calibrated_metrics"]
        if own["correct"] + own["incorrect"] != own["graded"] or own["issued"] > own["eligible"]:
            problems.append(f"{name}: calibrated metrics sum mismatch")
        for key in ("manager_candidate_before", "manager_candidate_with_calibrated_a3"):
            summary = block[key]
            if summary["correct"] > summary["graded"] or summary["graded"] > summary["selected"]:
                problems.append(f"{name}: {key} denominator order invalid")
    return problems


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 22 Agent 3 soft common-opponent research",
        "",
        f"Version `{report['research_module_version']}`. Classification: "
        f"`{report['classification']}`. Production A3 unchanged.",
        "",
        f"Snapshot: {report['snapshot']}",
        "",
        "| Variant | A3 issued | A3 accuracy | A3 Brier | A3 log loss | A1 Brier on same | Blend Brier | Blend delta | Manager added correct/graded |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, block in report["variants"].items():
        m = block["a3_research_metrics"]
        on = block["on_a3_issued_completed"]
        lines.append(
            f"| {name} | {m['issued']} | {m['accuracy']} | {m['brier']} | {m['log_loss']} | "
            f"{on['a1_only']['brier']} | {on['a1_plus_a3_equal_blend']['brier']} | "
            f"{on['brier_delta_blend_minus_a1']} | "
            f"{block['manager_v1_added_correct']} / {block['manager_v1_added_graded']} |")
    lines += [
        "",
        "## Earlier-block calibrated soft-network score (research only)",
        "",
        "The one-parameter logistic scale is fitted on the earlier historical block only "
        "and applied unchanged to both blocks; it is not a production calibration.",
        "",
        "| Variant | Slope | A3 calibrated accuracy | A3 cal Brier | A3 cal log loss | A1 Brier on same | Cal blend Brier | Cal blend delta | Cal blend log-loss delta |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, block in report["variants"].items():
        cal = block["calibrated_on_earlier"]
        own = cal["a3_calibrated_metrics"]
        on = cal["on_issued_completed"]
        lines.append(
            f"| {name} | {cal['slope']:.6f} | {own['accuracy']} | {own['brier']} | "
            f"{own['log_loss']} | {on['a1_only']['brier']} | "
            f"{on['a1_plus_calibrated_a3_equal_blend']['brier']} | "
            f"{on['brier_delta_blend_minus_a1']} | {on['log_loss_delta_blend_minus_a1']} |")
    lines += [
        "",
        "## Manager research-candidate impact of calibrated A3 blend",
        "",
        "| Variant | Candidate before selected / acc | Candidate with calibrated A3 selected / acc |",
        "|---|---|---|",
    ]
    for name, block in report["variants"].items():
        before = block["manager_candidate_before"]
        after = block["manager_candidate_with_calibrated_a3"]
        lines.append(
            f"| {name} | {before['selected']} / {before['accuracy']} | "
            f"{after['selected']} / {after['accuracy']} |")
    lines += ["", "## Consistency checks", ""]
    lines.append("All consistency checks passed." if not report["checks"]
                 else "\n".join(f"- {p}" for p in report["checks"]))
    lines.append("")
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
    args.out_json.write_text(json.dumps(report, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
                             encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({"variants": {k: {kk: v[kk] for kk in (
        "a3_research_metrics", "manager_v1_changed_decisions",
        "manager_v1_added_selections", "manager_v1_added_correct")}
        for k, v in report["variants"].items()}, "problems": report["checks"]},
        indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
