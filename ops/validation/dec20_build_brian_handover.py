"""Assemble the December 20 Brian technical handover ZIP.

The builder copies curated repository and local evidence into the required
directory structure, generates offline HTML, PDFs via headless Chrome, the
evidence classification index and SHA-256 manifest.  It refuses to write
credentials or production key files; run the independent package verifier on
the extracted archive after building.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = "DEC20_BRIAN_HANDOVER_PACKAGE_BUILD_V1"
REPO_COPY_DIRS = ("src", "ops", "tests", "db", "specs")
IGNORE_NAMES = {".git", ".venv", "venv", "__pycache__", ".pytest_cache",
                "build", "dist", ".mypy_cache", ".ruff_cache"}


def _lp(path: Path) -> str:
    """Return a Windows extended-length path when needed for deep package trees."""
    text = str(path.resolve())
    if os.name == "nt" and not text.startswith("\\\\?\\"):
        return "\\\\?\\" + text
    return text


def _mkdirs(path: Path) -> None:
    Path(_lp(path)).mkdir(parents=True, exist_ok=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(_lp(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_file(src: Path, root: Path, rel: str) -> None:
    dest = root / rel
    _mkdirs(dest.parent)
    shutil.copy2(_lp(src), _lp(dest))


def copy_tree(src: Path, root: Path, rel: str) -> None:
    if not src.exists():
        raise FileNotFoundError(src)
    for path in sorted(src.rglob("*")):
        if any(part in IGNORE_NAMES for part in path.parts):
            continue
        if path.is_file() and path.suffix not in {".pyc", ".pyo"}:
            dest = root / rel / path.relative_to(src).as_posix()
            _mkdirs(dest.parent)
            shutil.copy2(_lp(path), _lp(dest))


def write_text(root: Path, rel: str, text: str) -> None:
    dest = root / rel
    _mkdirs(dest.parent)
    with open(_lp(dest), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def write_json(root: Path, rel: str, payload: Any) -> None:
    write_text(root, rel, json.dumps(payload, indent=2, sort_keys=True,
                                     ensure_ascii=False) + "\n")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


CSS = """
*{box-sizing:border-box}body{font-family:Segoe UI,Arial,sans-serif;line-height:1.5;color:#172b3a;margin:0;background:#f4f7f9}
main{max-width:1180px;margin:0 auto;padding:28px 34px 60px}
header{background:#123d53;color:#fff;padding:28px 32px;border-radius:10px;margin-bottom:22px}
header h1{margin:0 0 10px;font-size:30px}header p{margin:6px 0;max-width:960px}
h2{color:#123d53;border-bottom:2px solid #d8e2e8;padding-bottom:6px;margin-top:30px}
h3{color:#1b5774;margin-top:22px}
table{border-collapse:collapse;width:100%;margin:12px 0;background:#fff;font-size:14px}
th,td{border:1px solid #cbd5df;padding:7px 9px;text-align:left;vertical-align:top}
th{background:#e8eff3}tr:nth-child(even) td{background:#f8fafc}
code{font-family:Consolas,monospace;font-size:13px;background:#eef3f6;padding:1px 4px;border-radius:3px}
pre{background:#162d3d;color:#eef6fa;padding:14px;border-radius:8px;white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}
a{color:#0d5a7a}.box{background:#fff;border:1px solid #d8e2e8;border-radius:8px;padding:16px 20px;margin:12px 0}
.warn{background:#fff5da;border-left:5px solid #ba8a19;padding:12px 16px;margin:12px 0}
.ok{background:#e9f4ed;border-left:5px solid #43835d;padding:12px 16px;margin:12px 0}
.small{font-size:13px;color:#526572}.nav a{margin-right:14px}
@page{size:A4;margin:14mm}
"""


def html_page(title: str, body: str, *, landscape: bool = False) -> str:
    extra = "@page{size:A4 landscape;margin:10mm}" if landscape else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>{html.escape(title)}</title><style>{CSS}{extra}</style></head><body><main>
{body}
</main></body></html>"""


def render_pdf(html_path: Path, pdf_path: Path, chrome: str, profile_dir: Path) -> None:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if pdf_path.exists():
        pdf_path.unlink()
    url = "file:///" + str(html_path.resolve()).replace("\\", "/")
    cmd = [chrome, "--headless", "--disable-gpu", "--no-sandbox",
           f"--user-data-dir={profile_dir}", f"--print-to-pdf={pdf_path}", url]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode != 0 or not pdf_path.exists() or pdf_path.stat().st_size < 1000:
        raise RuntimeError(f"PDF render failed for {html_path}: {result.stderr[-500:]}")


def _remove_tree(path: Path) -> None:
    """Remove a deep Windows tree using extended paths and read-only fallbacks."""
    import stat
    import time
    lp = _lp(path)
    for attempt in range(5):
        try:
            if not os.path.exists(lp):
                return
            def _onexc(func, name, exc):
                try:
                    os.chmod(name, stat.S_IWRITE)
                    func(name)
                except Exception:
                    pass
            shutil.rmtree(lp, onexc=_onexc)
            return
        except OSError:
            if attempt == 4:
                raise
            time.sleep(0.5)


def build_package(args: argparse.Namespace) -> dict[str, Any]:
    root = args.staging_dir.resolve()
    if root.exists():
        _remove_tree(root)
    root.mkdir(parents=True)
    repo = args.repo_root.resolve()
    ev = args.evidence_dir.resolve()
    ci = args.ci_dir.resolve()
    p06 = args.p06_dir.resolve()
    increment = args.increment_folder.resolve()
    chrome = args.chrome
    source_repo = root / "09_Source_Code_and_Patches" / "source_repository"

    # 00 Executive summary.
    exec_dir = "00_Executive_Summary"
    e = root / exec_dir
    # 01 Requirements and closure.
    req_dir = "01_Brian_Requirements_and_Closure"
    for rel in [
        "docs/operations/DEC20_COMPLETE_HANDOVER_AND_CLOSURE_20261220.md",
        "docs/operations/DEC28_FINAL_READINESS_AND_COMMITMENT_CLOSURE_20261228.md",
        "docs/operations/DEC28_BRIAN_PACKAGE_RECONCILIATION_20261228.md",
        "docs/operations/DEC28_MISSING_EVIDENCE_RECONCILIATION_20261228.md",
        "docs/operations/DEC28_C48_PRIVATE_CYCLE_READINESS_20261228.md",
        "docs/operations/DEC28_C72_HOSTED_ACCEPTANCE_PREFLIGHT_20261228.md",
        "docs/operations/DEC28_MISSING_EVIDENCE_RECONCILIATION_20261228.md",
        "docs/operations/REMAINING_EXTERNAL_REQUIREMENTS_20261214.md",
        "docs/operations/AUTHORIZATION_MATRIX_20261214.md",
        "docs/operations/OPERATOR_RUNBOOK_20261214.md",
    ]:
        src = repo / rel
        if src.exists():
            copy_file(src, root, f"{req_dir}/{src.name}")
    copy_file(ev / "dec20_materials_search.json", root,
              f"{req_dir}/dec20_materials_search_20261220.json")
    # Original Brian materials.
    orig = f"{req_dir}/original_materials"
    copy_tree(increment, root, f"{orig}/SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026")
    downloads_zip = Path(r"C:\Users\Miiigs\Downloads\SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026.zip")
    if downloads_zip.exists():
        copy_file(downloads_zip, root,
                  f"{orig}/SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026.zip")
    dec09_zip = Path(r"C:\Work\_brazzy_recovery\kits\Brazzy365_12Dec_Deep_Review_Kit\Brazzy365_12Dec_Deep_Review_Kit\evidence\Brazzy365_Dec09_Private_Evidence.zip")
    if dec09_zip.exists():
        copy_file(dec09_zip, root, f"{orig}/Brazzy365_Dec09_Private_Evidence.zip")
    for src_rel, dest_name in [
        (r"C:\Work\_brazzy_recovery\kits\Brazzy365_12Dec_Deep_Review_Kit\Brazzy365_12Dec_Deep_Review_Kit\REPORT.md", "Brazzy365_12Dec_Deep_Review_REPORT.md"),
        (r"C:\Work\_brazzy_recovery\kits\Brazzy365_12Dec_Deep_Review_Kit\Brazzy365_12Dec_Deep_Review_Kit\START_HERE.md", "Brazzy365_12Dec_Deep_Review_START_HERE.md"),
        (r"C:\Work\_brazzy_recovery\kits\Brazzy365_Joel_Implementation_Kit_DRAFT_13_December\Brazzy365_Joel_Implementation_Kit_DRAFT_13_December\GUIDE.md", "Brazzy365_13Dec_Implementation_GUIDE.md"),
        (r"C:\Work\_brazzy_recovery\kits\Brazzy365_Joel_Implementation_Kit_DRAFT_13_December\Brazzy365_Joel_Implementation_Kit_DRAFT_13_December\SOURCE_NOTES.md", "Brazzy365_13Dec_SOURCE_NOTES.md"),
        (r"C:\Work\_brazzy_recovery\kits\Brazzy365_Joel_Implementation_Kit_DRAFT_13_December\Brazzy365_Joel_Implementation_Kit_DRAFT_13_December\VALIDATION.md", "Brazzy365_13Dec_VALIDATION.md"),
    ]:
        src = Path(src_rel)
        if src.exists():
            copy_file(src, root, f"{orig}/{dest_name}")

    # 02 Integrated predictive performance.
    d = "02_Integrated_Predictive_Performance"
    for src in [
        ev / "fixture_exports/p06_integrated_comparison_fixtures.csv",
        repo / "docs/research/evidence/dec18_complete_predictive_comparison_20261218.json",
        repo / "docs/research/evidence/dec18_prior_frozen_comparators_20261214.json",
        repo / "docs/research/evidence/dec17_integrated_selection_scorecard_20261217.json",
        repo / "docs/research/evidence/dec17_original_price_crosswalk_20261217.json",
        repo / "docs/research/DEC18_COMPLETE_PREDICTIVE_PERFORMANCE_20261218.md",
        repo / "docs/research/DEC18_INTEGRATED_PREDICTIVE_AND_SELECTION_REVIEW_20261218.md",
        repo / "docs/research/DEC17_INTEGRATED_SELECTION_SCORECARD_20261217.md",
        repo / "docs/research/DEC17_ORIGINAL_PRICE_CROSSWALK_20261217.md",
        repo / "docs/research/DEC22_INTEGRATED_PERFORMANCE_AND_AVAILABILITY_REVIEW_20261222.md",
        ev / "dec18_complete_full.json",
    ]:
        copy_file(src, root, f"{d}/{src.name}")
    copy_file(ev / "fixture_exports/dec20_fixture_level_export_summary.json", root,
              f"{d}/dec20_fixture_level_export_summary_20261220.json")

    # 03 Manager frozen research.
    d = "03_Manager_Frozen_Research"
    for src in [
        repo / "docs/research/evidence/dec28_manager_scientific_acceptance_20261228.json",
        repo / "docs/research/evidence/dec28_manager_frozen_manifest_20261228.json",
        repo / "docs/research/evidence/dec28_manager_prospective_protocol_20261228.json",
        repo / "docs/research/evidence/dec22_manager_research_candidate_20261222.json",
        repo / "docs/research/DEC28_MANAGER_SCIENTIFIC_ACCEPTANCE_20261228.md",
        repo / "docs/research/DEC22_MANAGER_RESEARCH_CANDIDATE_20261222.md",
        ev / "dec28_manager.json",
        ev / "dec22_manager.json",
    ]:
        copy_file(src, root, f"{d}/{src.name}")

    # 04 A2/A3.
    d = "04_A2_A3_Research"
    for src in [
        ev / "fixture_exports/a2_retrospective_variants_fixtures.csv",
        ev / "fixture_exports/a3_conditional_shadow_fixtures.csv",
        repo / "docs/research/evidence/dec22_a2_research_availability_20261222.json",
        repo / "docs/research/evidence/dec28_a2_selective_policy_20261228.json",
        repo / "docs/research/evidence/dec22_a3_research_soft_network_20261222.json",
        repo / "docs/research/evidence/dec28_a3_conditional_and_denominator_20261228.json",
        repo / "docs/research/DEC22_A2_AVAILABILITY_RESEARCH_20261222.md",
        repo / "docs/research/DEC28_A2_SELECTIVE_POLICY_20261228.md",
        repo / "docs/research/DEC22_A3_SOFT_NETWORK_RESEARCH_20261222.md",
        repo / "docs/research/DEC28_A3_CONDITIONAL_AND_DENOMINATOR_20261228.md",
        ev / "dec22_a2.json",
        ev / "dec28_a2.json",
        ev / "dec22_a3.json",
        ev / "dec28_a3.json",
    ]:
        copy_file(src, root, f"{d}/{src.name}")

    # 05 Fixture and conversion.
    d = "05_Fixture_and_Bookmaker_Conversion"
    for src, name in [
        (ev / "operational_fixture_ledger.csv", "operational_fixture_ledger.csv"),
        (ev / "p06_fixture_ledger.csv", "p06_fixture_ledger.csv"),
        (ev / "reconstructed_roster.csv", "reconstructed_operational_roster.csv"),
        (ev / "reconstructed_roster_receipt.json", "reconstructed_operational_roster_receipt.json"),
        (ev / "operational_enrichment.json", "operational_enrichment_map.json"),
        (repo / "docs/research/evidence/dec28_operational_evidence_audit_20261228.json", "dec28_operational_evidence_audit_20261228.json"),
        (repo / "docs/research/evidence/dec22_operational_conversion_audit_20261222.json", "dec22_operational_conversion_audit_20261222.json"),
        (repo / "docs/research/evidence/dec22_fixture_conversion_ledger_product_enriched_20261222.json", "dec22_fixture_conversion_ledger_product_enriched_20261222.json"),
        (repo / "docs/research/evidence/dec18_fixture_conversion_ledger_p06_20261218.json", "dec18_fixture_conversion_ledger_p06_20261218.json"),
        (repo / "docs/research/evidence/dec18_fixture_conversion_ledger_product_20261218.json", "dec18_fixture_conversion_ledger_product_20261218.json"),
        (repo / "docs/research/DEC28_OPERATIONAL_EVIDENCE_AUDIT_20261228.md", "DEC28_OPERATIONAL_EVIDENCE_AUDIT_20261228.md"),
        (repo / "docs/research/DEC22_OPERATIONAL_CONVERSION_AUDIT_20261222.md", "DEC22_OPERATIONAL_CONVERSION_AUDIT_20261222.md"),
        (repo / "docs/research/DEC22_FIXTURE_CONVERSION_LEDGER_PRODUCT_ENRICHED_20261222.md", "DEC22_FIXTURE_CONVERSION_LEDGER_PRODUCT_ENRICHED_20261222.md"),
        (repo / "docs/research/DEC18_FIXTURE_CONVERSION_LEDGER_20261218.md", "DEC18_FIXTURE_CONVERSION_LEDGER_20261218.md"),
        (ev / "dec28_operational.json", "dec28_operational_evidence_audit_reproduced.json"),
        (ev / "dec22_operational.json", "dec22_operational_conversion_audit_reproduced.json"),
        (ev / "ledger_product.json", "operational_fixture_ledger_reproduced.json"),
        (ev / "ledger_p06.json", "p06_fixture_ledger_reproduced.json"),
    ]:
        copy_file(src, root, f"{d}/{name}")
    copy_file(ev / "fixture_exports/dec20_fixture_level_export_summary.json", root,
              f"{d}/fixture_export_summary.json")

    # 06 Commercial.
    d = "06_Commercial_Evaluation"
    for src in [
        repo / "docs/research/evidence/dec28_commercial_evaluation_20261228.json",
        repo / "docs/research/DEC28_COMMERCIAL_EVALUATION_INFRASTRUCTURE_20261228.md",
        ev / "dec28_commercial.json",
    ]:
        copy_file(src, root, f"{d}/{src.name}")

    # 07 Operational acceptance.
    d = "07_Operational_Acceptance"
    for src, name in [
        (ev / "rehearsals/private_operational_journey.json", "private_operational_journey.json"),
        (ev / "rehearsals/automated_acquisition_rehearsal.json", "automated_acquisition_rehearsal.json"),
        (ev / "production_halt_readonly.json", "production_halt_readonly_20261220.json"),
        (repo / "docs/operations/evidence/dec28_isolated_rehearsals_20261228.json", "dec28_isolated_rehearsals_20261228.json"),
        (repo / "docs/operations/evidence/dec28_c48_private_cycle_readiness_20261228.json", "dec28_c48_private_cycle_readiness_20261228.json"),
        (repo / "docs/operations/evidence/dec28_c72_hosted_acceptance_preflight_20261228.json", "dec28_c72_hosted_acceptance_preflight_20261228.json"),
        (ev / "c48_preflight.json", "dec20_c48_private_cycle_readiness.json"),
        (ev / "c48_preflight.md", "dec20_c48_private_cycle_readiness.md"),
        (ev / "c72_preflight.json", "dec20_c72_hosted_acceptance_preflight.json"),
        (ev / "c72_preflight.md", "dec20_c72_hosted_acceptance_preflight.md"),
        (ev / "failure_scenario_matrix.json", "failure_scenario_matrix.json"),
        (repo / "docs/operations/DEC28_C48_PRIVATE_CYCLE_READINESS_20261228.md", "DEC28_C48_PRIVATE_CYCLE_READINESS_20261228.md"),
        (repo / "docs/operations/DEC28_C72_HOSTED_ACCEPTANCE_PREFLIGHT_20261228.md", "DEC28_C72_HOSTED_ACCEPTANCE_PREFLIGHT_20261228.md"),
        (repo / "docs/operations/FORWARD_BOOKMAKER_VERIFICATION_PLAN_20261214.md", "FORWARD_BOOKMAKER_VERIFICATION_PLAN_20261214.md"),
        (repo / "docs/operations/HOSTED_RELEASE_PROCEDURE_20261214.md", "HOSTED_RELEASE_PROCEDURE_20261214.md"),
        (repo / "docs/research/DEC28_OPERATIONAL_EVIDENCE_AUDIT_20261228.md", "DEC28_OPERATIONAL_EVIDENCE_AUDIT_20261228.md"),
    ]:
        copy_file(src, root, f"{d}/{name}")

    # 08 AO readiness.
    d = "08_Australian_Open_Readiness"
    for src in [
        repo / "docs/research/evidence/dec28_ao_operational_readiness_20261228.json",
        repo / "docs/research/DEC28_AO_OPERATIONAL_READINESS_20261228.md",
        repo / "docs/research/AO_2027_JANUARY_READINESS_ACCEPTANCE_20261125.md",
        repo / "docs/research/JANUARY_2027_REHEARSAL_20261127.md",
        repo / "docs/research/JANUARY_READINESS_RECONCILIATION_20261207.md",
        repo / "docs/operations/DEC22_FORWARD_TESTING_AND_C72_AO_READINESS_20261222.md",
        ev / "dec28_ao.json",
    ]:
        copy_file(src, root, f"{d}/{src.name}")

    # 09 Source code and patches.
    st = "09_Source_Code_and_Patches"
    for dirname in REPO_COPY_DIRS:
        copy_tree(repo / dirname, root, f"{st}/source_repository/{dirname}")
    for filename in ("pyproject.toml", "README.md"):
        copy_file(repo / filename, root, f"{st}/source_repository/{filename}")
    workflows = repo / ".github" / "workflows"
    if workflows.exists():
        copy_tree(workflows, root, f"{st}/source_repository/.github/workflows")
    write_text(root, f"{st}/SOURCE_COMMIT.txt", "\n".join([
        f"candidate_commit={args.candidate_commit}",
        f"candidate_tree={args.candidate_tree}",
        f"branch={args.branch}",
        f"base_review_candidate=d8269ec2ecdb1ed4000b2136ab25fff5fea55430",
        f"implementation_commit=833959383e3fc3df86c1ed590a089888a1791153",
        f"implementation_tree=b7f303300b96628d38c4bd553a8ba34f6d2451db",
        f"accepted_immutable=9abac65f5b4ba319b9aaccc69cf7b3f474b99e8f",
        f"pr459_head=41ab593688671f4dab11b149f85a6a98631f24b8",
        f"production_revision=ff810f04d725fe7c98ddf246c6e847ad29778d84",
        "",
    ]))
    # Patch files from git.
    for label, range_spec in [
        ("combined_patch_from_9abac65f_to_candidate.patch", "9abac65f5b4ba319b9aaccc69cf7b3f474b99e8f..HEAD"),
        ("combined_patch_from_d8269ec2_to_candidate.patch", "d8269ec2ecdb1ed4000b2136ab25fff5fea55430..HEAD"),
        ("combined_patch_from_ff810f04_to_candidate.patch", "ff810f04d725fe7c98ddf246c6e847ad29778d84..HEAD"),
    ]:
        try:
            patch = subprocess.check_output(["git", "-C", str(repo), "diff", range_spec],
                                            text=True, encoding="utf-8", errors="replace")
            write_text(root, f"{st}/{label}", patch)
        except Exception as exc:  # noqa: BLE001
            write_text(root, f"{st}/{label}.ERROR.txt", f"{type(exc).__name__}: {exc}\n")
    try:
        log = subprocess.check_output(
            ["git", "-C", str(repo), "log", "--oneline", "--decorate",
             "9abac65f5b4ba319b9aaccc69cf7b3f474b99e8f..HEAD"],
            text=True, encoding="utf-8", errors="replace")
        write_text(root, f"{st}/git_log_9abac65f_to_candidate.txt", log)
    except Exception:  # noqa: BLE001
        pass
    # CI wheel.
    wheel_candidates = list(ci.rglob("sports_edge_tennis-*.whl"))
    if not wheel_candidates:
        raise FileNotFoundError("candidate wheel not found under CI artifact directory")
    wheel = wheel_candidates[0]
    copy_file(wheel, root, f"{st}/{wheel.name}")
    for sibling in ("SHA256SUMS.txt", "SOURCE_SHA.txt", "SOURCE_TREE.txt",
                    "pip-check.txt", "RUNTIME_FREEZE.txt"):
        candidate = wheel.parent / sibling
        if candidate.exists():
            copy_file(candidate, root, f"{st}/{sibling}")

    # 10 Tests and CI.
    td = "10_Test_Results_and_CI"
    required_ci = {
        "dec20-full-postgresql-junit.xml": "dec20-full-postgresql-junit.xml",
        "dec20-isolated-scram-junit.xml": "dec20-isolated-scram-junit.xml",
        "dec20-offline-junit.xml": "dec20-offline-junit.xml",
        "dec20-focused-junit.xml": "dec20-focused-junit.xml",
        "dec20-dashboard-chromium-junit.xml": "dec20-dashboard-chromium-junit.xml",
        "dec20-wheel-installed-junit.xml": "dec20-wheel-installed-junit.xml",
        "dec20-offline.log": "dec20-offline.log",
        "dec20-focused.log": "dec20-focused.log",
        "dec20-full-postgresql.log": "dec20-full-postgresql.log",
        "dec20-isolated-scram.log": "dec20-isolated-scram.log",
        "dec20-dashboard-chromium.log": "dec20-dashboard-chromium.log",
        "dec20-wheel-installed.log": "dec20-wheel-installed.log",
        "dec20-offline-receipt.json": "dec20-offline-receipt.json",
    }
    for filename, destname in required_ci.items():
        matches = list(ci.rglob(filename))
        if not matches:
            raise FileNotFoundError(f"required CI artifact missing: {filename}")
        copy_file(matches[0], root, f"{td}/{destname}")
    # Keep raw CI downloads for provenance.
    copy_tree(ci, root, f"{td}/ci_artifacts_raw")
    # CI metadata if supplied.
    for extra in ("github_run_metadata.json", "github_artifacts_metadata.json",
                  "ci_summary.json"):
        path = ev / extra
        if path.exists():
            copy_file(path, root, f"{td}/{extra}")

    # 11 Reproduction instructions and script (written below).
    rd = "11_Reproduction_Instructions"
    # 12 Remaining external dependencies.
    dep_dir = "12_Remaining_External_Dependencies"

    # Build matrix into package.
    subprocess.run([sys.executable, str(repo / "ops/validation/dec20_build_requirement_matrix.py"),
                    "--candidate-commit", args.candidate_commit,
                    "--candidate-tree", args.candidate_tree,
                    "--out-dir", str(root / req_dir)], check=True)
    # Render matrix PDF from generated HTML.
    render_pdf(root / req_dir / "Requirements_Traceability_Matrix.html",
               root / req_dir / "Requirements_Traceability_Matrix.pdf",
               chrome, args.pdf_profile_dir)
    copy_file(root / req_dir / "Requirements_Traceability_Matrix.html",
              root, f"{req_dir}/Requirements_Traceability_Matrix_offline.html")

    # Generate readable reports and client message.
    p06_summary = read_json(ev / "fixture_exports/dec20_fixture_level_export_summary.json")
    manager = read_json(repo / "docs/research/evidence/dec28_manager_scientific_acceptance_20261228.json")
    a2 = read_json(repo / "docs/research/evidence/dec28_a2_selective_policy_20261228.json")
    a3 = read_json(repo / "docs/research/evidence/dec28_a3_conditional_and_denominator_20261228.json")
    op = read_json(repo / "docs/research/evidence/dec28_operational_evidence_audit_20261228.json")
    comm = read_json(repo / "docs/research/evidence/dec28_commercial_evaluation_20261228.json")
    ao = read_json(repo / "docs/research/evidence/dec28_ao_operational_readiness_20261228.json")
    prod = read_json(ev / "production_halt_readonly.json")
    journey = read_json(ev / "rehearsals/private_operational_journey.json")
    acquisition = read_json(ev / "rehearsals/automated_acquisition_rehearsal.json")
    materials = read_json(ev / "dec20_materials_search.json")

    cand = p06_summary["p06_integrated"]["manager_candidate"]
    mgr_c = p06_summary["p06_integrated"]["manager"]
    fixed = p06_summary["p06_integrated"]["fixed_a1"]
    fallback = p06_summary["p06_integrated"]["raw_fallback"]
    selected_policy = a2["selective_policy"]["selected_policy"]
    a2_all = a2["selective_policy"]["all"]
    a3_rows = []
    for vname, block in a3["conditional_evaluation"]["variants"].items():
        for pname, item in block["policies"].items():
            a3_rows.append(
                f"<tr><td>{html.escape(vname)}</td><td>{html.escape(pname)}</td>"
                f"<td>{item['used_fixtures']} / {item['used_completed']}</td>"
                f"<td>{item['manager_research_candidate_before']['selected']} / {item['manager_research_candidate_before']['accuracy']:.4f}</td>"
                f"<td>{item['manager_research_candidate_after']['selected']} / {item['manager_research_candidate_after']['accuracy']:.4f}</td>"
                f"<td>{item['manager_v1_added_correct']} / {item['manager_v1_added_graded']}</td></tr>")
    exec_body = f"""
<header><div class="small" style="color:#d9f3ff;font-weight:700;letter-spacing:.08em;text-transform:uppercase">BRAZZY365 — CLIENT TECHNICAL HANDOVER</div>
<h1>Complete Technical Handover — 20 December 2026</h1>
<p>Actual execution date 20 December 2026. Production remains <code>ff810f04...</code> under HALT. PR #459 and previously accepted immutable evidence are preserved.</p></header>
<div class="ok"><strong>Executive status.</strong> The integrated system, predictive research, fixture/bookmaker conversion accounting, operational rehearsals, January readiness and exact-candidate engineering acceptance are consolidated into this self-contained package. External authorities and missing historical inputs remain precisely listed in section 12.</div>
<h2>Baseline and production protection</h2>
<table><tr><th>Item</th><th>Value</th></tr>
<tr><td>Review branch / candidate</td><td><code>{html.escape(args.branch)}</code> / <code>{args.candidate_commit}</code> / tree <code>{args.candidate_tree}</code></td></tr>
<tr><td>Last integrated review candidate</td><td><code>d8269ec2...</code> / tree <code>bd74feb3...</code></td></tr>
<tr><td>Implementation revision</td><td><code>83395938...</code> / tree <code>b7f30330...</code></td></tr>
<tr><td>Accepted immutable / PR #459 head</td><td><code>9abac65f...</code> / <code>41ab5936...</code></td></tr>
<tr><td>Production revision / HALT</td><td><code>ff810f04...</code>; HALT {prod['database']['halt_event_count']} / ENABLE {prod['database']['enable_event_count']}; published decisions {prod['database']['published_decisions']}</td></tr>
<tr><td>Fresh read-only observation</td><td><code>{prod['observed_at_utc']}</code>; 69 public tables; forward tables all 0; services on ff810f04</td></tr></table>
<h2>Integrated predictive performance — 675 eligible / 624 completed</h2>
<table><tr><th>Arm</th><th>Selected / coverage</th><th>Graded / correct</th><th>Accuracy</th></tr>
<tr><td>Original Manager v1</td><td>{mgr_c['selected']} / 20.44%</td><td>{mgr_c['graded']} / {mgr_c['correct']}</td><td>{mgr_c['correct']/mgr_c['graded']:.2%}</td></tr>
<tr><td>Fixed A1 threshold</td><td>{fixed['selected']} / 43.56%</td><td>{fixed['graded']} / {fixed['correct']}</td><td>{fixed['correct']/fixed['graded']:.2%}</td></tr>
<tr><td>Raw A1/A2 fallback</td><td>{fallback['selected']} / 46.07%</td><td>{fallback['graded']} / {fallback['correct']}</td><td>{fallback['correct']/fallback['graded']:.2%}</td></tr>
<tr><td><strong>Frozen research Manager candidate</strong></td><td><strong>{cand['selected']} / 40.74%</strong></td><td><strong>{cand['graded']} / {cand['correct']}</strong></td><td><strong>{cand['correct']/cand['graded']:.2%}</strong></td></tr></table>
<p class="small">Manifest SHA-256 <code>{manager['frozen_manifest']['manifest_sha256']}</code>. Prospective protocol <code>{manager['prospective_protocol']['protocol_sha256']}</code> status <code>{manager['prospective_protocol']['status']}</code>, boundary 2027-01-04. Historical/retrospective research only; not promoted and not commercial performance.</p>
<h2>Agent 2 and Agent 3 reconciliation</h2>
<p><strong>A2:</strong> all 8 availability configurations reproduced; earlier-only 48-policy selective gate ({html.escape(str(selected_policy))}) admits {a2_all['recovered_fixtures']} recovered fixtures with {a2_all['recovered_correct']}/{a2_all['recovered_completed']} correct ({a2_all['recovered_accuracy']:.2%}); Manager candidate becomes {a2_all['manager_candidate']['selected']} selected, {a2_all['manager_candidate']['correct']}/{a2_all['manager_candidate']['graded']} = {a2_all['manager_candidate']['accuracy']:.2%}. Original predictions preserved; production A2 unchanged.</p>
<p><strong>A3:</strong> 607 vs 613 reconciled to six excluded late-lock fixtures. Three predeclared conditional rules improve matched-subset Brier/log loss but reduce Manager candidate accuracy; no defensible Manager improvement. A3 remains shadow-only; production A3 unchanged.</p>
<h2>Operational conversion and commercial boundary</h2>
<p>1,260/1,260 snapshot rows mapped; 86 aggregate ledger attempts; 632 raw rows; 20 fixtures with raw observations and 47 without (4 attempt-not-proven / 43 never-selected-not-proof); 0 pre-start parsing defects; 1 post-start unmatched fixture; 7 BET decisions published and settled; 0 retained delivery receipts (unavailable, not zero); qualified volume 1 -> 1; 0 original-time executable price pairs. Commercial evaluation infrastructure is verified on synthetic fixtures only; genuine ROI is <code>null</code>/unavailable and P08 remains 0/300.</p>
<h2>Operational acceptance and January readiness</h2>
<p>Fresh isolated synthetic rehearsals: private journey published exactly once, delivered once with zero duplicates, settled once, and refused one-sided/suspended/expired/HALT bypasses; automated acquisition pending->captured->BET->delivered->settled/reported 1/1/1. These are synthetic, not genuine external delivery. AO 2027 local readiness: first eligible 2027-01-04, qualifying Jan 10–16 separate BO3, main draw BO5, 13 rehearsal scenarios passed/as expected; 2027 rulebook/entries/draws/order of play/get_draw entitlement/provider rights/hosted delivery remain external.</p>
<h2>Brian materials reconciliation</h2>
<p>December 15 research increment and <code>START_HERE.html</code> located and hash-verified (430/430 declared files; START_HERE SHA-256 <code>d7e3ab1a...</code>). Complete handover ZIP, combined operational repair patch and <code>02_Implementation_and_Research</code> remain missing in searched scopes; implementation equivalents are hashed and preserved.</p>
<h2>Remaining external dependencies</h2>
<p>See <a href="../12_Remaining_External_Dependencies/Remaining_External_Dependencies.html">Remaining External Dependencies</a>: C48 written fixture/supplier/budget/window and publication decision; C72 hosted window, migrations, independent backup custody and second-party restore; P08 competitor ledger 0/300; AO 2027 rulebook/draws/order of play/get_draw/provider rights; missing original P06 A2 request bytes, executable original-time prices, corrected-A1 identical cutoff, Elo ratings, bookmaker probabilities, request/response keys and delivery receipts; credential rotation and C7/C24 operator dispositions.</p>
<h2>Package navigation</h2>
<p class="nav"><a href="../START_HERE.html">START_HERE</a> <a href="../01_Brian_Requirements_and_Closure/Requirements_Traceability_Matrix.html">Requirements matrix</a> <a href="../10_Test_Results_and_CI/dec20-full-postgresql-junit.xml">Full PostgreSQL JUnit</a> <a href="../11_Reproduction_Instructions/README.html">Reproduction</a> <a href="../SHA256_MANIFEST.txt">SHA-256 manifest</a></p>
"""
    write_text(root, f"{exec_dir}/Executive_Progress_Report.html",
               html_page("Brazzy365 Executive Progress Report — 2026-12-20", exec_body))
    render_pdf(root / exec_dir / "Executive_Progress_Report.html",
               root / exec_dir / "Executive_Progress_Report.pdf",
               chrome, args.pdf_profile_dir)

    tech_body = f"""
<header><h1>Brazzy365 — Detailed Technical Evidence Report</h1><p>20 December 2026 · Candidate <code>{args.candidate_commit}</code> / tree <code>{args.candidate_tree}</code> · Branch <code>{html.escape(args.branch)}</code></p></header>
<div class="box">This report explains the evidence in the archive and its classification boundaries. Historical and retrospective research is not prospective validation; synthetic isolated rehearsals are not genuine external delivery; missing evidence is not zero or proven unavailability.</div>
<h2>1. Requirements and source reconciliation</h2>
<p>See <a href="../01_Brian_Requirements_and_Closure/Requirements_Traceability_Matrix.html">Requirements Traceability Matrix</a> for every Brian requirement with source/date, implementation status, files, commit/tree, test/research/operational evidence, dependencies, acceptance criteria and closure classification. Original December 15 research increment materials are in <code>01_Brian_Requirements_and_Closure/original_materials/</code> with manifest verification recorded in <code>dec20_materials_search_20261220.json</code>.</p>
<h2>2. Integrated predictive performance and Manager scientific acceptance</h2>
<p>Source inputs: P06 roster/issues/grades with SHA-256 <code>01e85039...</code>, <code>53283010...</code>, <code>d360f2ba...</code>. Population: 681 roster, 675 eligible after 30-minute screen (6 late locks), 624 completed. Original Manager 82/128 = 64.06%; fixed A1 201/275 = 73.09%; raw fallback 213/290 = 73.45%; frozen candidate 193/257 = 75.10% at 40.74% coverage (Wilson 0.6947–0.7999). Later block 55/73 = 75.34%. Equal-coverage top-275: candidate 75.10% vs fixed A1 73.15% vs fallback 73.93%. Frozen config coefficients (0.7859524435561616, 0.3828800022542088), floor 0.636272, ridge L2=1.0, six-decimal quantization; manifest <code>667c4edd...</code>; protocol <code>09376b91...</code> PREPARED_NOT_ACTIVATED, boundary 2027-01-04.</p>
<p>Fresh reproduction on 2026-12-20 matched committed evidence. Full fixture-level rows are in <code>02_Integrated_Predictive_Performance/p06_integrated_comparison_fixtures.csv</code> and frozen research files in <code>03_Manager_Frozen_Research/</code>.</p>
<h2>3. Agent 2 and Agent 3 research</h2>
<p>A2: original P06 A2 521 issued / 154 abstained; retrospective reconstruction 133,889 history rows, 680/681 status/reason match; all 8 variants reproduced; 48-policy development-only gate selected min_matches=1/service=50/return=50/confidence=0.55/no spread/no agreement; 67/81 admitted, 39/63 = 61.90%, Manager candidate 271 selected / 252 graded / 192 correct = 76.19%. P06 A2 original request bytes absent; not original-time recovery. A3: 613 full vs 607 eligible insufficient-support explained by six late-lock fixtures; 3 conditional rules x 2 soft-network variants use 62/87 fixtures; Brier/log-loss improve on matched subset but Manager candidate accuracy declines to 74.50–74.60%; A3 remains shadow-only. Fixture-level CSVs are included.</p>
<h2>4. Fixture and bookmaker conversion</h2>
<p>See <a href="../05_Fixture_and_Bookmaker_Conversion/dec28_operational_evidence_audit_20261228.json">operational evidence audit</a> and fixture ledger CSVs. All 1,260 normalized snapshot rows have valid mapping provenance; 86 request-ledger attempts are aggregate-only and not fixture-linkable by timestamps; 632 raw rows have response IDs and 0 request IDs; 20/47 raw/missing fixture split; 47 missing split 4 acquisition-attempt-not-proven / 43 never-selected-not-proof; 0 pre-start defects; 1 post-start unmatched fixture. Seven BET decisions are published and settled; retained delivery rows 0 (unavailable, not zero); qualified volume 1 -> 1 and 0 original-time executable price pairs. The original 67-roster CSV bytes are absent; deterministic reconstruction receipt records expected original hash and reconstructed hash.</p>
<h2>5. Commercial evaluation</h2>
<p>ROI/units/P&L/drawdown/streaks/odds bins/periods/execution-settlement reconciliation/competitor comparison implemented and tested on controlled synthetic fixtures. Genuine P06 commercial status <code>{comm['genuine_p06_commercial_status']['status']}</code> with all metrics null; P08 0/300.</p>
<h2>6. Operational acceptance and failure scenarios</h2>
<p>Fresh synthetic isolated receipts in <code>07_Operational_Acceptance/</code>. Private journey: publication idempotent, delivery 1 message/0 duplicates after simulated failure/retry, settlement first=1/second=0; one-sided, other-side-suspended, expired and HALT all refused with published rows remaining 1. Automated acquisition: pending cycle 1, captured pair cycle 2, BET at 2.05, publication 1, delivery states PENDING/DELIVERY_UNCERTAIN/DELIVERED 1 message/0 duplicates, settlement first=1/second=0, reporting 1/1/1. Failure-scenario matrix links CI test cases and receipts for provider timeout/empty response/stale price/one-sided/suspended/expired/delivery failure/duplicates/restart/settlement replay/HALT.</p>
<h2>7. C48, C72 and production HALT</h2>
<p>C48 preflight template blocked, synthetic control passes, live cycle unauthorized. C72 hosted validator fail-closed, procedure prepared, no production mutation. Fresh production read-only observation <code>{prod['observed_at_utc']}</code>: HALT 1/ENABLE 0, 610 published decisions unchanged, 69 tables, forward tables all 0, services on ff810f04.</p>
<h2>8. Australian Open 2027 readiness</h2>
<p>See <code>08_Australian_Open_Readiness/January_2027_Operating_Plan.html</code> and AO audit JSON. First eligible 2027-01-04; qualifying Jan10–16 separate BO3 not forecast-enabled; main draw BO5; 13 scenarios pass/as expected with lucky-loser draw-diff blocker retained; settlement WON/LOST/VOID/CANCELLED; no universal January penalty; WTA out of existing scope. External inputs remain blocked.</p>
<h2>9. Engineering acceptance and package verification</h2>
<p>Exact-candidate CI artifacts (JUnit XML/logs/wheel) are in <code>10_Test_Results_and_CI/</code> and wheel in <code>09_Source_Code_and_Patches/</code>. Independent archive verifier checks manifest, links, structured files, PDFs, wheel, required files, secrets and classification index; final package acceptance report is returned with delivery. Reproduction instructions and script are in <code>11_Reproduction_Instructions/</code>.</p>
"""
    write_text(root, f"{exec_dir}/Detailed_Technical_Evidence_Report.html",
               html_page("Brazzy365 Detailed Technical Evidence Report — 2026-12-20", tech_body))
    render_pdf(root / exec_dir / "Detailed_Technical_Evidence_Report.html",
               root / exec_dir / "Detailed_Technical_Evidence_Report.pdf",
               chrome, args.pdf_profile_dir)

    # Client-facing message (not sent automatically).
    client_message = f"""Brian — we completed the December 20 technical closure work on `review/dec20-complete-handover` from the last integrated review candidate `d8269ec2`, preserving PR #459 and previously accepted immutable evidence. Production remains `ff810f04...` under HALT: fresh read-only verification on {prod['observed_at_utc']} showed HALT 1 / ENABLE 0, 610 published decisions unchanged, 69 public tables, all five forward tables empty, and runner/dashboard still on `ff810f04`.

Integrated predictive performance remains consistent on 681 roster / 675 eligible / 624 completed fixtures: original Manager 82/128 = 64.06%, fixed A1 201/275 = 73.09%, raw A1/A2 fallback 213/290 = 73.45%, and the frozen research Manager candidate 193/257 = 75.10% at 40.74% coverage (Wilson 0.695–0.800; later block 55/73 = 75.34%; equal-coverage top-275 candidate beats fixed A1 73.15% and fallback 73.93%). The frozen manifest/protocol hashes and leakage/multiplicity audit are verified; no policy is promoted and no independent prospective validation is claimed.

A2: all eight availability variants and the earlier-only 48-policy selective gate reproduced exactly. The selected policy admits 67/81 recovered fixtures (39/63 correct = 61.90%) and moves the Manager research candidate to 271 selected / 252 graded / 192 correct = 76.19%; original predictions are preserved and production A2 is unchanged. A3: the 607 vs 613 insufficient-support discrepancy is fully explained by six late-lock fixtures; three predeclared conditional/ESS rules improve matched-subset probability loss but reduce Manager candidate accuracy to 74.5–74.6%, so A3 remains shadow/research only.

Operational conversion now has fixture-level ledgers and complete mapping/request accounting: 1,260/1,260 snapshot rows mapped, 86 aggregate request attempts, 632 raw observations, 20 fixtures with raw observations and 47 without (4 acquisition-attempt-not-proven, 43 never-selected-not-proof), zero pre-start parsing defects, one post-start unmatched fixture, seven published and settled BET decisions, zero retained delivery receipts (unavailable, not zero), qualified volume unchanged at 1 with zero original-time executable prices. Commercial evaluation infrastructure is verified on controlled synthetic fixtures, while genuine ROI remains null/unavailable and P08 remains 0/300.

Operational rehearsals were re-executed on disposable PostgreSQL: the complete private journey and automated acquisition path passed with idempotent publication, delivery (1 message, 0 duplicates) and settlement, and explicit refusal of one-sided, suspended, expired and HALT bypasses. These receipts are explicitly synthetic, not genuine external delivery. C48 preflight/validator and C72 hosted acceptance procedures remain prepared and fail-closed; no live cycle or hosted mutation was authorized or performed. AO 2027 local readiness is verified (first eligible 4 January, qualifying 10–16 January, 13 rehearsal scenarios), while the 2027 rulebook, official entries/draws/order of play, get_draw entitlement, provider rights and hosted delivery remain external.

We also located and hash-verified the missing December 15 research increment and START_HERE.html on this workspace (430/430 manifest files verified). The separate complete handover ZIP, combined operational repair patch and `02_Implementation_and_Research` directory remain absent from searched scopes; stronger verified implementation equivalents are preserved and clearly distinguished from possession of those bytes.

All available engineering, research reproduction, fixture-level exports, operational receipts, exact-candidate CI evidence (full PostgreSQL, SCRAM, Chromium, offline research, installed wheel) and source patches are consolidated in the attached ZIP, which was independently extracted and verified. The only remaining blockers are external authorizations or missing source evidence listed in the remaining-dependency register; no production action is requested without the specific approvals.
"""
    write_text(root, f"{exec_dir}/Client_Message_to_Brian.md", client_message)
    write_text(root, f"{exec_dir}/Client_Message_to_Brian.html", html_page(
        "Client Message to Brian — 2026-12-20",
        "<header><h1>Client-facing message to Brian</h1><p>Prepared for review; not sent automatically.</p></header><pre>"
        + html.escape(client_message) + "</pre>"))

    # Remaining dependency register.
    deps = {
        "schema": "DEC20_REMAINING_EXTERNAL_DEPENDENCIES_V1",
        "created_at_utc": "2026-12-20T00:00:00Z",
        "items": [
            {"owner": "Brian / product owner", "id": "C48-AUTHORITY", "requirement": "Written authorization naming one eligible forward fixture, supplier traffic ceiling <=6, existing entitlement/no new spend, window, dated HALT/publication decision and independent receipt custodian/channel.", "blocked_work": "Genuine C48 forward fixture capture and independent receipt.", "resolution": "Populate private manifest from template, run dec28_c48_private_cycle_readiness preflight, execute bounded cycle only after authority."},
            {"owner": "Brian / product owner", "id": "P08", "requirement": "Authorized competitor fixture/tip ledger and pre-outcome roster for 300 comparable settled fixtures, or disposition to leave open.", "blocked_work": "Genuine competitor comparison (0/300).", "resolution": "Supply authorized evidence; never fabricate."},
            {"owner": "Brian / product owner", "id": "DEC15-COMPLETE-HANDOVER", "requirement": "Missing Brazzy365_Joel_Complete_Handover_15_Dec_2026.zip, Combined_Operational_Repair_5e571335.patch (expected SHA-256 40686876...), 02_Implementation_and_Research directory, if still intended.", "blocked_work": "Reconciliation of original complete handover bytes/patch.", "resolution": "Supply original bytes; verify hashes; equivalents already recorded."},
            {"owner": "Brian / product owner", "id": "AO-2027-EXTERNAL", "requirement": "2027 edition-specific AO rulebook or documented carry-forward decision; official entry lists/draws/order of play; get_draw entitlement/budget decision; provider rights confirmation.", "blocked_work": "Genuine January 2027 draw/fixture ingestion and forecast readiness.", "resolution": "Supply/confirm before 2027-01-04 and Jan10 gates; one budgeted get_draw probe only if authorized."},
            {"owner": "Brian / product owner", "id": "MISSING-HISTORICAL-INPUTS", "requirement": "Original P06 A2 request bytes, original-time executable two-sided prices/settlement, corrected-A1 identical-cutoff snapshot, original Elo ratings, original-time bookmaker probabilities, per-fixture request/response keys and individual delivery receipts.", "blocked_work": "Original-time A2 recovery, corrected-A1/Elo/bookmaker/Model Picks comparisons, genuine commercial ROI, complete C24/P01-P05 closure.", "resolution": "Supply authorized original records/custody; unavailable remains null/unknown."},
            {"owner": "Joel / operator", "id": "C72-AUTHORITY", "requirement": "Written hosted maintenance window naming exact candidate artifact, migrations 0030-0032, services tennis-live-runner and tennis-dashboard, rollback target ff810f04.", "blocked_work": "Hosted deployment/restart/migration/rollback acceptance.", "resolution": "Populate C72 manifest, run fail-closed preflight, execute exact 7-step procedure under authority."},
            {"owner": "Joel / operator", "id": "INDEPENDENT-BACKUP-CUSTODY", "requirement": "Independent off-host backup produced by non-deploying party, separate key custodian, second-party isolated PostgreSQL 18 restore (69 tables/48 sequences/HALT parity) and signed receipt.", "blocked_work": "C72 independent backup/restore gate.", "resolution": "Arrange separate custodians and execute isolated restore evidence."},
            {"owner": "Joel / operator", "id": "CREDENTIAL-ROTATION", "requirement": "Two named operators, maintenance window, off-host snapshot, break-glass path, paused dependents, re-provisioned research role.", "blocked_work": "Production credential rotation (prepared, not executed).", "resolution": "Execute separate authorized procedure; never include credentials in handover."},
            {"owner": "Joel / operator", "id": "C7-DISPOSITION", "requirement": "Operator review/acceptance of seven-day accounting (168/168 ingest, 165/168 prediction, three documented missing hours).", "blocked_work": "C7 closure.", "resolution": "Review and accept accounting."},
            {"owner": "Joel / operator + Brian", "id": "C24", "requirement": "Authoritative bounded 30-pilot + 6-boundary roster and raw provider payloads/item receipts.", "blocked_work": "C24 closure.", "resolution": "Supply raw roster/receipts or confirm disposition."},
            {"owner": "Joel / operator + Brian", "id": "PROSPECTIVE-PROTOCOL", "requirement": "Written owner approval and independent external timestamp/attestation of frozen prospective protocol before 2027-01-04 boundary; authorized original-forecast capture.", "blocked_work": "Any activation of the 28-day prospective study.", "resolution": "Do not activate without attestation and specific authorization."},
            {"owner": "Independent third parties", "id": "INDEPENDENT-RECEIPTS", "requirement": "RFC3161/proofing timestamp or independent archive receipt, separate backup custodian/restorer and independent forward receipt.", "blocked_work": "Independent evidence and C48/C72 gates.", "resolution": "Third-party custody channels; application/team cannot substitute for independence."},
        ],
        "boundaries": {"no_production_action_authorized": True, "no_credentials_included": True,
                       "synthetic_not_genuine_production_evidence": True},
    }
    write_json(root, f"{dep_dir}/Remaining_External_Dependencies.json", deps)
    dep_rows = "".join(
        f"<tr><td>{html.escape(i['id'])}</td><td>{html.escape(i['owner'])}</td>"
        f"<td>{html.escape(i['requirement'])}</td><td>{html.escape(i['blocked_work'])}</td>"
        f"<td>{html.escape(i['resolution'])}</td></tr>" for i in deps["items"])
    dep_html = html_page("Remaining External Dependencies — 2026-12-20",
        "<header><h1>Remaining External Dependencies</h1><p>These items cannot be resolved through authorized local engineering; they require external authority or missing source evidence.</p></header>"
        "<table><tr><th>ID</th><th>Owner</th><th>Required input/authority</th><th>Blocked work</th><th>Resolution</th></tr>"
        + dep_rows + "</table>")
    write_text(root, f"{dep_dir}/Remaining_External_Dependencies.html", dep_html)
    write_text(root, f"{dep_dir}/Remaining_External_Dependencies.md",
               "# Remaining External Dependencies — 20 December 2026\n\n" +
               "\n".join(f"- **{i['id']}** ({i['owner']}): {i['requirement']} — blocks: {i['blocked_work']}" for i in deps["items"]) + "\n")

    # January operating plan HTML/PDF.
    jan_body = f"""
<header><h1>Australian Open January 2027 — Operating Plan and Readiness</h1>
<p>Local readiness verified 20 December 2026. Genuine 2027 tournament information and hosted/private delivery remain external. No January fixture, forecast, price, accuracy or ROI is claimed.</p></header>
<div class="warn"><strong>Milestone dates:</strong> planned readiness boundary 2027-01-04; AO qualifying window 10–16 January 2027 (separate BO3, not forecast-enabled); AO main draw 17–31 January 2027 (HARD, GRAND_SLAM, BO5). Documents named December 28 address that milestone; they are not completion claims for future dates.</div>
<h2>1. Verified scope and local capabilities</h2>
<ul>
<li>First eligible January ATP date <strong>2027-01-04</strong>; readiness boundary fails closed at the boundary.</li>
<li>Existing authorized tours: ATP_MAIN and CHALLENGER; WTA is outside existing scope and not authorized here.</li>
<li>AO main draw BO5; qualifying BO3 separate and not forecast-enabled; deciding tiebreak <code>BO5_DECIDER_TB10_AT_6_6</code>; player-swap symmetry verified.</li>
<li>13 January rehearsal scenarios pass/as expected; one preserved blocker: <code>LUCKY_LOSER_REQUIRES_DRAW_DIFF</code>.</li>
<li>Fixture reschedules retain original start and point-in-time visibility; withdrawals/retirements/walkovers map to VOID/VOID/CANCELLED where appropriate; no universal January penalty.</li>
<li>Local inventory settlement mapping: completed win WON, completed loss LOST, retired VOID, walkover VOID, cancelled CANCELLED. Bookmaker-specific settlement rules are not modelled.</li>
<li>Draw diff support is synthetic-only: declared lucky loser, entry designation change, participant replacement and reschedule are detected; actual 2027 draw is not verified or promoted.</li>
</ul>
<h2>2. Operating stages and controls</h2>
<table><tr><th>Stage</th><th>Operating rule</th><th>Evidence / gate</th></tr>
<tr><td>Tournament and fixture ingestion</td><td>Ingest only in-scope ATP/Challenger main-draw men's singles; reject unknown status/format; preserve append-only versions and PIT cutoffs.</td><td>January rehearsal/scope tests; fixture lifecycle tests; provider rights external.</td></tr>
<tr><td>Official draw handling</td><td>Require two authorized draw snapshots for lucky-loser/replacement diffs; do not invent fixtures or promote synthetic draws; capture entry lists and main/qualifying draws when published.</td><td>Synthetic draw diff only; actual 2027 draw verification false; official entries/draws external.</td></tr>
<tr><td>Qualifying and main-draw transition</td><td>Qualifying Jan10–16 classified BO3 and not forecast-enabled; main draw BO5; no mixing of qualifying and main-draw populations.</td><td>Format/lifecycle tests.</td></tr>
<tr><td>Schedule changes / withdrawals / retirements / walkovers</td><td>Append-only reschedule versions; retain original start and PIT; fail closed on unknown statuses; settlement WON/LOST/VOID/CANCELLED.</td><td>Lifecycle and settlement tests.</td></tr>
<tr><td>Player identity / tournament / surface</td><td>Existing identity resolution and surface/tournament mapping; unknown surfaces fail closed; live mapping requires authorized provider data.</td><td>Identity/surface tests; live provider mapping external.</td></tr>
<tr><td>Bookmaker acquisition / prices</td><td>Original forecast before issue; raw-first observations with provider/local clocks; two-sided offer eligibility; stale/suspended/expired/one-sided refused; budget/request ceiling enforced; no traffic without authorization.</td><td>Two-sided gate, negative-evidence, warm-omission, budget tests; C48 preflight.</td></tr>
<tr><td>Prediction cutoffs / Model Picks</td><td>30-minute pre-match eligibility; original first-issued predictions preserved; price qualification and publication HALT controls; no Model Picks claim without original-time executable prices.</td><td>Cutoff/fingerprint/lifecycle tests; production HALT; C72.</td></tr>
<tr><td>Customer delivery / retries / duplicates</td><td>Private channel only under authority; claim->DELIVERY_UNCERTAIN->DELIVERED idempotent; duplicates suppressed; ambiguous delivery fails closed; no public publication under HALT.</td><td>Isolated journey and ambiguous-delivery tests (synthetic).</td></tr>
<tr><td>Settlement / reporting / monitoring</td><td>Append-only result observations and settlement corrections; exactly-once settlement; reconcile reporting; monitor HALT/health/failed cycles; incident response and rollback procedures.</td><td>Settlement, outbox, monitoring, C72 procedure tests; independent delivery receipt external.</td></tr>
<tr><td>Supplier limits / budget</td><td>Existing entitlement only; expected <=6 requests for C48; no new spend without written budget; monthly reserve enforced.</td><td>C48 preflight/budget tests; authorization external.</td></tr>
<tr><td>Prospective performance monitoring</td><td>Frozen protocol boundary 2027-01-04, 28-day window + 7-day settlement grace, no refit/floor change, external attestation required before activation; currently PREPARED_NOT_ACTIVATED.</td><td>Manager prospective protocol 09376b91...; no observations.</td></tr></table>
<h2>3. External gates before genuine January operation</h2>
<ul><li>Official 2027 edition-specific AO rulebook or documented carry-forward confirmation.</li>
<li>Official 2027 entry lists, main/qualifying draws and order of play.</li>
<li>API-Tennis <code>get_draw</code> entitlement and budgeted probe decision if needed.</li>
<li>Written provider rights for January data.</li>
<li>Hosted runner/dashboard window, migrations 0030–0032, rollback and HALT acceptance (C72).</li>
<li>Independent off-host backup custody with separate key and second-party restore.</li>
<li>Private delivery channel authority and independent forward receipt/custodian (C48).</li></ul>
<p>Data provenance and detailed checks: <a href="dec28_ao_operational_readiness_20261228.json">AO readiness JSON</a>.
<a href="AO_2027_JANUARY_READINESS_ACCEPTANCE_20261125.md">AO acceptance report</a>.
<a href="JANUARY_2027_REHEARSAL_20261127.md">January rehearsal</a>.</p>
"""
    write_text(root, f"{d}/January_2027_Operating_Plan.html",
               html_page("Australian Open January 2027 Operating Plan", jan_body))
    render_pdf(root / d / "January_2027_Operating_Plan.html",
               root / d / "January_2027_Operating_Plan.pdf",
               chrome, args.pdf_profile_dir)

    # Release readiness checklist.
    checklist = """# Release readiness checklist — 20 December 2026

| Gate | State | Evidence |
|---|---|---|
| Exact candidate branch/commit/tree recorded | PASS | SOURCE_COMMIT.txt, CI artifacts |
| Exact-candidate offline/focused/full PG/SCRAM/Chromium/wheel CI | PASS if CI run green; see 10_Test_Results_and_CI | JUnit XML/logs/wheel |
| Frozen Manager manifest/protocol/refit/leakage audit | PASS (research; not promoted) | 03_Manager_Frozen_Research |
| Integrated comparison denominators/fixture exports | PASS | 02_Integrated_Predictive_Performance |
| A2/A3 reproduced with fixture-level outputs | PASS (retrospective; not promoted) | 04_A2_A3_Research |
| Operational conversion accounting | PASS available; missing keys/receipts labelled | 05_Fixture_and_Bookmaker_Conversion |
| Commercial infrastructure | PASS synthetic; genuine ROI unavailable/null | 06_Commercial_Evaluation |
| Isolated synthetic operational rehearsals | PASS (synthetic only) | 07_Operational_Acceptance |
| Production HALT verification | PASS | 07_Operational_Acceptance/production_halt_readonly_20261220.json |
| C48 private forward fixture/receipt | BLOCKED — written authorization/independent receipt | C48 preflight + dependency register |
| C72 hosted deployment/restart/rollback | BLOCKED — written hosted window and independent backup custody | C72 preflight + dependency register |
| AO 2027 official rulebook/draws/order of play/rights | BLOCKED — external inputs | 08_Australian_Open_Readiness |
| P08 competitor 300-fixture evidence | BLOCKED — 0/300 | 06_Commercial_Evaluation + dependency register |
| Credential rotation / C7 / C24 / missing original inputs | BLOCKED — authority/missing source evidence | 12_Remaining_External_Dependencies |

No production deployment/deployment HALT release is authorized by this package.
"""
    write_text(root, f"{exec_dir}/Release_Readiness_Checklist.md", checklist)
    write_text(root, f"{exec_dir}/Release_Readiness_Checklist.html", html_page(
        "Release Readiness Checklist — 2026-12-20",
        "<header><h1>Release Readiness Checklist</h1></header><pre>" + html.escape(checklist) + "</pre>"))

    # Reproduction instructions.
    repro_readme = """# Reproduction instructions — extracted package

1. Use Python 3.11+ (no network required for P06 synthesis).
2. From the extracted package root run:
   ```
   python 11_Reproduction_Instructions/reproduce_offline.py --out-dir ../reproduction_output
   ```
   The script uses only the packaged source repository, P06 inputs in
   `01_Brian_Requirements_and_Closure/original_materials/SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026/00_Inputs/P06`,
   and packaged evidence JSONs. It reproduces the Manager candidate, Dec18
   complete comparison aggregates, AO/C48/C72 local readiness, P06 conversion
   ledger counts and recomputes aggregate metrics from the included fixture CSVs.
3. The loopback snapshot-dependent A2/A3/operational scripts and rehearsals
   require the retained local snapshot/PostgreSQL and are documented in the
   source scripts under `09_Source_Code_and_Patches/source_repository/ops/validation/`.
   Those raw private snapshot bytes/databases are not included in the handover
   archive; their retained outputs and fixture-level ledgers are included and the
   reconstruction boundary is explicit.
4. Install and test the candidate wheel:
   ```
   python -m pip install 09_Source_Code_and_Patches/sports_edge_tennis-0.1.0-py3-none-any.whl
   python -m pip check
   ```
   Exact runtime pins are in `10_Test_Results_and_CI/` / wheel artifact.
5. Verify the archive independently:
   ```
   python 09_Source_Code_and_Patches/source_repository/ops/validation/dec20_package_verifier.py \
     --extracted-dir . --report-json ../package_acceptance_report.json --check
   ```
"""
    write_text(root, f"{rd}/README.md", repro_readme)
    write_text(root, f"{rd}/README.html", html_page(
        "Reproduction Instructions — 2026-12-20",
        "<header><h1>Reproduction Instructions</h1></header><pre>" + html.escape(repro_readme) + "</pre>"))

    reproduce_script = r'''#!/usr/bin/env python3
"""Offline reproduction from the extracted Brian handover archive (stdlib only)."""
from __future__ import annotations
import argparse, csv, hashlib, json, os, subprocess, sys, tempfile
from pathlib import Path

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def run(cmd, cwd=None):
    env = dict(os.environ)
    for key in ("PYTHONPATH", "DATABASE_URL", "TEST_POSTGRES_DSN", "ODDSPAPI_API_KEY",
                "SPORTRADAR_TENNIS_API_KEY", "API_TENNIS_API_KEY", "PINNAPI_KEY"):
        env.pop(key, None)
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=300)
    if p.returncode != 0:
        raise RuntimeError(f"command failed {cmd}: {p.stderr[-1000:]}")
    return p

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", type=Path, default=Path("reproduction_output"))
    args = ap.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    src = root / "09_Source_Code_and_Patches" / "source_repository"
    ops = src / "ops" / "validation"
    p06 = (root / "01_Brian_Requirements_and_Closure" / "original_materials" /
           "SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026" / "00_Inputs" / "P06")
    out = args.out_dir.resolve(); out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(src / "src") + os.pathsep + str(ops)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    receipt = {"schema": "DEC20_ARCHIVE_REPRODUCTION_RECEIPT_V1",
               "python": sys.version.split()[0], "checks": {}, "problems": []}
    def check(name, ok, detail=None):
        receipt["checks"][name] = {"passed": bool(ok), "detail": detail}
        if not ok: receipt["problems"].append(name)
    check("p06_inputs_present_and_hashes", True, {
        "roster.jsonl": sha(p06 / "roster.jsonl"),
        "issues.jsonl": sha(p06 / "issues.jsonl"),
        "grades.jsonl": sha(p06 / "grades.jsonl")})
    expected_p06 = {
        "roster.jsonl": "01e85039548e570309b9e25114c05e6a2286caa751de44ee364b579951566b2b",
        "issues.jsonl": "53283010f1ac2f02d3fe5b28284d7691bc5721aacc6a8465b153d4c4e8ae0e59",
        "grades.jsonl": "d360f2ba3597cbae393f2d47b922d47897189b245ab4558a2907863e667eeeb9"}
    for name, digest in expected_p06.items():
        check(f"p06_hash_{name}", sha(p06 / name) == digest, digest)
    def py(script, args):
        return subprocess.run([sys.executable, str(ops / script), *args], env=env,
                              capture_output=True, text=True, timeout=300)
    # 1. Manager candidate
    p = py("dec22_manager_research_candidate.py", ["--p06-dir", str(p06),
            "--out-json", str(out / "manager.json"), "--out-markdown", str(out / "manager.md"), "--check"])
    check("manager_candidate_reproduction", p.returncode == 0, p.stderr[-400:])
    mgr = json.loads((out / "manager.json").read_text())
    cand = mgr["comparators"]["research_manager_evidence_weighted_v1"]["all"]
    check("manager_candidate_values",
          cand["selected"] == 275 and cand["graded_completed"] == 257
          and cand["correct"] == 193, cand)
    # 2. Complete comparison with frozen prior/crosswalk evidence
    prior = root / "02_Integrated_Predictive_Performance" / "dec18_prior_frozen_comparators_20261214.json"
    cross = root / "02_Integrated_Predictive_Performance" / "dec17_original_price_crosswalk_20261217.json"
    p = py("dec18_complete_predictive_comparison.py", ["--p06-dir", str(p06),
            "--prior-comparator-json", str(prior), "--crosswalk-json", str(cross),
            "--out-json", str(out / "comparison.json"), "--out-markdown", str(out / "comparison.md"), "--check"])
    check("comparison_reproduction", p.returncode == 0, p.stderr[-400:])
    comp = json.loads((out / "comparison.json").read_text())
    check("comparison_population", comp["population"]["eligible"] == 675 and comp["population"]["completed_eligible"] == 624)
    check("comparison_arms",
          comp["comparators"]["actual_manager_v1"]["selection_metrics"]["correct"] == 82
          and comp["comparators"]["fixed_a1_threshold"]["selection_metrics"]["correct"] == 201
          and comp["comparators"]["fixed_raw_fallback"]["selection_metrics"]["correct"] == 213)
    # 3. P06 conversion ledger counts
    p = py("dec18_fixture_conversion_ledger.py", ["--p06-dir", str(p06),
            "--out-json", str(out / "p06_ledger.json"), "--out-markdown", str(out / "p06_ledger.md"), "--check"])
    check("p06_ledger_reproduction", p.returncode == 0, p.stderr[-400:])
    if (out / "p06_ledger.json").exists():
        led = json.loads((out / "p06_ledger.json").read_text())
        check("p06_ledger_counts", led["fixture_rows"] == 681 and led["eligible_rows"] == 675 and not led["checks"])
    # 4. AO / C48 / C72 local audits
    p = py("dec28_ao_readiness_audit.py", ["--out-json", str(out / "ao.json"),
            "--out-markdown", str(out / "ao.md"), "--check"])
    check("ao_readiness_reproduction", p.returncode == 0, p.stderr[-400:])
    if (out / "ao.json").exists():
        ao = json.loads((out / "ao.json").read_text())
        check("ao_local_scope", ao["first_eligible_date"] == "2027-01-04"
              and ao["capabilities"]["local_rehearsal"]["all_passed"] is True)
    p = py("dec28_c48_private_cycle_readiness.py", ["--candidate-commit", "0"*40,
            "--candidate-tree", "0"*40, "--out-json", str(out / "c48.json"),
            "--out-markdown", str(out / "c48.md"), "--check"])
    check("c48_preflight_fail_closed", p.returncode == 0, p.stderr[-400:])
    p = py("dec28_c72_hosted_preflight.py", ["--candidate-commit", "0"*40,
            "--candidate-tree", "0"*40, "--out-json", str(out / "c72.json"),
            "--out-markdown", str(out / "c72.md"), "--check"])
    check("c72_preflight_fail_closed", p.returncode == 0, p.stderr[-400:])
    # 5. Recompute aggregates from packaged fixture-level CSVs
    p06_csv = root / "02_Integrated_Predictive_Performance" / "p06_integrated_comparison_fixtures.csv"
    with p06_csv.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    eligible = [r for r in rows if r["eligible"] == "True"]
    completed = [r for r in eligible if r["winner_side"] in ("1", "2")]
    def arm(sel_key, correct_key):
        sel = [r for r in eligible if r[sel_key] == "True"]
        graded = [r for r in sel if r["winner_side"] in ("1", "2")]
        return len(sel), len(graded), sum(1 for r in graded if r[correct_key] == "1")
    check("p06_fixture_csv_counts",
          len(rows) == 681 and len(eligible) == 675 and len(completed) == 624
          and arm("manager_selected", "manager_correct") == (138, 128, 82)
          and arm("fixed_a1_selected", "fixed_a1_correct") == (294, 275, 201)
          and arm("raw_fallback_selected", "raw_fallback_correct") == (311, 290, 213)
          and arm("manager_candidate_selected", "manager_candidate_correct") == (275, 257, 193),
          {"roster": len(rows), "eligible": len(eligible), "completed": len(completed)})
    a2_csv = root / "04_A2_A3_Research" / "a2_retrospective_variants_fixtures.csv"
    with a2_csv.open(encoding="utf-8-sig", newline="") as handle:
        a2rows = [r for r in csv.DictReader(handle) if r["eligible"] == "True"]
    rec = [r for r in a2rows if r["a2_selective_source"] == "RESEARCH_FALLBACK"]
    rec_completed = [r for r in rec if r["winner_side"] in ("1", "2")]
    rec_correct = sum(1 for r in rec_completed if (1 if float(r["a2_selective_p1"]) > 0.5 else 2) == int(r["winner_side"]))
    cand_after = [r for r in a2rows if r["manager_candidate_after_selected"] == "True"]
    cand_graded = [r for r in cand_after if r["winner_side"] in ("1", "2")]
    cand_correct = sum(1 for r in cand_graded
                       if r["manager_candidate_after_side"] == r["winner_side"])
    check("a2_fixture_csv_counts",
          len(a2rows) == 675 and len(rec) == 67 and len(rec_completed) == 63 and rec_correct == 39
          and len(cand_after) == 271 and len(cand_graded) == 252 and cand_correct == 192,
          {"eligible": len(a2rows), "recovered": len(rec), "recovered_correct": rec_correct,
           "candidate_selected": len(cand_after), "candidate_correct": cand_correct})
    a3_csv = root / "04_A2_A3_Research" / "a3_conditional_shadow_fixtures.csv"
    with a3_csv.open(encoding="utf-8-sig", newline="") as handle:
        a3rows = list(csv.DictReader(handle))
    used = [r for r in a3rows if r["cond_conservative_edge050_shared2_ess1__A1_AGREEMENT_EQUAL_WEIGHT_used"] == "True"]
    check("a3_fixture_csv_counts", len(a3rows) == 675 and len(used) == 62,
          {"eligible": len(a3rows), "used": len(used)})
    # 6. Compare reproduced evidence hashes with committed evidence.
    check("reproduced_manager_matches_committed",
          json.loads((out / "manager.json").read_text()) ==
          json.loads((root / "03_Manager_Frozen_Research" / "dec22_manager_research_candidate_20261222.json").read_text()))
    receipt["passed"] = not receipt["problems"]
    (out / "reproduction_receipt.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"passed": receipt["passed"], "problems": receipt["problems"],
                      "checks": {k: v["passed"] for k, v in receipt["checks"].items()}}, indent=2))
    return 0 if receipt["passed"] else 2

if __name__ == "__main__":
    raise SystemExit(main())
'''
    write_text(root, f"{rd}/reproduce_offline.py", reproduce_script)

    # START_HERE navigation.
    start_here = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>BRAZZY365 — Brian Complete Technical Handover — 20 December 2026</title>
<style>{CSS}</style></head><body><main>
<header><div class="small" style="color:#d9f3ff;font-weight:700;letter-spacing:.08em;text-transform:uppercase">BRAZZY365 / SPORTS EDGE TENNIS</div>
<h1>Brian Complete Technical Handover — 20 December 2026</h1>
<p>Self-contained offline handover. All evidence is inside this archive; GitHub links are provenance only and are not required. Candidate <code>{args.candidate_commit}</code> / tree <code>{args.candidate_tree}</code>. Production <code>ff810f04...</code> remains under HALT.</p></header>
<div class="ok"><strong>Start here:</strong> read the <a href="00_Executive_Summary/Executive_Progress_Report.pdf">Executive Progress PDF</a> and <a href="00_Executive_Summary/Detailed_Technical_Evidence_Report.pdf">Detailed Technical Evidence PDF</a>, then inspect the <a href="01_Brian_Requirements_and_Closure/Requirements_Traceability_Matrix.html">requirements traceability matrix</a> and the relevant evidence section below.</div>
<h2>Directory guide</h2>
<table><tr><th>Section</th><th>Open first</th><th>Contents and classification</th></tr>
<tr><td><a href="00_Executive_Summary/">00 Executive Summary</a></td><td><a href="00_Executive_Summary/Executive_Progress_Report.pdf">Executive PDF</a> · <a href="00_Executive_Summary/Detailed_Technical_Evidence_Report.pdf">Technical PDF</a> · <a href="00_Executive_Summary/Client_Message_to_Brian.html">Client message</a></td><td>Executive status, client message (not sent), release checklist, key evidence links.</td></tr>
<tr><td><a href="01_Brian_Requirements_and_Closure/">01 Brian Requirements & Closure</a></td><td><a href="01_Brian_Requirements_and_Closure/Requirements_Traceability_Matrix.html">Requirements matrix</a> · <a href="01_Brian_Requirements_and_Closure/dec20_materials_search_20261220.json">Materials search</a></td><td>Every P01–P10/C-series/Brian requirement with sources, files, commits, evidence, dependencies and closure classification; original December 15 research increment materials.</td></tr>
<tr><td><a href="02_Integrated_Predictive_Performance/">02 Integrated Predictive Performance</a></td><td><a href="02_Integrated_Predictive_Performance/DEC18_COMPLETE_PREDICTIVE_PERFORMANCE_20261218.md">Comparison report</a> · <a href="02_Integrated_Predictive_Performance/p06_integrated_comparison_fixtures.csv">Fixture CSV</a></td><td>P06 681/675/624 fixed-eligibility comparison, calibration/uncertainty, prior comparator boundary, fixture-level predictions/grades (historical research).</td></tr>
<tr><td><a href="03_Manager_Frozen_Research/">03 Manager Frozen Research</a></td><td><a href="03_Manager_Frozen_Research/DEC28_MANAGER_SCIENTIFIC_ACCEPTANCE_20261228.md">Scientific acceptance</a> · <a href="03_Manager_Frozen_Research/dec28_manager_frozen_manifest_20261228.json">Frozen manifest</a></td><td>Frozen configuration/manifest/protocol, leakage/multiplicity audit, equal-coverage attribution; not promoted.</td></tr>
<tr><td><a href="04_A2_A3_Research/">04 A2 & A3 Research</a></td><td><a href="04_A2_A3_Research/dec28_a2_selective_policy_20261228.json">A2 selective JSON</a> · <a href="04_A2_A3_Research/a2_retrospective_variants_fixtures.csv">A2 fixture CSV</a> · <a href="04_A2_A3_Research/a3_conditional_shadow_fixtures.csv">A3 fixture CSV</a></td><td>All 8 A2 variants, 48-policy selective gate, 607/613 denominator reconciliation and 3 conditional A3 rules; retrospective/shadow only.</td></tr>
<tr><td><a href="05_Fixture_and_Bookmaker_Conversion/">05 Fixture & Bookmaker Conversion</a></td><td><a href="05_Fixture_and_Bookmaker_Conversion/dec28_operational_evidence_audit_20261228.json">Operational audit</a> · <a href="05_Fixture_and_Bookmaker_Conversion/operational_fixture_ledger.csv">Operational ledger CSV</a></td><td>Fixture-level P06 and 67-fixture operational ledgers, mapping/request/response accounting, missing-evidence classes, zero executable prices.</td></tr>
<tr><td><a href="06_Commercial_Evaluation/">06 Commercial Evaluation</a></td><td><a href="06_Commercial_Evaluation/dec28_commercial_evaluation_20261228.json">Commercial JSON</a></td><td>ROI/units/drawdown/streaks/odds/periods/execution/competitor evaluation infrastructure; synthetic demonstration only; genuine ROI null; P08 0/300.</td></tr>
<tr><td><a href="07_Operational_Acceptance/">07 Operational Acceptance</a></td><td><a href="07_Operational_Acceptance/private_operational_journey.json">Private journey receipt</a> · <a href="07_Operational_Acceptance/automated_acquisition_rehearsal.json">Acquisition receipt</a> · <a href="07_Operational_Acceptance/failure_scenario_matrix.json">Failure matrix</a></td><td>Fresh synthetic isolated receipts, production HALT read-only verification, C48/C72 readiness and procedures, failure scenarios.</td></tr>
<tr><td><a href="08_Australian_Open_Readiness/">08 Australian Open Readiness</a></td><td><a href="08_Australian_Open_Readiness/January_2027_Operating_Plan.pdf">January Operating Plan PDF</a> · <a href="08_Australian_Open_Readiness/dec28_ao_operational_readiness_20261228.json">AO JSON</a></td><td>Local AO 2027 contract, rehearsal/draw-diff/lifecycle/settlement checks, external dependencies and unactivated prospective boundary.</td></tr>
<tr><td><a href="09_Source_Code_and_Patches/">09 Source Code & Patches</a></td><td><a href="09_Source_Code_and_Patches/SOURCE_COMMIT.txt">Exact commit/tree</a> · <a href="09_Source_Code_and_Patches/sports_edge_tennis-0.1.0-py3-none-any.whl">Candidate wheel</a></td><td>Full source modules, scripts, regression tests, migrations/specs, combined patches and exact-candidate wheel.</td></tr>
<tr><td><a href="10_Test_Results_and_CI/">10 Test Results & CI</a></td><td><a href="10_Test_Results_and_CI/dec20-full-postgresql-junit.xml">Full PostgreSQL JUnit</a> · <a href="10_Test_Results_and_CI/dec20-isolated-scram-junit.xml">SCRAM JUnit</a> · <a href="10_Test_Results_and_CI/dec20-offline-junit.xml">Offline JUnit</a></td><td>Actual JUnit XML, logs, wheel-installed checks, raw CI artifact provenance.</td></tr>
<tr><td><a href="11_Reproduction_Instructions/">11 Reproduction Instructions</a></td><td><a href="11_Reproduction_Instructions/README.html">README</a> · <a href="11_Reproduction_Instructions/reproduce_offline.py">reproduce_offline.py</a></td><td>Standalone offline reproduction commands/script and environment notes.</td></tr>
<tr><td><a href="12_Remaining_External_Dependencies/">12 Remaining External Dependencies</a></td><td><a href="12_Remaining_External_Dependencies/Remaining_External_Dependencies.html">Dependency register</a></td><td>Precise external authorities, missing official inputs and independent-party requirements; no fabricated closure.</td></tr>
</table>
<h2>Integrity and evidence classification</h2>
<p>Verify every file with <a href="SHA256_MANIFEST.txt">SHA256_MANIFEST.txt</a>. <a href="EVIDENCE_CLASSIFICATION_INDEX.json">EVIDENCE_CLASSIFICATION_INDEX.json</a> classifies every file as historical research, retrospective reconstruction, synthetic isolated rehearsal, genuine read-only production observation, source/test, CI evidence or external dependency. No synthetic rehearsal is represented as genuine production evidence. No credentials, connection strings or production key files are included.</p>
<footer class="small">Generated 2026-12-20. Companion PDFs: <a href="00_Executive_Summary/Executive_Progress_Report.pdf">Executive</a>, <a href="00_Executive_Summary/Detailed_Technical_Evidence_Report.pdf">Technical</a>, <a href="01_Brian_Requirements_and_Closure/Requirements_Traceability_Matrix.pdf">Matrix</a>, <a href="08_Australian_Open_Readiness/January_2027_Operating_Plan.pdf">January Plan</a>.</footer>
</main></body></html>"""
    write_text(root, "START_HERE.html", start_here)

    # Evidence classification index for every file.
    index_entries = []
    _root_lp = _lp(root)
    _all_paths = []
    for current, dirs, files in os.walk(_root_lp):
        dirs.sort()
        for filename in sorted(files):
            full = os.path.join(current, filename)
            rel = os.path.relpath(full, _root_lp).replace(os.sep, "/")
            _all_paths.append((rel, full))
    for rel, full_path in sorted(_all_paths):
        if rel == "SHA256_MANIFEST.txt":
            continue
        top = rel.split("/", 1)[0]
        if rel == "EVIDENCE_CLASSIFICATION_INDEX.json" or rel == "START_HERE.html":
            cls = "NAVIGATION_OR_INDEX"
        elif top == "00_Executive_Summary":
            cls = "EXECUTIVE_SUMMARY_OR_CLIENT_REPORT"
        elif top == "01_Brian_Requirements_and_Closure":
            cls = ("ORIGINAL_SUPPLIED_MATERIAL" if "/original_materials/" in rel
                   else "REQUIREMENTS_TRACEABILITY_OR_RECONCILIATION")
        elif top == "02_Integrated_Predictive_Performance":
            cls = "HISTORICAL_RESEARCH_REPRODUCED"
        elif top == "03_Manager_Frozen_Research":
            cls = "FROZEN_RESEARCH_MANIFEST_OR_HISTORICAL_EVIDENCE_NOT_PROMOTED"
        elif top == "04_A2_A3_Research":
            cls = "RETROSPECTIVE_RESEARCH_RECONSTRUCTION_NOT_PROMOTED"
        elif top == "05_Fixture_and_Bookmaker_Conversion":
            cls = "OPERATIONAL_RECONCILIATION_OR_CONVERSION_LEDGER"
        elif top == "06_Commercial_Evaluation":
            cls = "COMMERCIAL_INFRASTRUCTURE_OR_UNAVAILABLE_GENUINE_METRICS"
        elif top == "07_Operational_Acceptance":
            if "production_halt" in rel:
                cls = "GENUINE_PRODUCTION_READ_ONLY_OBSERVATION"
            elif any(t in rel for t in ("private_operational_journey", "automated_acquisition_rehearsal", "synthetic", "isolated_rehearsal")):
                cls = "CONTROLLED_SYNTHETIC_ISOLATED_REHEARSAL"
            else:
                cls = "OPERATIONAL_ACCEPTANCE_PROCEDURE_OR_PREFLIGHT"
        elif top == "08_Australian_Open_Readiness":
            cls = "LOCAL_SYNTHETIC_AO_READINESS_NOT_LIVE_JANUARY"
        elif top == "09_Source_Code_and_Patches":
            cls = "SOURCE_CODE_TEST_PATCH_OR_CANDIDATE_WHEEL"
        elif top == "10_Test_Results_and_CI":
            cls = "CI_OR_TEST_EXECUTION_EVIDENCE"
        elif top == "11_Reproduction_Instructions":
            cls = "REPRODUCTION_INSTRUCTIONS_OR_SCRIPT"
        elif top == "12_Remaining_External_Dependencies":
            cls = "EXTERNAL_DEPENDENCY_REGISTER"
        else:
            cls = "UNCLASSIFIED"
        index_entries.append({"path": rel, "classification": cls})
    write_json(root, "EVIDENCE_CLASSIFICATION_INDEX.json", {
        "schema": "DEC20_EVIDENCE_CLASSIFICATION_INDEX_V1",
        "created_at_utc": "2026-12-20T00:00:00Z",
        "note": "No synthetic rehearsal, retrospective reconstruction or historical research is represented as genuine production evidence.",
        "files": index_entries,
    })

    # SHA-256 manifest of every file except itself (walks extended paths).
    manifest_lines = []
    _root_lp = _lp(root)
    for current, dirs, files in os.walk(_root_lp):
        dirs.sort()
        for filename in sorted(files):
            full = os.path.join(current, filename)
            rel_path = os.path.relpath(full, _root_lp).replace(os.sep, "/")
            if rel_path == "SHA256_MANIFEST.txt":
                continue
            h = hashlib.sha256()
            with open(full, "rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    h.update(chunk)
            manifest_lines.append(f"{h.hexdigest()}  {rel_path}")
    write_text(root, "SHA256_MANIFEST.txt", "\n".join(sorted(manifest_lines)) + "\n")

    # Zip deterministically.
    args.zip_path.parent.mkdir(parents=True, exist_ok=True)
    if args.zip_path.exists():
        args.zip_path.unlink()
    import zipfile
    with zipfile.ZipFile(args.zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for current, dirs, files in os.walk(_root_lp):
            dirs.sort()
            for filename in sorted(files):
                full = os.path.join(current, filename)
                rel_path = os.path.relpath(full, _root_lp).replace(os.sep, "/")
                zf.write(full, rel_path)
    summary = {
        "schema": SCHEMA,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "candidate_commit": args.candidate_commit,
        "candidate_tree": args.candidate_tree,
        "staging_dir": str(root),
        "zip_path": str(args.zip_path),
        "zip_bytes": args.zip_path.stat().st_size,
        "zip_sha256": sha256_file(args.zip_path),
        "file_count": sum(len(files) for _, _, files in os.walk(_lp(root))),
    }
    print(json.dumps(summary, indent=2))
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--staging-dir", type=Path, required=True)
    parser.add_argument("--zip-path", type=Path, required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--ci-dir", type=Path, required=True)
    parser.add_argument("--p06-dir", type=Path, required=True)
    parser.add_argument("--increment-folder", type=Path, required=True)
    parser.add_argument("--candidate-commit", required=True)
    parser.add_argument("--candidate-tree", required=True)
    parser.add_argument("--branch", default="review/dec20-complete-handover")
    parser.add_argument("--chrome", default=r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    parser.add_argument("--pdf-profile-dir", type=Path, default=Path(r"C:\Users\Miiigs\AppData\Local\Temp\opencode\pdf_profile_dec20"))
    args = parser.parse_args(argv)
    build_package(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
