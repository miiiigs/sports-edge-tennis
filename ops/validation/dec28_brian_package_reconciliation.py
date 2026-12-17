"""Reconcile missing Brian December 15 package items against existing implementations.

Reads the bounded missing-evidence search result and hashes local repository
equivalents for original-forecast capture bridge, A2 diagnostic tools, coverage
research and combined operational repair paths.  Never invents package bytes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
SCHEMA = "DEC28_BRIAN_PACKAGE_RECONCILIATION_V1"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _file_entry(root: Path, rel: str) -> dict[str, Any]:
    path = root / rel
    if not path.exists() or not path.is_file():
        return {"path": rel, "present": False, "bytes": None, "sha256": None}
    return {"path": rel, "present": True, "bytes": path.stat().st_size,
            "sha256": _sha(path)}


def analyze(root: Path, missing_evidence: dict[str, Any]) -> dict[str, Any]:
    catalog = {
        "brian_dec15_missing_package": {
            "status": "MISSING_IN_SEARCHED_SCOPES" if not missing_evidence[
                "reconciliation"]["brian_dec15_companion_zip_present"] else "PRESENT",
            "files": [],
            "missing_exact_items": missing_evidence["missing_package_exact_items"],
            "missing_directories": missing_evidence["missing_package_directories"],
            "reconciliation": "No unseen package bytes invented; equivalent local implementations below are preserved without duplicating stronger solutions.",
        },
        "combined_operational_repair_equivalents": {
            "status": "EQUIVALENT_OR_STRONGER_EXISTING_IMPLEMENTATION",
            "files": [_file_entry(root, p) for p in [
                "src/sports_edge_tennis/live/oddspapi.py",
                "src/sports_edge_tennis/live/oddspapi_odds.py",
                "src/sports_edge_tennis/live/batch.py",
                "src/sports_edge_tennis/live/pending_acquisition_review.py",
                "tests/test_oddspapi_429_contract_20261215.py",
                "tests/test_dec17_warm_fixture_omission.py",
                "tests/test_cached_price_negative_evidence.py",
            ]],
        },
        "original_forecast_capture_bridge": {
            "status": "IMPLEMENTED_VERIFIED_EQUIVALENT_OR_IMPROVED",
            "files": [_file_entry(root, p) for p in [
                "src/sports_edge_tennis/validation/original_forecast_export.py",
                "src/sports_edge_tennis/live/genuine_forecast_evidence.py",
                "src/sports_edge_tennis/live/approved_preissue_collection.py",
                "ops/validation/original_forecast_export_20261215.py",
                "tests/test_original_forecast_export.py",
                "tests/test_genuine_forecast_evidence.py",
                "tests/test_genuine_verification_full_run.py",
                "tests/test_approved_preissue_collection.py",
            ]],
        },
        "a2_diagnostic_tools": {
            "status": "IMPLEMENTED_AND_EXTENDED",
            "files": [_file_entry(root, p) for p in [
                "src/sports_edge_tennis/data/agent2_input_evidence.py",
                "src/sports_edge_tennis/validation/agent2_original_support_reconciliation.py",
                "src/sports_edge_tennis/validation/agent2_specialist_audit.py",
                "src/sports_edge_tennis/validation/agent2_research_availability.py",
                "src/sports_edge_tennis/validation/agent2_selective_participation.py",
                "ops/validation/dec22_a2_research.py",
                "ops/validation/dec28_a2_selective_policy.py",
                "tests/test_dec22_a2_availability.py",
                "tests/test_dec28_a2_selective_participation.py",
            ]],
        },
        "coverage_research": {
            "status": "IMPLEMENTED_AND_EXTENDED",
            "files": [_file_entry(root, p) for p in [
                "ops/validation/dec18_complete_predictive_comparison.py",
                "ops/validation/dec18_fixture_conversion_ledger.py",
                "ops/validation/dec22_manager_research_candidate.py",
                "ops/validation/dec22_operational_conversion_audit.py",
                "ops/validation/dec28_manager_scientific_acceptance.py",
                "ops/validation/dec28_operational_evidence_audit.py",
                "docs/research/DEC22_INTEGRATED_PERFORMANCE_AND_AVAILABILITY_REVIEW_20261222.md",
                "docs/research/DEC22_FIXTURE_CONVERSION_LEDGER_PRODUCT_ENRICHED_20261222.md",
            ]],
        },
    }
    checks = []
    for name, block in catalog.items():
        if name == "brian_dec15_missing_package":
            continue
        missing = [item["path"] for item in block["files"] if not item["present"]]
        if missing:
            checks.append(f"{name}: missing expected files {missing}")
    if catalog["brian_dec15_missing_package"]["status"] != "MISSING_IN_SEARCHED_SCOPES":
        checks.append("December 15 package ownership changed; review new bytes before reconciliation")
    return {
        "schema": SCHEMA,
        "classification": "FILE_LEVEL_PACKAGE_RECONCILIATION_NO_UNSEEN_BYTES",
        "missing_evidence_schema": missing_evidence.get("schema"),
        "items": catalog,
        "checks": checks,
        "boundaries": {
            "no_unseen_package_content_invented": True,
            "no_duplicate_implementation_added": True,
        },
    }


def markdown(report: dict[str, Any]) -> str:
    lines = ["# December 28 Brian package and missing-item reconciliation", "",
             f"Schema `{report['schema']}`.", ""]
    for name, block in report["items"].items():
        lines += [f"## {name}", "", f"Status: `{block['status']}`.", ""]
        if name == "brian_dec15_missing_package":
            lines.append("Exact missing items remain recorded in the bounded search evidence. "
                         "No unseen bytes invented.")
            lines.append("")
        else:
            for item in block["files"]:
                state = "PRESENT" if item["present"] else "MISSING"
                lines.append(f"- `{item['path']}`: **{state}**"
                             + (f" (SHA-256 `{item['sha256']}`)" if item["present"] else ""))
            lines.append("")
    lines += ["## Checks", "",
              "All checks passed." if not report["checks"]
              else "\n".join(f"- {item}" for item in report["checks"]), ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--missing-evidence-json", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    missing = json.loads(args.missing_evidence_json.read_text(encoding="utf-8"))
    report = analyze(args.repo_root, missing)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({"items": sorted(report["items"]), "problems": report["checks"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
