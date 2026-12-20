"""Build the integrated predictive-performance arm inventory.

Reads the packaged historical evidence JSONs and writes JSON/Markdown/HTML with
every requested arm, exact denominators, cutoffs/populations, accuracy,
coverage, probability quality/calibration and explicit unavailable status.
No new model is fitted and no threshold is tuned.
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _arm_from_dec18(name: str, label: str, block: dict[str, Any], cutoff: dict[str, Any],
                    classification: str) -> dict[str, Any]:
    comp = block["comparators"][name]
    sm = comp["selection_metrics"]
    pq = comp.get("probability_quality") or {}
    return {
        "id": name,
        "requested_arm": label,
        "status": "AVAILABLE_HISTORICAL_RESEARCH",
        "classification": classification,
        "population": {
            "roster": 681, "eligible": sm.get("eligible"),
            "completed": 624, "period_split": "2026-11-14T00:00:00+00:00",
            "cutoffs": cutoff,
        },
        "selected": sm.get("selected"),
        "graded_completed": sm.get("graded_completed"),
        "correct": sm.get("correct"),
        "incorrect": sm.get("incorrect"),
        "ungraded_selected": sm.get("ungraded_selected"),
        "ungraded_by_status": sm.get("ungraded_by_status"),
        "coverage": sm.get("coverage"),
        "accuracy": sm.get("accuracy"),
        "accuracy_wilson_95": sm.get("accuracy_wilson_95"),
        "brier_selected": sm.get("brier_selected"),
        "log_loss_selected": sm.get("log_loss_selected"),
        "probability_quality": {
            "brier": pq.get("brier"), "log_loss": pq.get("log_loss"),
            "calibration_selected_completed": comp.get("calibration_selected_completed", []),
        },
        "note": "Historical research arm; fixed P06 roster; not production promotion.",
    }


def build(root: Path) -> dict[str, Any]:
    p02 = root / "02_Integrated_Predictive_Performance"
    p03 = root / "03_Manager_Frozen_Research"
    p04 = root / "04_A2_A3_Research"
    p05 = root / "05_Fixture_and_Bookmaker_Conversion"
    p06dir = root / "06_Commercial_Evaluation"
    dec18 = _read(p02 / "dec18_complete_predictive_comparison_20261218.json")
    mgr = _read(p03 / "dec28_manager_scientific_acceptance_20261228.json")
    a2 = _read(p04 / "dec28_a2_selective_policy_20261228.json")
    a3 = _read(p04 / "dec28_a3_conditional_and_denominator_20261228.json")
    comm = _read(p06dir / "dec28_commercial_evaluation_20261228.json")
    op = _read(p05 / "dec28_operational_evidence_audit_20261228.json")
    cutoff = dec18.get("cutoffs", {})
    populations = dec18.get("population", {})
    arms: list[dict[str, Any]] = []

    arms.append(_arm_from_dec18(
        "native_v1_replay", "Original system (native v1 replay / actual Manager input)",
        dec18, cutoff, "HISTORICAL_RESEARCH_ARMS_AVAILABLE"))
    arms.append(_arm_from_dec18(
        "original_a1_surface_elo", "Original A1 surface Elo (original probability only)",
        dec18, cutoff, "HISTORICAL_RESEARCH_ARMS_AVAILABLE"))
    arms.append(_arm_from_dec18(
        "fixed_a1_threshold", "Fixed A1 threshold historical arm (not corrected production A1)",
        dec18, cutoff, "HISTORICAL_RESEARCH_ARMS_AVAILABLE"))
    arms.append(_arm_from_dec18(
        "a2_hierarchical_markov", "Agent 2 hierarchical Markov (original P06 issued/abstained)",
        dec18, cutoff, "HISTORICAL_RESEARCH_ARMS_AVAILABLE"))
    arms.append(_arm_from_dec18(
        "agent3_intransitivity", "Agent 3 intransitivity (P06 original arm)",
        dec18, cutoff, "HISTORICAL_RESEARCH_ARMS_AVAILABLE"))
    arms.append(_arm_from_dec18(
        "combined_raw_a1_a2", "A1/A2 combined probability arm",
        dec18, cutoff, "HISTORICAL_RESEARCH_ARMS_AVAILABLE"))
    arms.append(_arm_from_dec18(
        "fixed_raw_fallback", "A1/A2 fixed raw fallback",
        dec18, cutoff, "HISTORICAL_RESEARCH_ARMS_AVAILABLE"))
    arms.append(_arm_from_dec18(
        "actual_manager_v1", "Original Manager v1",
        dec18, cutoff, "HISTORICAL_RESEARCH_ARMS_AVAILABLE"))
    arms.append(_arm_from_dec18(
        "research_a1_plus_a2_plus_a3", "Research A1+A2+A3 equal-weight (A3 abstained on P06)",
        dec18, cutoff, "HISTORICAL_RESEARCH_ARMS_AVAILABLE"))

    mgr_cand = mgr["comparator_summary"]["candidate"]
    arms.append({
        "id": "frozen_research_manager_candidate",
        "requested_arm": "Frozen enhanced Manager (MANAGER_RESEARCH_EVIDENCE_WEIGHTED_V1)",
        "status": "AVAILABLE_HISTORICAL_RESEARCH",
        "classification": "FROZEN_HISTORICAL_RESEARCH_NOT_PROMOTED",
        "population": {"roster": 681, **populations, "cutoffs": cutoff},
        "selected": mgr_cand["selected"], "graded_completed": mgr_cand["graded"],
        "correct": mgr_cand["correct"], "incorrect": mgr_cand["graded"] - mgr_cand["correct"],
        "ungraded_selected": mgr_cand["selected"] - mgr_cand["graded"],
        "coverage": mgr_cand["coverage"], "accuracy": mgr_cand["accuracy"],
        "accuracy_wilson_95": mgr_cand["accuracy_wilson_95"],
        "brier_selected": mgr_cand["brier"], "log_loss_selected": mgr_cand["log_loss"],
        "probability_quality": {
            "brier": mgr.get("comparator_summary", {}).get("candidate_brier_probability_quality"),
            "calibration_selected_completed": mgr.get("uncertainty", {}).get("calibration_selected_candidate", []),
        },
        "evidence_files": [
            "03_Manager_Frozen_Research/dec28_manager_scientific_acceptance_20261228.json",
            "03_Manager_Frozen_Research/dec28_manager_frozen_manifest_20261228.json",
            "03_Manager_Frozen_Research/dec22_manager_research_candidate_20261222.json",
        ],
        "note": "Frozen earlier-only research candidate; later block 55/73 = 75.34%; equal-coverage k=275 candidate 193/257 = 75.10% vs fixed A1 73.15% and fallback 73.93%; not prospective validation.",
    })
    a2all = a2["selective_policy"]["all"]
    a2mgr = a2all["manager_candidate"]
    arms.append({
        "id": "manager_plus_selective_a2",
        "requested_arm": "Manager + selective A2 (research retrospective reconstruction)",
        "status": "AVAILABLE_RETROSPECTIVE_RESEARCH_RECONSTRUCTION",
        "classification": "RETROSPECTIVE_RESEARCH_NOT_ORIGINAL_ISSUED_NOT_PROMOTED",
        "population": {"roster": 681, **populations, "cutoffs": cutoff},
        "selected": a2mgr["selected"], "graded_completed": a2mgr["graded"],
        "correct": a2mgr["correct"], "incorrect": a2mgr["graded"] - a2mgr["correct"],
        "ungraded_selected": a2mgr["selected"] - a2mgr["graded"],
        "coverage": a2mgr["coverage"], "accuracy": a2mgr["accuracy"],
        "accuracy_wilson_95": None,
        "brier_selected": None, "log_loss_selected": None,
        "probability_quality": {
            "note": "Selective A2 recovered subset: 67 fixtures, 63 completed, 39 correct = 61.90%; A2 issued 588/675, 547 graded, 331 correct, Brier 0.23633, log loss 0.66279.",
            "a2_metrics": a2all["a2_metrics"],
            "recovered": {
                "fixtures": a2all["recovered_fixtures"], "completed": a2all["recovered_completed"],
                "correct": a2all["recovered_correct"], "accuracy": a2all["recovered_accuracy"],
            },
        },
        "selected_policy": a2["selective_policy"]["selected_policy"],
        "evidence_files": [
            "04_A2_A3_Research/dec28_a2_selective_policy_20261228.json",
            "04_A2_A3_Research/a2_retrospective_variants_fixtures.csv",
        ],
        "note": "Earlier-only 48-policy research gate; original P06 A2 request bytes unavailable; production A2 unchanged.",
    })
    # A3 conditional shadow summary (not an accuracy-improvement arm).
    a3_variants = a3.get("conditional_evaluation", {}).get("variants", {})
    a3_summary = []
    for vname, block in a3_variants.items():
        for pname, item in block.get("policies", {}).items():
            a3_summary.append({
                "variant": vname, "policy": pname,
                "used_fixtures": item.get("used_fixtures"), "used_completed": item.get("used_completed"),
                "manager_candidate_after": item.get("manager_research_candidate_after"),
                "manager_v1_added_correct": item.get("manager_v1_added_correct"),
                "manager_v1_added_graded": item.get("manager_v1_added_graded"),
            })
    arms.append({
        "id": "agent3_conditional_shadow_research",
        "requested_arm": "Agent 3 conditional shadow / soft-network variants",
        "status": "AVAILABLE_SHADOW_RESEARCH_ONLY",
        "classification": "RETROSPECTIVE_SHADOW_RESEARCH_NOT_PROMOTED",
        "population": {"roster": 681, **populations, "cutoffs": cutoff},
        "selected": None, "graded_completed": None, "correct": None,
        "coverage": None, "accuracy": None, "accuracy_wilson_95": None,
        "brier_selected": None, "log_loss_selected": None,
        "probability_quality": {"note": "Matched-subset Brier/log loss improved slightly; Manager candidate accuracy declined from 75.10% to 74.50-74.60%; A3 remains shadow-only.", "variants": a3_summary},
        "evidence_files": [
            "04_A2_A3_Research/dec28_a3_conditional_and_denominator_20261228.json",
            "04_A2_A3_Research/a3_conditional_shadow_fixtures.csv",
        ],
        "note": "Do not promote A3 merely to increase participation.",
    })

    unavailable = dec18.get("unavailable_comparators", {})
    arms.extend([
        {
            "id": "corrected_a1_identical_cutoff", "requested_arm": "Corrected A1 at identical original P06 cutoff",
            "status": "UNAVAILABLE_MISSING_SOURCE_EVIDENCE",
            "classification": "BLOCKED BY MISSING SOURCE EVIDENCE",
            "evidence_detail": unavailable.get("corrected_a1_identical_original_cutoff"),
            "note": "Only later re-issued snapshot exists (642 overlapping fixture IDs, 0 identical original as_of); not substituted.",
            "calibration_selected_completed": None, "accuracy": None, "coverage": None,
        },
        {
            "id": "elo_comparator", "requested_arm": "Elo comparator (original overall/surface ratings)",
            "status": "UNAVAILABLE_MISSING_SOURCE_EVIDENCE",
            "classification": "BLOCKED BY MISSING SOURCE EVIDENCE",
            "evidence_detail": unavailable.get("elo_comparator"),
            "note": "Original A1 surface-Elo probability is available; original rating-pair inputs required to replay a separate Elo comparator at P06 cutoffs are absent.",
            "calibration_selected_completed": None, "accuracy": None, "coverage": None,
        },
        {
            "id": "hybrid_comparator", "requested_arm": "Hybrid / weighted A1+A2 / Manager C comparator",
            "status": "AVAILABLE_ONLY_ON_DISTINCT_PRIOR_POPULATION",
            "classification": "RESEARCH COMPLETE — NOT PROMOTED",
            "evidence_detail": unavailable.get("hybrid_comparator"),
            "prior_population": dec18.get("prior_frozen_comparators", {}).get("arms", {}).get("all", {}),
            "note": "Available on distinct prior 656-fixture / 599-settled aggregate; no identical-cutoff P06 replay fabricated.",
            "calibration_selected_completed": None, "accuracy": None, "coverage": None,
        },
        {
            "id": "bookmaker_probability_comparator", "requested_arm": "Bookmaker probability baseline (original-time)",
            "status": "UNAVAILABLE_ORIGINAL_TIME_MARKET_EVIDENCE",
            "classification": "BLOCKED BY MISSING SOURCE EVIDENCE",
            "evidence_detail": unavailable.get("bookmaker_probability_comparator"),
            "note": "Retained November capsule market_p1 original-time receipt/storage clock was withdrawn; later composites are not original-time comparators.",
            "calibration_selected_completed": None, "accuracy": None, "coverage": None,
        },
        {
            "id": "final_model_picks", "requested_arm": "Final Model Picks (priced selection arm)",
            "status": "UNAVAILABLE_MISSING_EXECUTABLE_PRICE_EVIDENCE",
            "classification": "BLOCKED BY MISSING SOURCE EVIDENCE",
            "evidence_detail": unavailable.get("model_picks"),
            "note": "Zero original-time executable two-sided price pairs retained for P06 selected fixtures; later composites/closing prices not admissible.",
            "calibration_selected_completed": None, "accuracy": None, "coverage": None,
        },
    ])

    inventory = {
        "schema": "DEC20_INTEGRATED_PERFORMANCE_ARM_INVENTORY_V1",
        "classification": "HISTORICAL_RESEARCH_ARM_INVENTORY_WITH_EXPLICIT_UNAVAILABLE_ARMS",
        "population": dec18.get("population"),
        "cutoffs": cutoff,
        "arm_count": len(arms),
        "available_or_partial_arm_ids": [a["id"] for a in arms if a.get("status", "").startswith(("AVAILABLE", "FROZEN"))],
        "unavailable_or_distinct_population_arm_ids": [a["id"] for a in arms if "UNAVAILABLE" in a.get("status", "") or "DISTINCT" in a.get("status", "")],
        "arms": arms,
        "operational_out_of_time_cohort": {
            "classification": mgr.get("out_of_time_cohort", {}).get("classification"),
            "candidate": {k: mgr.get("out_of_time_cohort", {}).get(k) for k in ("candidate_selected", "candidate_graded", "candidate_correct", "candidate_coverage", "candidate_accuracy", "candidate_accuracy_wilson_95")},
            "note": "67-fixture operational cohort, 27/34 = 79.41%; supportive out-of-time historical evidence only, not prospective validation.",
        },
        "boundaries": {
            "no_new_fitting_or_tuning": True,
            "final_period_not_used_for_tuning": True,
            "historical_research_not_production_promotion": True,
            "fixed_a1_threshold_is_historical_research_arm_not_corrected_production_a1": True,
            "unavailable_arms_not_fabricated": True,
        },
        "source_facts": {
            "p06_roster": populations.get("roster"), "p06_eligible": populations.get("eligible"),
            "p06_completed": populations.get("completed_eligible"),
            "a2_selective_top_line": "Manager + selective A2 271 selected / 252 graded / 192 correct = 76.19% at 40.15% coverage.",
            "a3_conditional_top_line": "Conditional A3 shadow rules use 62/87 fixtures; Manager candidate accuracy 74.50-74.60%; not promoted.",
            "operational_conversion": {
                "mapped_snapshot_rows": "1,260/1,260",
                "aggregate_request_attempts": 86, "raw_observation_rows": 632,
                "fixtures_with_raw": 20, "fixtures_without_raw": 47,
                "published_settled_bet_decisions": 7, "retained_delivery_receipts": 0,
                "executable_original_time_price_pairs": 0, "p08_status": "0/300",
                "commercial_roi": None,
            },
        },
    }
    return inventory


def render_html(inv: dict[str, Any]) -> str:
    rows = []
    for a in inv["arms"]:
        rows.append(
            "<tr>"
            f"<td>{html.escape(a['requested_arm'])}</td>"
            f"<td>{html.escape(str(a.get('status')))}</td>"
            f"<td>{html.escape(str(a.get('eligible', a.get('population', {}).get('eligible', 'n/a')) if isinstance(a.get('population'), dict) else a.get('eligible', 'n/a')))}</td>"
            f"<td>{html.escape(str(a.get('selected', 'n/a')))}</td>"
            f"<td>{html.escape(str(a.get('graded_completed', 'n/a')))}</td>"
            f"<td>{html.escape(str(a.get('correct', 'n/a')))}</td>"
            f"<td>{html.escape(('%.2f' % (a['accuracy']*100)) if isinstance(a.get('accuracy'), (int, float)) else str(a.get('accuracy', 'n/a')))}</td>"
            f"<td>{html.escape(('%.2f' % (a['coverage']*100)) if isinstance(a.get('coverage'), (int, float)) else str(a.get('coverage', 'n/a')))}</td>"
            f"<td>{html.escape(str(a.get('brier_selected', 'n/a')))}</td>"
            f"<td>{html.escape(str(a.get('note', '')))}</td>"
            "</tr>")
    calibration_rows = []
    for a in inv["arms"]:
        pq = a.get("probability_quality") or {}
        bins = pq.get("calibration_selected_completed") or []
        bin_text = "; ".join(
            f"{c.get('bin')}: n={c.get('n')}, gap={c.get('gap')}, conf={c.get('mean_confidence')}, obs={c.get('observed_win_rate')}"
            for c in bins) or "not available / see JSON"
        evidence = "; ".join(a.get("evidence_files", [])) or a.get("note", "")
        calibration_rows.append(
            "<tr>"
            f"<td>{html.escape(a['requested_arm'])}</td>"
            f"<td>{html.escape(str(a.get('brier_selected', 'n/a')))} / {html.escape(str(a.get('log_loss_selected', 'n/a')))}</td>"
            f"<td>{html.escape(bin_text)}</td>"
            f"<td>{html.escape(evidence)}</td>"
            "</tr>")
    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Integrated predictive performance arm inventory</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;max-width:1180px;margin:24px auto;line-height:1.45;color:#172b3a}}table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{border:1px solid #cbd5df;padding:6px;vertical-align:top;text-align:left}}th{{background:#e8eff3}}code{{background:#eef3f6;padding:1px 4px}}</style></head><body>
<h1>Integrated predictive performance — arm inventory (historical research)</h1>
<p>Fixed P06 population: {inv['population']['roster']} roster / {inv['population']['eligible']} eligible / {inv['population']['completed_eligible']} completed. Cutoffs: <code>{html.escape(json.dumps(inv['cutoffs'], sort_keys=True))}</code>.</p>
<div class="warn"><strong>Boundary:</strong> Historical research only. The fixed A1 threshold is a historical research arm, not evidence of corrected production A1 performance. Unavailable arms are not substituted. No threshold tuning or promotion.</div>
<table><tr><th>Requested arm</th><th>Status / classification</th><th>Eligible</th><th>Selected</th><th>Graded</th><th>Correct</th><th>Accuracy %</th><th>Coverage %</th><th>Brier</th><th>Evidence/limitation</th></tr>
{''.join(rows)}</table>
<h2>Operational out-of-time cohort (supportive only)</h2>
<p>Classification: {html.escape(str(inv['operational_out_of_time_cohort']['classification']))}. Candidate: {inv['operational_out_of_time_cohort']['candidate']['candidate_correct']}/{inv['operational_out_of_time_cohort']['candidate']['candidate_graded']} = {inv['operational_out_of_time_cohort']['candidate']['candidate_accuracy']:.2%} at {inv['operational_out_of_time_cohort']['candidate']['candidate_coverage']:.2%} coverage. {html.escape(inv['operational_out_of_time_cohort']['note'])}</p>
<h2>Arm calibration and evidence detail</h2>
<table><tr><th>Arm</th><th>Brier / log loss</th><th>Calibration bins (selected completed)</th><th>Evidence files / limitation</th></tr>
{''.join(calibration_rows)}
</table>
<p>Full structured per-arm detail (population, cutoffs, unavailability evidence, calibration arrays, uncertainty) is in <a href="Integrated_Performance_Arm_Inventory.json">Integrated_Performance_Arm_Inventory.json</a>; concise summary in <a href="Integrated_Performance_Arm_Inventory.md">Integrated_Performance_Arm_Inventory.md</a>.</p>
</body></html>"""
    return body


def render_md(inv: dict[str, Any]) -> str:
    lines = [
        "# Integrated predictive performance — arm inventory (historical research)",
        "",
        f"Fixed P06 population: {inv['population']['roster']} roster / {inv['population']['eligible']} eligible / {inv['population']['completed_eligible']} completed.",
        "",
        "| Arm | Status | Eligible | Selected | Graded | Correct | Accuracy | Coverage | Brier | Note |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for a in inv["arms"]:
        acc = f"{a['accuracy']*100:.2f}%" if isinstance(a.get("accuracy"), (int, float)) else "n/a"
        cov = f"{a['coverage']*100:.2f}%" if isinstance(a.get("coverage"), (int, float)) else "n/a"
        lines.append(f"| {a['requested_arm']} | {a['status']} | {a.get('eligible', 'n/a')} | {a.get('selected', 'n/a')} | "
                     f"{a.get('graded_completed', 'n/a')} | {a.get('correct', 'n/a')} | {acc} | {cov} | "
                     f"{a.get('brier_selected', 'n/a')} | {a.get('note', '')} |")
    lines += ["", "Historical research only; unavailable arms are not fabricated; no production promotion."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    out = args.out_dir or (args.package_root / "02_Integrated_Predictive_Performance")
    out.mkdir(parents=True, exist_ok=True)
    inv = build(args.package_root)
    (out / "Integrated_Performance_Arm_Inventory.json").write_text(
        json.dumps(inv, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    (out / "Integrated_Performance_Arm_Inventory.html").write_text(render_html(inv), encoding="utf-8", newline="\n")
    (out / "Integrated_Performance_Arm_Inventory.md").write_text(render_md(inv), encoding="utf-8", newline="\n")
    print(json.dumps({"arms": inv["arm_count"], "out": str(out)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
