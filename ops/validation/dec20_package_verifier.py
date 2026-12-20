"""Independent verifier for the December 20 Brian technical handover ZIP.

The checks use the Python standard library only and operate on an extracted
directory.  They verify the SHA-256 manifest, offline HTML links, structured
file parsing, PDF structure, wheel integrity, required archive contents,
evidence classification coverage and common secret patterns.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import unquote

SCHEMA = "DEC20_PACKAGE_ACCEPTANCE_REPORT_V1"
REQUIRED_TOP_LEVEL = [
    "START_HERE.html",
    "00_Executive_Summary",
    "01_Brian_Requirements_and_Closure",
    "02_Integrated_Predictive_Performance",
    "03_Manager_Frozen_Research",
    "04_A2_A3_Research",
    "05_Fixture_and_Bookmaker_Conversion",
    "06_Commercial_Evaluation",
    "07_Operational_Acceptance",
    "08_Australian_Open_Readiness",
    "09_Source_Code_and_Patches",
    "10_Test_Results_and_CI",
    "11_Reproduction_Instructions",
    "12_Remaining_External_Dependencies",
    "SHA256_MANIFEST.txt",
]
REQUIRED_FILES = [
    "START_HERE.html",
    "SHA256_MANIFEST.txt",
    "00_Executive_Summary/Executive_Progress_Report.pdf",
    "00_Executive_Summary/Detailed_Technical_Evidence_Report.pdf",
    "01_Brian_Requirements_and_Closure/Requirements_Traceability_Matrix.json",
    "01_Brian_Requirements_and_Closure/Requirements_Traceability_Matrix.csv",
    "01_Brian_Requirements_and_Closure/Requirements_Traceability_Matrix.html",
    "01_Brian_Requirements_and_Closure/Original_Eight_Requirements_Reconciliation.json",
    "01_Brian_Requirements_and_Closure/Original_Eight_Requirements_Reconciliation.html",
    "01_Brian_Requirements_and_Closure/Original_Eight_Requirements_Reconciliation.pdf",
    "01_Brian_Requirements_and_Closure/Requirements_Closure_Before_After_20261220.json",
    "01_Brian_Requirements_and_Closure/Requirements_Closure_Before_After_20261220.csv",
    "01_Brian_Requirements_and_Closure/Requirements_Closure_Before_After_20261220.html",
    "01_Brian_Requirements_and_Closure/dec20_final_materials_search_20261220.json",
    "01_Brian_Requirements_and_Closure/dec20_final_reassessment_20261220.json",
    "02_Integrated_Predictive_Performance/p06_integrated_comparison_fixtures.csv",
    "02_Integrated_Predictive_Performance/dec18_complete_predictive_comparison_20261218.json",
    "02_Integrated_Predictive_Performance/Integrated_Performance_Arm_Inventory.json",
    "02_Integrated_Predictive_Performance/Integrated_Performance_Arm_Inventory.pdf",
    "03_Manager_Frozen_Research/dec28_manager_frozen_manifest_20261228.json",
    "03_Manager_Frozen_Research/dec28_manager_scientific_acceptance_20261228.json",
    "04_A2_A3_Research/a2_retrospective_variants_fixtures.csv",
    "04_A2_A3_Research/a3_conditional_shadow_fixtures.csv",
    "04_A2_A3_Research/dec28_a2_selective_policy_20261228.json",
    "04_A2_A3_Research/dec28_a3_conditional_and_denominator_20261228.json",
    "05_Fixture_and_Bookmaker_Conversion/operational_fixture_ledger.csv",
    "05_Fixture_and_Bookmaker_Conversion/p06_fixture_ledger.csv",
    "05_Fixture_and_Bookmaker_Conversion/dec28_operational_evidence_audit_20261228.json",
    "06_Commercial_Evaluation/dec28_commercial_evaluation_20261228.json",
    "07_Operational_Acceptance/private_operational_journey.json",
    "07_Operational_Acceptance/automated_acquisition_rehearsal.json",
    "07_Operational_Acceptance/failure_scenario_matrix.json",
    "07_Operational_Acceptance/runner_incident_evidence_20261220.json",
    "07_Operational_Acceptance/Runner_Incident_Root_Cause_Report.pdf",
    "07_Operational_Acceptance/Runner_Remediation_and_Rollback_Procedure.pdf",
    "08_Australian_Open_Readiness/dec28_ao_operational_readiness_20261228.json",
    "08_Australian_Open_Readiness/January_2027_Operating_Plan.md",
    "09_Source_Code_and_Patches/SOURCE_COMMIT.txt",
    "09_Source_Code_and_Patches/sports_edge_tennis-0.1.0-py3-none-any.whl",
    "10_Test_Results_and_CI/dec20-full-postgresql-junit.xml",
    "10_Test_Results_and_CI/dec20-isolated-scram-junit.xml",
    "11_Reproduction_Instructions/reproduce_offline.py",
    "12_Remaining_External_Dependencies/Remaining_External_Dependencies.json",
]
SECRET_PATTERNS = {
    "github_token": re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    "private_key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "dsn_with_password": re.compile(rb"(?:postgres(?:ql)?|postgis)://[^\s:'\"<>]+:[^\s@'\"<>]+@"),
    "bearer_token": re.compile(rb"\bBearer\s+[A-Za-z0-9._-]{20,}"),
    "sk_token": re.compile(rb"\bsk-[A-Za-z0-9]{20,}\b"),
    "aws_key": re.compile(rb"\bAKIA[0-9A-Z]{16}\b"),
}
BENIGN_DSN_PLACEHOLDERS = (
    b"postgres:postgres@127.0.0.1",
    b"postgres:postgres@localhost",
    b"postgres:only-disposable-ci@127.0.0.1",
    b"postgres:dec28-disposable@localhost",
    b"postgres:dec28-disposable@127.0.0.1",
    b"postgres:dec18-disposable@",
    b"postgres:dec20-disposable@",
    b"postgres:dec22-disposable@",
    b"postgres:dec28-disposable@",
    b"postgres:only-disposable-ci@",
    b"postgresql://postgres@127.0.0.1",
    b"postgres:test@127.0.0.1",
    b"postgres:postgres@",
    b"admin:***@",
    b"tennis_dev:$pw@",
    b"{}:{}@",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(path: Path) -> tuple[dict[str, str], list[str]]:
    errors: list[str] = []
    entries: dict[str, str] = {}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        match = re.match(r"^([0-9a-f]{64})  (.+)$", line)
        if not match:
            errors.append(f"manifest line {lineno}: invalid format")
            continue
        digest, rel = match.groups()
        rel = rel.replace("\\", "/")
        if rel.startswith("/") or ".." in Path(rel).parts or ":" in rel:
            errors.append(f"manifest line {lineno}: unsafe path {rel}")
            continue
        if rel in entries:
            errors.append(f"manifest line {lineno}: duplicate path {rel}")
        entries[rel] = digest
    return entries, errors


def verify_manifest(root: Path) -> dict[str, Any]:
    manifest_path = root / "SHA256_MANIFEST.txt"
    if not manifest_path.exists():
        return {"passed": False, "errors": ["SHA256_MANIFEST.txt missing"],
                "entries": 0, "verified": 0}
    entries, errors = load_manifest(manifest_path)
    missing = []
    mismatched = []
    for rel, expected in entries.items():
        path = root / rel
        if not path.is_file():
            missing.append(rel)
            continue
        actual = sha256_file(path)
        if actual != expected:
            mismatched.append({"path": rel, "expected": expected, "actual": actual})
    actual_files = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.name != "SHA256_MANIFEST.txt"
    }
    unexpected = sorted(actual_files - set(entries))
    result = {
        "passed": not (errors or missing or mismatched or unexpected),
        "entries": len(entries),
        "verified": len(entries) - len(missing) - len(mismatched),
        "errors": errors,
        "missing": missing,
        "mismatched": mismatched,
        "unexpected": unexpected,
    }
    return result


def check_html_links(root: Path) -> dict[str, Any]:
    html_files = sorted(root.rglob("*.html"))
    total = 0
    broken = []
    skipped_application_templates = 0
    for html in html_files:
        rel_html = html.relative_to(root).as_posix()
        # Source-repository HTML templates are application Jinja templates with
        # runtime routes (e.g. /today, {{ ... }}), not offline handover pages.
        if rel_html.startswith("09_Source_Code_and_Patches/source_repository/"):
            skipped_application_templates += 1
            continue
        text = html.read_text(encoding="utf-8", errors="replace")
        for href in re.findall(r"""(?:href|src)\s*=\s*["']([^"']+)["']""", text, flags=re.I):
            value = href.strip()
            if not value or value.startswith(("#", "http://", "https://", "mailto:",
                                              "javascript:", "data:", "tel:")):
                continue
            target_part = value.split("#", 1)[0].split("?", 1)[0]
            if not target_part:
                continue
            total += 1
            candidate = (html.parent / unquote(target_part)).resolve()
            try:
                candidate.relative_to(root.resolve())
            except ValueError:
                broken.append({"html": html.relative_to(root).as_posix(),
                               "href": value, "reason": "path escapes archive"})
                continue
            if not candidate.exists():
                broken.append({"html": html.relative_to(root).as_posix(),
                               "href": value, "reason": "target missing"})
    return {"passed": not broken, "html_files": len(html_files),
            "skipped_application_templates": skipped_application_templates,
            "links_checked": total, "broken": broken}


def parse_structured_files(root: Path) -> dict[str, Any]:
    counts = {"json": 0, "jsonl": 0, "csv": 0, "xml": 0}
    errors = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        rel = path.relative_to(root).as_posix()
        try:
            if suffix == ".json":
                json.loads(path.read_text(encoding="utf-8-sig"))
                counts["json"] += 1
            elif suffix == ".jsonl":
                lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
                for line in lines:
                    json.loads(line)
                counts["jsonl"] += 1
            elif suffix == ".csv":
                with path.open(encoding="utf-8-sig", newline="") as handle:
                    rows = list(csv.reader(handle))
                if not rows:
                    errors.append(f"{rel}: empty CSV")
                else:
                    width = len(rows[0])
                    if width == 0:
                        errors.append(f"{rel}: empty CSV header")
                    for idx, row in enumerate(rows[1:], 2):
                        if len(row) != width:
                            errors.append(f"{rel}: row {idx} width {len(row)} != {width}")
                            break
                counts["csv"] += 1
            elif suffix == ".xml":
                ET.parse(path)
                counts["xml"] += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{rel}: {type(exc).__name__}: {exc}")
    return {"passed": not errors, "counts": counts, "errors": errors}


def verify_pdfs(root: Path) -> dict[str, Any]:
    pdfs = sorted(root.rglob("*.pdf"))
    errors = []
    details = []
    for path in pdfs:
        rel = path.relative_to(root).as_posix()
        data = path.read_bytes()
        pages = len(re.findall(rb"/Type\s*/Page\b", data))
        ok = (data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:]
              and b"startxref" in data and pages > 0 and len(data) > 1000)
        details.append({"path": rel, "bytes": len(data), "pages": pages, "ok": ok})
        if not ok:
            errors.append(f"{rel}: invalid or incomplete PDF")
    return {"passed": not errors and len(pdfs) > 0, "pdf_files": len(pdfs),
            "details": details, "errors": errors}


def verify_wheels(root: Path) -> dict[str, Any]:
    wheels = sorted(root.rglob("*.whl"))
    errors = []
    details = []
    required_members = {
        "sports_edge_tennis/dashboard/static/dashboard.css",
        "sports_edge_tennis/dashboard/static/dashboard.js",
        "sports_edge_tennis/dashboard/templates/base.html",
        "sports_edge_tennis/validation/manager_acceptance.py",
        "sports_edge_tennis/validation/manager_prospective_protocol.py",
        "sports_edge_tennis/validation/agent2_selective_participation.py",
        "sports_edge_tennis/validation/agent3_conditional_policy.py",
        "sports_edge_tennis/validation/operational_evidence.py",
        "sports_edge_tennis/validation/commercial_evaluation.py",
        "sports_edge_tennis/validation/hosted_release_acceptance.py",
        "sports_edge_tennis/live/forward_acceptance_preflight.py",
    }
    for wheel in wheels:
        rel = wheel.relative_to(root).as_posix()
        digest = sha256_file(wheel)
        try:
            with zipfile.ZipFile(wheel) as archive:
                bad = archive.testzip()
                names = set(archive.namelist())
                missing = sorted(required_members - names)
                ok = bad is None and not missing
                if not ok:
                    errors.append(f"{rel}: bad_member={bad} missing={missing}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            missing = sorted(required_members)
            errors.append(f"{rel}: {type(exc).__name__}: {exc}")
        details.append({"path": rel, "sha256": digest, "bytes": wheel.stat().st_size,
                        "ok": ok})
    return {"passed": bool(wheels) and not errors, "wheels": details, "errors": errors}


def check_required_files(root: Path, required: list[str] | None = None) -> dict[str, Any]:
    custom = required is not None
    required = required or REQUIRED_FILES
    top_level = REQUIRED_TOP_LEVEL if not custom else ["START_HERE.html", "SHA256_MANIFEST.txt"]
    missing = [rel for rel in required if not (root / rel).is_file()]
    missing_top = [rel for rel in top_level if not (root / rel).exists()]
    return {"passed": not missing and not missing_top, "required_files": len(required),
            "missing_files": missing, "missing_top_level": missing_top}


def scan_secrets(root: Path) -> dict[str, Any]:
    hits = []
    benign = 0
    nested_archives_scanned = 0

    def scan_bytes(rel: str, data: bytes) -> None:
        nonlocal benign
        for name, pattern in SECRET_PATTERNS.items():
            for match in pattern.finditer(data):
                snippet = match.group(0)
                if name == "dsn_with_password" and any(
                        placeholder in snippet for placeholder in BENIGN_DSN_PLACEHOLDERS):
                    benign += 1
                    continue
                hits.append({"path": rel, "pattern": name,
                             "match_prefix": snippet[:12].decode("utf-8", "replace") + "..."})

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        rel = path.relative_to(root).as_posix()
        if suffix == ".zip":
            try:
                with zipfile.ZipFile(path) as nested:
                    nested_archives_scanned += 1
                    for member in nested.infolist():
                        if member.is_dir() or member.file_size > 20 * 1024 * 1024:
                            continue
                        if Path(member.filename).suffix.lower() in {
                                ".whl", ".pdf", ".png", ".jpg", ".zip"}:
                            continue
                        try:
                            scan_bytes(f"{rel}!{member.filename}", nested.read(member))
                        except Exception:  # noqa: BLE001
                            continue
            except Exception:  # noqa: BLE001
                hits.append({"path": rel, "pattern": "unreadable_nested_zip",
                             "match_prefix": "zip archive could not be inspected..."})
            continue
        if suffix in {".whl", ".pdf", ".png", ".jpg"}:
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        scan_bytes(rel, data)
    return {"passed": not hits, "hits": hits,
            "nested_archives_scanned": nested_archives_scanned,
            "benign_disposable_ci_placeholders": benign}


def verify_classification_index(root: Path) -> dict[str, Any]:
    index_path = root / "EVIDENCE_CLASSIFICATION_INDEX.json"
    if not index_path.exists():
        return {"passed": False, "errors": ["EVIDENCE_CLASSIFICATION_INDEX.json missing"]}
    index = json.loads(index_path.read_text(encoding="utf-8"))
    errors = []
    checked = 0
    classifications = set()
    for entry in index.get("files", []):
        rel = entry.get("path")
        classification = entry.get("classification")
        if not rel or not classification:
            errors.append("classification entry missing path/classification")
            continue
        if not (root / rel).exists():
            errors.append(f"classified path missing: {rel}")
        classifications.add(classification)
        checked += 1
    return {"passed": not errors, "entries": checked, "classifications": sorted(classifications),
            "errors": errors}


def verify_extracted(root: Path, *, required_files: list[str] | None = None) -> dict[str, Any]:
    manifest = verify_manifest(root)
    links = check_html_links(root)
    structured = parse_structured_files(root)
    pdfs = verify_pdfs(root)
    wheels = verify_wheels(root)
    required = check_required_files(root, required_files)
    secrets = scan_secrets(root)
    classification = verify_classification_index(root)
    sections = {
        "manifest": manifest, "html_links": links, "structured_files": structured,
        "pdfs": pdfs, "wheels": wheels, "required_files": required,
        "secret_scan": secrets, "evidence_classification": classification,
    }
    passed = all(section.get("passed") for section in sections.values())
    return {
        "schema": SCHEMA,
        "classification": "INDEPENDENT_ARCHIVE_ACCEPTANCE_VERIFICATION",
        "root": str(root),
        "passed": passed,
        "sections": sections,
        "errors": {name: section.get("errors") for name, section in sections.items()
                   if not section.get("passed")},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extracted-dir", type=Path, required=True)
    parser.add_argument("--report-json", type=Path, required=True)
    parser.add_argument("--required-list-json", type=Path, default=None)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    required = None
    if args.required_list_json:
        required = json.loads(args.required_list_json.read_text(encoding="utf-8"))
    report = verify_extracted(args.extracted_dir, required_files=required)
    args.report_json.parent.mkdir(parents=True, exist_ok=True)
    args.report_json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                encoding="utf-8", newline="\n")
    print(json.dumps({"passed": report["passed"],
                      "sections": {k: v.get("passed") for k, v in report["sections"].items()},
                      "errors": report["errors"]}, indent=2))
    if args.check and not report["passed"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
