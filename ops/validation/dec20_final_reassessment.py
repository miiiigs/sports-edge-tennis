"""Automated final reassessment checks for the December 20 final handover.

Verifies the updated 30-requirement matrix, original-eight reconciliation,
January plan topic coverage, unactivated prospective protocol, arm inventory
input evidence and final bounded materials search outcomes. No network/DB.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dec20_build_requirement_matrix as matrix  # noqa: E402
import dec20_original_eight_reconciliation as eight  # noqa: E402


REQUIRED_PLAN_TOPICS = [
    "ingestion", "draw", "player identity", "bookmaker acquisition", "cutoff",
    "Model Picks", "delivery", "settlement", "reporting", "monitoring",
    "incident", "rollback", "supplier", "prospective",
]
ALLOWED_CLASSES = {
    "VERIFIED COMPLETE", "RESEARCH COMPLETE — NOT PROMOTED",
    "IMPLEMENTED — ACCEPTANCE PENDING", "BLOCKED BY EXTERNAL AUTHORIZATION",
    "BLOCKED BY MISSING SOURCE EVIDENCE", "FAILED ACCEPTANCE",
}


def run(repo: Path, commit: str, tree: str) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    def check(name: str, ok: bool, detail: Any = None) -> None:
        checks.append({"name": name, "passed": bool(ok), "detail": detail})

    matrix_rows = matrix.rows(commit, tree)
    before = {c: sum(1 for r in matrix_rows if r["previous_classification"] == c) for c in sorted({r["previous_classification"] for r in matrix_rows})}
    after = {c: sum(1 for r in matrix_rows if r["classification"] == c) for c in sorted({r["classification"] for r in matrix_rows})}
    closed = [r["id"] for r in matrix_rows if r["previous_classification"] != r["classification"]]
    check("matrix_30_rows", len(matrix_rows) == 30, len(matrix_rows))
    check("matrix_allowed_classifications", all(r["classification"] in ALLOWED_CLASSES for r in matrix_rows), sorted({r["classification"] for r in matrix_rows}))
    check("matrix_before_counts", before == {"BLOCKED BY EXTERNAL AUTHORIZATION": 6, "BLOCKED BY MISSING SOURCE EVIDENCE": 8, "IMPLEMENTED — ACCEPTANCE PENDING": 4, "RESEARCH COMPLETE — NOT PROMOTED": 4, "VERIFIED COMPLETE": 8}, before)
    check("matrix_after_counts", after == {"BLOCKED BY EXTERNAL AUTHORIZATION": 6, "BLOCKED BY MISSING SOURCE EVIDENCE": 8, "IMPLEMENTED — ACCEPTANCE PENDING": 1, "RESEARCH COMPLETE — NOT PROMOTED": 4, "VERIFIED COMPLETE": 11}, after)
    check("matrix_closed_during_remediation", closed == ["P09", "AO-2027-OPERATING-PLAN", "JAN-4-PROSPECTIVE-PROTOCOL"], closed)
    check("matrix_no_failed_acceptance", not any(r["classification"] == "FAILED ACCEPTANCE" for r in matrix_rows))

    eights = eight.rows(commit, tree)
    check("original_eight_rows", [r["id"] for r in eights] == list("ABCDEFGH"), len(eights))
    check("original_eight_allowed_classes", all(r["classification"] in ALLOWED_CLASSES for r in eights), sorted({r["classification"] for r in eights}))
    check("original_eight_required_fields", all(all(r.get(k) for k in ("original_requirement", "original_date", "implementation", "supporting_research", "source_files", "tests", "operational_evidence", "archive_locations", "remaining_limitations", "classification")) for r in eights))

    plan_path = repo / "docs/operations/DEC20_JANUARY_2027_OPERATING_PLAN_20261220.md"
    plan = plan_path.read_text(encoding="utf-8").lower() if plan_path.exists() else ""
    missing_topics = [term for term in REQUIRED_PLAN_TOPICS if term.lower() not in plan]
    check("january_plan_exists_and_covers_all_topics", plan_path.exists() and not missing_topics, missing_topics)
    check("january_plan_synthetic_vs_genuine_separation",
          "synthetic" in plan and "genuine" in plan and "external" in plan
          and "blocked by external authorization" in plan and "claimed as live" in plan)

    protocol_path = repo / "docs/research/evidence/dec28_manager_prospective_protocol_20261228.json"
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    check("prospective_protocol_prepared_unactivated",
          protocol.get("status") == "PREPARED_NOT_ACTIVATED"
          and protocol.get("activated") is False
          and protocol.get("activation_eligible") is False
          and protocol.get("freeze_boundary_utc") == "2027-01-04T00:00:00Z"
          and protocol.get("external_attestation") is None,
          {k: protocol.get(k) for k in ("status", "activated", "activation_eligible", "freeze_boundary_utc", "external_attestation")})

    search_path = repo / "docs/operations/evidence/dec20_final_materials_search_20261220.json"
    search = json.loads(search_path.read_text(encoding="utf-8"))
    rec = search["reconciliation"]
    check("final_search_zero_missing_exact_items",
          rec["complete_handover_zip_located"] is False
          and rec["combined_operational_repair_patch_located"] is False
          and rec["implementation_and_research_directory_located"] is False
          and rec["research_increment_zip_located"] is True
          and rec["archive_exact_member_hits"] == 0,
          rec)
    check("final_search_missing_historical_flags",
          rec["original_p06_request_or_price_bytes_located"] is False
          and rec["original_elo_hybrid_ratings_located"] is False
          and rec["original_time_bookmaker_probabilities_located"] is False
          and rec["copied_delivery_receipts_located"] is False
          and rec["p08_300_competitor_ledger_located"] is False)

    incident_path = repo / "docs/operations/evidence/dec20_runner_incident_evidence_20261220.json"
    incident = json.loads(incident_path.read_text(encoding="utf-8"))
    failed = incident["failed_attempts_since_last_success"]
    check("runner_incident_evidence_consistent",
          failed["observed_failed_hourly_deployments"] == 38
          and failed["failed_slate_requests"] == 114
          and incident["runtime_exit_reason"]["exit_code"] == 2
          and incident["conclusion"]["halt_preserved"] is True
          and incident["conclusion"]["production_mutated"] is False
          and incident["conclusion"]["recommended_remediation_status"] == "PREPARED_NOT_EXECUTED_REQUIRES_AUTHORIZATION",
          {"failed_deployments": failed["observed_failed_hourly_deployments"],
           "failed_slates": failed["failed_slate_requests"],
           "exit_code": incident["runtime_exit_reason"]["exit_code"]})
    return {
        "schema": "DEC20_FINAL_REASSESSMENT_V1",
        "classification": "AUTOMATED_FINAL_REQUIREMENT_AND_EVIDENCE_CHECKS",
        "candidate_commit": commit, "candidate_tree": tree,
        "passed": all(c["passed"] for c in checks),
        "checks": checks,
        "matrix_before_counts": before, "matrix_after_counts": after,
        "closed_during_final_remediation": closed,
        "original_eight_counts": {c: sum(1 for r in eights if r["classification"] == c) for c in sorted({r["classification"] for r in eights})},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo-root", type=Path, required=True)
    ap.add_argument("--candidate-commit", required=True)
    ap.add_argument("--candidate-tree", required=True)
    ap.add_argument("--out-json", type=Path, required=True)
    args = ap.parse_args(argv)
    report = run(args.repo_root.resolve(), args.candidate_commit, args.candidate_tree)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"passed": report["passed"], "failed_checks": [c["name"] for c in report["checks"] if not c["passed"]],
                      "before": report["matrix_before_counts"], "after": report["matrix_after_counts"],
                      "closed": report["closed_during_final_remediation"]}, indent=2))
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
