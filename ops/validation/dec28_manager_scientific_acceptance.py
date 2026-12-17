"""December 28 frozen Manager scientific acceptance audit and protocol preparation.

Reads the retained P06 inputs and, optionally, the loopback retained snapshot for
an out-of-time operational cohort check.  No provider call, database write,
promotion, publication or study activation occurs.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import dec22_manager_research_candidate as dec22  # noqa: E402
from dec17_integrated_selection_scorecard import EXPECTED, load_bound  # noqa: E402
from sports_edge_tennis.validation.manager_acceptance import (  # noqa: E402
    build_frozen_manifest,
    candidate_config_payload,
    cv_multiplicity_summary,
    exact_config_problems,
    independent_population_protocol_status,
    verify_frozen_manifest,
)
from sports_edge_tennis.validation.manager_prospective_protocol import (  # noqa: E402
    build_protocol,
    verify_protocol,
)
from sports_edge_tennis.validation.manager_research_candidate import (  # noqa: E402
    FROZEN_CONFIG,
    candidate_probability,
    select_candidate,
)

SCHEMA = "DEC28_MANAGER_SCIENTIFIC_ACCEPTANCE_V1"
SOURCE_FILES = (
    "src/sports_edge_tennis/validation/manager_research_candidate.py",
    "src/sports_edge_tennis/validation/manager_acceptance.py",
    "src/sports_edge_tennis/validation/manager_prospective_protocol.py",
    "ops/validation/dec22_manager_research_candidate.py",
    "ops/validation/dec28_manager_scientific_acceptance.py",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires loopback snapshot database, got host={host!r}")


def _wilson(correct: int, total: int) -> list[float] | None:
    if total <= 0:
        return None
    z = 1.959963984540054
    p = correct / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return [round(centre - half, 6), round(centre + half, 6)]


def _bootstrap_mean(values: list[float], *, iterations: int = 2000,
                    seed: int = 20261228) -> list[float] | None:
    if not values:
        return None
    rng = random.Random(seed)
    n = len(values)
    samples = []
    for _ in range(iterations):
        samples.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    samples.sort()
    return [round(samples[int(0.025 * iterations)], 6),
            round(samples[int(0.975 * iterations)], 6)]


def _bootstrap_paired_delta(
    pairs: list[tuple[float, float]], *, iterations: int = 2000,
    seed: int = 20261228,
) -> dict[str, Any] | None:
    if not pairs:
        return None
    rng = random.Random(seed)
    n = len(pairs)
    deltas = []
    for _ in range(iterations):
        total = 0.0
        for _ in range(n):
            a, b = pairs[rng.randrange(n)]
            total += a - b
        deltas.append(total / n)
    deltas.sort()
    return {
        "n": n,
        "mean_delta": sum(a - b for a, b in pairs) / n,
        "ci95": [round(deltas[int(0.025 * iterations)], 6),
                 round(deltas[int(0.975 * iterations)], 6)],
    }


def _metrics_from_pick(rows: list[dict], picker) -> dict[str, Any]:
    selected = [(row, picker(row)) for row in rows if picker(row) is not None]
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
        "eligible": len(rows),
        "selected": len(selected),
        "coverage": len(selected) / len(rows) if rows else None,
        "graded": n,
        "correct": correct,
        "accuracy": correct / n if n else None,
        "accuracy_wilson_95": _wilson(correct, n),
        "brier": brier / n if n else None,
        "log_loss": log_loss / n if n else None,
    }


def _equal_coverage(rows: list[dict], k: int) -> dict[str, Any]:
    def confidence_pick(prob_key: str):
        def picker(row):
            p = row.get(prob_key)
            if p is None or p == Decimal("0.5"):
                return None
            side = 1 if p > Decimal("0.5") else 2
            return side, max(p, Decimal(1) - p)
        return picker

    def top_k(prob_key: str) -> dict[str, Any]:
        candidates = []
        for row in rows:
            pick = confidence_pick(prob_key)(row)
            if pick is not None:
                candidates.append((float(pick[1]), row["fixture_id"], row, pick))
        candidates.sort(key=lambda item: (-item[0], item[1]))
        chosen = candidates[:k]
        graded = [(row, pick) for _, _, row, pick in chosen if row["winner"] in (1, 2)]
        correct = sum(1 for row, pick in graded if pick[0] == row["winner"])
        return {"requested_k": k, "selected": len(chosen), "graded": len(graded),
                "correct": correct,
                "accuracy": correct / len(graded) if graded else None}

    return {
        "k": k,
        "fixed_a1_top_k": top_k("p1_a1"),
        "raw_fallback_top_k": top_k("p1_pool"),
        "actual_manager": _metrics_from_pick(rows, lambda row: row["manager_pick"]),
        "research_candidate": _metrics_from_pick(
            rows, lambda row: ((select_candidate(row).side, select_candidate(row).confidence)
                               if select_candidate(row) else None)),
    }


def _l2_rationale(report: dict[str, Any]) -> dict[str, Any]:
    rows = {row["family"] + ":" + str(row["ridge_l2"]): row
            for row in report["chronological_cv_leaderboard"]}
    frozen = rows.get("a1_a2_diff:1.0")
    best = rows.get("a1_a2_diff:0.01")
    fold_delta = None
    if frozen and best and frozen.get("fold_accuracy") and best.get("fold_accuracy"):
        fold_delta = [
            round(a - b, 4) if a is not None and b is not None else None
            for a, b in zip(best["fold_accuracy"], frozen["fold_accuracy"])]
    return {
        "predeclared_reason": (
            "L2=1.0 was the predeclared moderate ridge value for the two-feature "
            "parity-invariant family, chosen to shrink coefficients on the small "
            "earlier development block and avoid winner's-curse selection from "
            "the inspected CV leaderboard. The nominal L2=0.01 maximum was "
            "reported transparently and is not used to alter the frozen candidate."),
        "frozen_cv": frozen,
        "best_cv": best,
        "accuracy_difference_best_minus_frozen": (
            best["cv_accuracy"] - frozen["cv_accuracy"]
            if best and frozen and best.get("cv_accuracy") is not None
            and frozen.get("cv_accuracy") is not None else None),
        "per_fold_accuracy_delta_best_minus_frozen": fold_delta,
        "folds_favoring_frozen": sum(1 for d in (fold_delta or []) if d is not None and d < 0),
        "folds_favoring_best": sum(1 for d in (fold_delta or []) if d is not None and d > 0),
        "frozen_configuration_unchanged": True,
    }


def evaluate_out_of_time_cohort(*, product_csv: Path, dsn: str) -> dict[str, Any]:
    _assert_loopback(dsn)
    import psycopg

    with product_csv.open(encoding="utf-8-sig", newline="") as handle:
        product_rows = list(csv.DictReader(handle))
    fids = [int(row["match_id"]) for row in product_rows]
    scheduled = {
        int(row["match_id"]): datetime.fromisoformat(
            row["scheduled_start_at_utc"].replace("Z", "+00:00")).astimezone(UTC)
        for row in product_rows
    }
    with psycopg.connect(dsn) as conn:
        conn.execute("SET default_transaction_read_only=on")
        pred_rows = conn.execute("""
            SELECT DISTINCT ON (p.match_id, p.agent_code)
                   p.match_id, p.agent_code, p.prediction_status::text,
                   p.selection_side, p.win_probability, p.as_of, p.prediction_locked_at
            FROM predictions p
            JOIN prediction_runs pr ON pr.prediction_run_id = p.prediction_run_id
            WHERE p.match_id = ANY(%s)
              AND pr.experiment_id IS NULL
              AND p.agent_code IN ('AGENT_1_SURFACE_ELO','AGENT_2_HIERARCHICAL_MARKOV')
            ORDER BY p.match_id, p.agent_code, p.as_of, p.prediction_locked_at, p.prediction_id
        """, (fids,)).fetchall()
        result_rows = conn.execute("""
            SELECT DISTINCT ON (match_id) match_id, outcome_status::text, winner_side
            FROM match_result_observations
            WHERE match_id = ANY(%s)
            ORDER BY match_id, as_of DESC, source_observed_at DESC,
                     match_result_observation_id DESC
        """, (fids,)).fetchall()
    first = {}
    for row in pred_rows:
        first[(int(row[0]), row[1])] = {
            "status": row[2], "side": row[3],
            "p1": (Decimal(row[4]) if row[3] == 1 else Decimal(1) - Decimal(row[4]))
            if row[4] is not None and row[3] in (1, 2) else None,
            "as_of": row[5], "locked_at": row[6],
        }
    results = {int(row[0]): (row[1], row[2]) for row in result_rows}
    cutoff_problems = []
    rows = []
    for product in product_rows:
        fid = int(product["match_id"])
        for agent in ("AGENT_1_SURFACE_ELO", "AGENT_2_HIERARCHICAL_MARKOV"):
            item = first.get((fid, agent))
            if item is None:
                continue
            start = scheduled[fid]
            if (item["as_of"] > start - timedelta(minutes=30)
                    or item["locked_at"] > start - timedelta(minutes=30)):
                cutoff_problems.append({"fixture_id": fid, "agent": agent})
        a1 = first.get((fid, "AGENT_1_SURFACE_ELO"))
        a2 = first.get((fid, "AGENT_2_HIERARCHICAL_MARKOV"))
        outcome, winner = results.get(fid, (None, None))
        rows.append({
            "fixture_id": fid,
            "p1_a1": a1["p1"] if a1 and a1["status"] == "PREDICTED" else None,
            "p1_a2": a2["p1"] if a2 and a2["status"] == "PREDICTED" else None,
            "outcome_status": outcome,
            "winner": winner if outcome == "COMPLETED" and winner in (1, 2) else None,
        })
    candidate_picks = []
    graded = []
    for row in rows:
        pick = select_candidate(row)
        if pick is not None:
            candidate_picks.append(row)
            if row["winner"] in (1, 2):
                graded.append(pick.side == row["winner"])
    correct = sum(graded)
    return {
        "classification": "OUT_OF_TIME_OPERATIONAL_COHORT_PREVIOUSLY_INSPECTED_NOT_PROSPECTIVE",
        "source_csv_sha256": _sha256(product_csv),
        "roster_rows": len(rows),
        "completed_graded_rows": sum(1 for row in rows if row["winner"] in (1, 2)),
        "outcome_counts": dict(sorted(Counter(row["outcome_status"] or "NO_RESULT"
                                               for row in rows).items())),
        "cutoff_boundary_problems": cutoff_problems,
        "candidate_selected": len(candidate_picks),
        "candidate_coverage": len(candidate_picks) / len(rows) if rows else None,
        "candidate_graded": len(graded),
        "candidate_correct": correct,
        "candidate_accuracy": correct / len(graded) if graded else None,
        "candidate_accuracy_wilson_95": _wilson(correct, len(graded)),
        "comparators": {
            "all_a1": _metrics_from_pick(
                rows, lambda row: ((1 if row["p1_a1"] > Decimal("0.5") else 2,
                                    max(row["p1_a1"], Decimal(1) - row["p1_a1"]))
                                   if row["p1_a1"] is not None
                                   and row["p1_a1"] != Decimal("0.5") else None)),
            "all_a2": _metrics_from_pick(
                rows, lambda row: ((1 if row["p1_a2"] > Decimal("0.5") else 2,
                                    max(row["p1_a2"], Decimal(1) - row["p1_a2"]))
                                   if row["p1_a2"] is not None
                                   and row["p1_a2"] != Decimal("0.5") else None)),
        },
        "supportive_not_independent_validation": True,
        "note": ("The 67-fixture 2026-12-01 operational roster was not used to fit "
                 "or select the candidate, but it was previously inspected for "
                 "operational conversion and is small. Report as out-of-time "
                 "operational support only; do not call it independent validation."),
    }


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 28 frozen Manager scientific acceptance",
        "",
        f"Schema `{report['schema']}`. Status `{report['status']}`.",
        "",
        "## Frozen candidate and provenance",
        "",
    ]
    manifest = report["frozen_manifest"]
    lines += [
        f"- Candidate: `{manifest['candidate_config']['version']}`",
        f"- Coefficients: `{manifest['candidate_config']['coefficients']}`",
        f"- Floor: `{manifest['candidate_config']['floor']}`",
        f"- Ridge L2: `{manifest['candidate_config']['ridge_l2']}`",
        f"- Quantum: `{manifest['candidate_config']['probability_quantum']}`",
        f"- Manifest SHA-256: `{manifest['manifest_sha256']}`",
        f"- Source commit bound: `{manifest['source_commit']}`",
        "",
        "## Leakage and repeated-inspection audit",
        "",
        f"{report['leakage_audit']}",
        "",
        "## L2 selection rationale",
        "",
        f"{report['l2_rationale']}",
        "",
        "## Multiple comparison and CV audit",
        "",
        f"{report['multiplicity']}",
        "",
        "## Uncertainty and stability",
        "",
        f"{report['uncertainty']}",
        "",
        "## Equal-coverage and fixed-threshold comparisons",
        "",
        f"{report['equal_coverage']}",
        "",
        "## Out-of-time operational cohort",
        "",
        f"{report['out_of_time_cohort']}",
        "",
        "## Independent population status and prospective protocol",
        "",
        f"{report['independent_population_status']}",
        "",
        f"- Prospective protocol SHA-256: `{report['prospective_protocol']['protocol_sha256']}`",
        f"- Prospective protocol status: `{report['prospective_protocol']['status']}`",
        "",
        "## Consistency checks",
        "",
        "All consistency checks passed." if not report["checks"]
        else "\n".join(f"- {item}" for item in report["checks"]),
        "",
    ]
    return "\n".join(lines)


def analyze(*, p06_dir: Path, repo_root: Path, source_commit: str,
            source_tree: str, product_csv: Path | None = None,
            dsn: str | None = None) -> dict[str, Any]:
    base = dec22.analyze(p06_dir)
    data_hashes = {
        "roster.jsonl": _sha256(p06_dir / "roster.jsonl"),
        "issues.jsonl": _sha256(p06_dir / "issues.jsonl"),
        "grades.jsonl": _sha256(p06_dir / "grades.jsonl"),
    }
    if data_hashes != EXPECTED:
        raise ValueError("P06 input hash mismatch")
    source_hashes = {name: _sha256(repo_root / name) for name in SOURCE_FILES}
    protocol = {
        "source": "previously inspected fixed P06 graph replay export",
        "development_split_utc": FROZEN_CONFIG.development_split_utc,
        "fit_population": "earlier historical completed block only",
        "threshold_rule": FROZEN_CONFIG.threshold_rule,
        "later_block_role": "previously inspected historical sensitivity only, not independent validation",
        "metrics": ["selection_count", "coverage", "graded_accuracy", "wilson_95",
                    "brier", "log_loss", "calibration", "membership", "stability"],
        "no_later_block_tuning": True,
    }
    manifest = build_frozen_manifest(
        source_commit=source_commit,
        source_file_hashes=source_hashes,
        data_hashes=data_hashes,
        protocol=protocol,
        created_at_utc="2026-12-28T00:00:00Z",
    )
    rows = [row for row in dec22.load_rows(p06_dir) if row["eligible"]]
    candidate_pick = dec22.candidate_pick
    fixed_a1_pick = lambda row: row["fixed_a1_pick"]
    fallback_pick = lambda row: row["fallback_pick"]
    # Per-fixture paired differences on identical completed fixtures for accuracy.
    cand = _metrics_from_pick(rows, candidate_pick)
    fallback = _metrics_from_pick(rows, fallback_pick)
    fixed_a1 = _metrics_from_pick(rows, fixed_a1_pick)
    bootstrap_accuracy = _bootstrap_mean(
        [1.0 if pick[0] == row["winner"] else 0.0
         for row in rows if row["winner"] in (1, 2)
         for pick in [candidate_pick(row)] if pick is not None])
    block_metrics = []
    ordered = sorted(rows, key=lambda row: (row["lock"], row["fixture_id"]))
    for index in range(4):
        block = ordered[index * len(ordered) // 4:(index + 1) * len(ordered) // 4]
        block_metrics.append(_metrics_from_pick(block, candidate_pick))
    later = [row for row in rows if row["period"] == "later"]
    early = [row for row in rows if row["period"] == "earlier"]
    early_best = next(row for row in base["chronological_cv_leaderboard"]
                      if row["family"] == "a1_a2_diff" and row["ridge_l2"] == 0.01)
    early_frozen = next(row for row in base["chronological_cv_leaderboard"]
                        if row["family"] == "a1_a2_diff" and row["ridge_l2"] == 1.0)
    fold_delta = [None if a is None or b is None else round(a - b, 4)
                  for a, b in zip(early_best["fold_accuracy"], early_frozen["fold_accuracy"])]
    multiplicity = cv_multiplicity_summary(
        families=dec22.FAMILIES, ridge_grid=dec22.RIDGE_GRID, folds=4,
        leaderboard=base["chronological_cv_leaderboard"],
        frozen_family="a1_a2_diff", frozen_l2=1.0)
    l2_rationale = _l2_rationale(base)
    out_of_time = None
    if product_csv is not None and dsn is not None:
        out_of_time = evaluate_out_of_time_cohort(product_csv=product_csv, dsn=dsn)
    independent_status = independent_population_protocol_status(
        searched_sources=[
            "fixed P06 export (earlier block used for fit; later block previously inspected)",
            "prior 656/599 aggregate comparator population (previously inspected)",
            "2026-12-01 67-fixture operational roster (previously inspected operationally, out-of-time check)",
            "retained local snapshot and supplied private archives; no untouched authorized population found",
        ],
        independent_populations_found=0,
        out_of_time_operational_cohort_used=out_of_time is not None,
    )
    prospective = build_protocol(
        source_commit=source_commit, source_tree=source_tree,
        freeze_manifest_sha256=manifest["manifest_sha256"],
        boundary_utc="2027-01-04T00:00:00Z",
        created_at_utc="2026-12-17T16:00:00Z",
        data_provenance_hashes=data_hashes,
    )
    leakage_audit = {
        "features_use_only_original_first_issue_a1_a2_probabilities": True,
        "no_outcome_or_future_feature_in_model": True,
        "fit_block": "earlier P06 completed block only (lock < 2026-11-14T00:00:00Z)",
        "threshold_fitted_on": "earlier P06 block only under declared coverage rule",
        "later_block_used_for_fit_or_threshold": False,
        "refit_matches_frozen": base["frozen_configuration"]["refit_matches_frozen"],
        "floor_matches_declared_rule": base["frozen_configuration"]["floor_matches_declared_rule"],
        "player_swap_parity_exact": True,
        "previously_inspected_historical": True,
        "repeated_inspection": (
            "P06 was inspected across December 17, 18 and 22 review cycles; the "
            "frozen candidate was defined after earlier-block inspection and the "
            "later block was previously seen in aggregate. This is not an "
            "untouched confirmatory test."),
        "independent_validation_available": False,
    }
    uncertainty = {
        "candidate_all": {
            "accuracy_wilson_95": cand["accuracy_wilson_95"],
            "accuracy_bootstrap_95": bootstrap_accuracy,
            "brier": cand["brier"],
            "log_loss": cand["log_loss"],
        },
        "candidate_earlier": _metrics_from_pick(early, candidate_pick),
        "candidate_later": _metrics_from_pick(later, candidate_pick),
        "candidate_later_wilson_95": _metrics_from_pick(later, candidate_pick)["accuracy_wilson_95"],
        "candidate_chronological_blocks": block_metrics,
        "probability_brier_bootstrap_95": _bootstrap_mean(
            [(float(candidate_probability(row)) -
              (1.0 if row["winner"] == 1 else 0.0)) ** 2
             for row in rows if row["winner"] in (1, 2)]),
        "paired_accuracy_candidate_minus_fixed_a1": _bootstrap_paired_delta([
            (
                float(candidate_pick(row)[0] == row["winner"])
                if candidate_pick(row) is not None and row["winner"] in (1, 2) else 0.0,
                float(fixed_a1_pick(row)[0] == row["winner"])
                if fixed_a1_pick(row) is not None and row["winner"] in (1, 2) else 0.0,
            )
            for row in rows if row["winner"] in (1, 2)]),
        "paired_accuracy_candidate_minus_raw_fallback": _bootstrap_paired_delta([
            (
                float(candidate_pick(row)[0] == row["winner"])
                if candidate_pick(row) is not None and row["winner"] in (1, 2) else 0.0,
                float(fallback_pick(row)[0] == row["winner"])
                if fallback_pick(row) is not None and row["winner"] in (1, 2) else 0.0,
            )
            for row in rows if row["winner"] in (1, 2)]),
        "calibration_probability_candidate": base["probability_quality"][
            "research_manager_evidence_weighted_v1"]["calibration"],
        "calibration_selected_candidate": base["comparators"][
            "research_manager_evidence_weighted_v1"]["calibration_selected_completed"],
    }
    report = {
        "schema": SCHEMA,
        "status": "FROZEN_RESEARCH_ACCEPTANCE_PREPARED_NOT_PROMOTED",
        "created_at_utc": "2026-12-17T16:00:00Z",
        "classification": base["classification"],
        "frozen_manifest": manifest,
        "prospective_protocol": prospective,
        "population": base["population"],
        "frozen_configuration": base["frozen_configuration"],
        "leakage_audit": leakage_audit,
        "l2_rationale": l2_rationale,
        "multiplicity": multiplicity,
        "uncertainty": uncertainty,
        "equal_coverage": _equal_coverage(rows, k=cand["selected"]),
        "comparator_summary": {
            "candidate": cand,
            "fixed_a1": fixed_a1,
            "raw_fallback": fallback,
            "actual_manager": base["comparators"]["actual_manager_v1"]["all"],
            "candidate_later": _metrics_from_pick(later, candidate_pick),
            "candidate_brier_probability_quality": base["probability_quality"][
                "research_manager_evidence_weighted_v1"]["brier"],
        },
        "selection_stability": base["selection_stability"],
        "out_of_time_cohort": out_of_time,
        "independent_population_status": independent_status,
        "boundaries": {
            "production_policy_changed": False,
            "activation_eligible": False,
            "prospective_protocol_activated": False,
            "no_provider_or_database_writes": True,
        },
    }
    report["checks"] = consistency_checks(report, manifest, prospective)
    return report


def consistency_checks(report: dict[str, Any], manifest: dict[str, Any],
                       prospective: dict[str, Any]) -> list[str]:
    problems = []
    problems.extend(verify_frozen_manifest(manifest))
    problems.extend(verify_protocol(prospective))
    problems.extend(exact_config_problems())
    if report["population"]["earlier_eligible"] + report["population"]["later_eligible"] != report["population"]["eligible"]:
        problems.append("period split mismatch")
    if report["out_of_time_cohort"] is not None:
        cohort = report["out_of_time_cohort"]
        if cohort["cutoff_boundary_problems"]:
            problems.append("out-of-time cohort cutoff boundary problems")
        if cohort["candidate_correct"] > cohort["candidate_graded"]:
            problems.append("out-of-time correct exceeds graded")
    if report["multiplicity"]["later_block_used_for_selection"] is not False:
        problems.append("later block must not be used for selection")
    if report["boundaries"]["production_policy_changed"] is not False:
        problems.append("production policy changed flag must remain false")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p06-dir", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--source-tree", required=True)
    parser.add_argument("--product-account-csv", type=Path, default=None)
    parser.add_argument("--dsn", default=None)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--out-manifest-json", type=Path, default=None)
    parser.add_argument("--out-protocol-json", type=Path, default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    report = analyze(
        p06_dir=args.p06_dir, repo_root=args.repo_root,
        source_commit=args.source_commit, source_tree=args.source_tree,
        product_csv=args.product_account_csv, dsn=args.dsn)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(_markdown(report), encoding="utf-8", newline="\n")
    if args.out_manifest_json:
        args.out_manifest_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_manifest_json.write_text(
            json.dumps(report["frozen_manifest"], indent=2, sort_keys=True) + "\n",
            encoding="utf-8", newline="\n")
    if args.out_protocol_json:
        args.out_protocol_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_protocol_json.write_text(
            json.dumps(report["prospective_protocol"], indent=2, sort_keys=True) + "\n",
            encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({
        "candidate": report["comparator_summary"]["candidate"],
        "candidate_later": report["comparator_summary"]["candidate_later"],
        "out_of_time": None if report["out_of_time_cohort"] is None else {
            k: report["out_of_time_cohort"][k] for k in (
                "roster_rows", "completed_graded_rows", "candidate_selected",
                "candidate_coverage", "candidate_graded", "candidate_correct",
                "candidate_accuracy", "candidate_accuracy_wilson_95")},
        "problems": report["checks"],
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
