"""Final remediation reassessment tests (offline, matrix/evidence/incident)."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/validation"))

import dec20_final_reassessment as reassessment  # noqa: E402
import dec20_integrated_arm_inventory as inventory  # noqa: E402


def test_final_reassessment_passes_and_closes_only_three_requirements():
    report = reassessment.run(ROOT, "a" * 40, "b" * 40)
    assert report["passed"] is True, [c for c in report["checks"] if not c["passed"]]
    assert report["closed_during_final_remediation"] == [
        "P09", "AO-2027-OPERATING-PLAN", "JAN-4-PROSPECTIVE-PROTOCOL"]
    assert report["matrix_after_counts"]["VERIFIED COMPLETE"] == 11
    assert report["matrix_after_counts"]["IMPLEMENTED — ACCEPTANCE PENDING"] == 1
    assert report["original_eight_counts"]["BLOCKED BY EXTERNAL AUTHORIZATION"] == 2
    assert report["original_eight_counts"]["RESEARCH COMPLETE — NOT PROMOTED"] == 3


def test_integrated_arm_inventory_covers_requested_arms_and_unavailable_reasons(tmp_path):
    package = tmp_path / "package"
    mappings = {
        "02_Integrated_Predictive_Performance/dec18_complete_predictive_comparison_20261218.json": "docs/research/evidence/dec18_complete_predictive_comparison_20261218.json",
        "03_Manager_Frozen_Research/dec28_manager_scientific_acceptance_20261228.json": "docs/research/evidence/dec28_manager_scientific_acceptance_20261228.json",
        "04_A2_A3_Research/dec28_a2_selective_policy_20261228.json": "docs/research/evidence/dec28_a2_selective_policy_20261228.json",
        "04_A2_A3_Research/dec28_a3_conditional_and_denominator_20261228.json": "docs/research/evidence/dec28_a3_conditional_and_denominator_20261228.json",
        "05_Fixture_and_Bookmaker_Conversion/dec28_operational_evidence_audit_20261228.json": "docs/research/evidence/dec28_operational_evidence_audit_20261228.json",
        "06_Commercial_Evaluation/dec28_commercial_evaluation_20261228.json": "docs/research/evidence/dec28_commercial_evaluation_20261228.json",
    }
    for dest, src in mappings.items():
        target = package / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / src, target)
    inv = inventory.build(package)
    ids = {a["id"] for a in inv["arms"]}
    for expected in (
        "native_v1_replay", "original_a1_surface_elo", "fixed_a1_threshold",
        "a2_hierarchical_markov", "agent3_intransitivity", "fixed_raw_fallback",
        "actual_manager_v1", "frozen_research_manager_candidate",
        "manager_plus_selective_a2", "final_model_picks", "elo_comparator",
        "hybrid_comparator", "bookmaker_probability_comparator",
    ):
        assert expected in ids
    by_id = {a["id"]: a for a in inv["arms"]}
    assert by_id["actual_manager_v1"]["correct"] == 82
    assert by_id["actual_manager_v1"]["graded_completed"] == 128
    assert by_id["fixed_a1_threshold"]["correct"] == 201
    assert by_id["frozen_research_manager_candidate"]["correct"] == 193
    assert by_id["frozen_research_manager_candidate"]["graded_completed"] == 257
    assert by_id["manager_plus_selective_a2"]["selected"] == 271
    assert by_id["manager_plus_selective_a2"]["correct"] == 192
    assert by_id["final_model_picks"]["status"] == "UNAVAILABLE_MISSING_EXECUTABLE_PRICE_EVIDENCE"
    assert by_id["hybrid_comparator"]["status"] == "AVAILABLE_ONLY_ON_DISTINCT_PRIOR_POPULATION"
    assert inv["operational_out_of_time_cohort"]["candidate"]["candidate_correct"] == 27
    assert inv["operational_out_of_time_cohort"]["candidate"]["candidate_graded"] == 34


def test_runner_incident_report_renders_with_exact_candidate_placeholders(tmp_path):
    script = ROOT / "ops/validation/dec20_runner_incident_report.py"
    result = subprocess.run([
        sys.executable, str(script),
        "--evidence-json", str(ROOT / "docs/operations/evidence/dec20_runner_incident_evidence_20261220.json"),
        "--root-cause-md", str(ROOT / "docs/operations/DEC20_RUNNER_INCIDENT_ROOT_CAUSE_AND_REMEDIATION_20261220.md"),
        "--remediation-md", str(ROOT / "docs/operations/DEC20_RUNNER_REMEDIATION_AND_ROLLBACK_PROCEDURE_20261220.md"),
        "--candidate-commit", "a" * 40, "--candidate-tree", "b" * 40,
        "--out-dir", str(tmp_path),
    ], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["failed_slates"] == 114
    root_html = (tmp_path / "Runner_Incident_Root_Cause_Report.html").read_text(encoding="utf-8")
    rem_html = (tmp_path / "Runner_Remediation_and_Rollback_Procedure.html").read_text(encoding="utf-8")
    assert "PROVIDER_ERROR" in root_html and "114 failed slate requests" in root_html
    assert "a" * 40 in rem_html and "b" * 40 in rem_html and "ff810f04d725fe7c98ddf246c6e847ad29778d84" in rem_html
    assert "__CANDIDATE_COMMIT__" not in rem_html
