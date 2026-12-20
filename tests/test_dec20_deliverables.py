"""Synthetic tests for December 20 handover tooling and archive verifier."""
from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/validation"))

import dec20_package_verifier as verifier  # noqa: E402
import dec20_reconstruct_operational_roster as roster  # noqa: E402


def test_reconstructed_roster_consistency_checks_catch_wrong_totals():
    rows = []
    for fid in range(1, 68):
        rows.append({
            "match_id": fid,
            "raw_odds_observation_rows": 1 if fid <= 20 else 0,
            "sharp_both_sides_open_snapshot": "True" if fid <= 20 else "False",
            "decision_rows": 36 if fid == 1 else 36,
            "bet_decision_rows": 7 if fid == 1 else 0,
            "published_decision_rows": 7 if fid == 1 else 0,
            "settlement_rows": 7 if fid == 1 else 0,
        })
    expected = {
        "raw_observation_rows": 20, "fixtures_with_raw": 20,
        "sharp_open_fixtures": 20, "decision_rows": 67 * 36,
        "bet_decision_rows": 7, "published_decision_rows": 7,
        "settlement_rows": 7,
    }
    assert roster.consistency_checks(rows, expected) == []
    expected["raw_observation_rows"] = 21
    assert roster.consistency_checks(rows, expected)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_package_verifier_accepts_clean_synthetic_archive(tmp_path):
    root = tmp_path / "archive"
    root.mkdir()
    (root / "START_HERE.html").write_text(
        '<html><body><a href="data/report.json">report</a>'
        '<a href="https://example.invalid/x">external</a></body></html>',
        encoding="utf-8")
    (root / "data").mkdir()
    (root / "data" / "report.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
    (root / "data" / "table.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (root / "data" / "report.xml").write_text("<root><x>1</x></root>", encoding="utf-8")
    pdf = (b"%PDF-1.4\n1 0 obj<</Type /Page>>endobj\n" + b"x" * 1200
           + b"\nstartxref\n0\n%%EOF\n")
    (root / "data" / "report.pdf").write_bytes(pdf)
    wheel = root / "data" / "test-0.1.0-py3-none-any.whl"
    # Build a minimal wheel satisfying the required member check.
    with zipfile.ZipFile(wheel, "w") as archive:
        for name in (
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
        ):
            archive.writestr(name, "x")
    classification = {
        "files": [
            {"path": "data/report.json", "classification": "SYNTHETIC_TEST"},
            {"path": "data/report.pdf", "classification": "SYNTHETIC_TEST"},
        ]
    }
    (root / "EVIDENCE_CLASSIFICATION_INDEX.json").write_text(
        json.dumps(classification), encoding="utf-8")
    manifest_lines = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "SHA256_MANIFEST.txt":
            manifest_lines.append(f"{_sha(path.read_bytes())}  {path.relative_to(root).as_posix()}")
    (root / "SHA256_MANIFEST.txt").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    report = verifier.verify_extracted(
        root,
        required_files=["START_HERE.html", "SHA256_MANIFEST.txt",
                        "data/report.json", "data/report.pdf"])
    assert report["passed"] is True, report["errors"]
    assert report["sections"]["manifest"]["verified"] == len(manifest_lines)


def test_package_verifier_skips_runtime_template_links_and_scans_nested_zip(tmp_path):
    root = tmp_path / "archive"
    template_dir = root / "09_Source_Code_and_Patches" / "source_repository" / "dashboard"
    template_dir.mkdir(parents=True)
    (template_dir / "base.html").write_text('<a href="/today">today</a>', encoding="utf-8")
    links = verifier.check_html_links(root)
    assert links["passed"] is True
    assert links["skipped_application_templates"] == 1
    nested = root / "original.zip"
    with zipfile.ZipFile(nested, "w") as archive:
        archive.writestr("evidence/leak.txt", "token gho_" + "a" * 30)
    secrets = verifier.scan_secrets(root)
    assert secrets["passed"] is False
    assert secrets["nested_archives_scanned"] == 1
    assert secrets["hits"][0]["path"] == "original.zip!evidence/leak.txt"


def test_package_verifier_detects_broken_links_tamper_and_secret(tmp_path):
    root = tmp_path / "archive"
    root.mkdir()
    (root / "START_HERE.html").write_text('<a href="missing.html">x</a>', encoding="utf-8")
    (root / "leak.txt").write_text("token gho_" + "a" * 30, encoding="utf-8")
    data = b"{}"
    (root / "SHA256_MANIFEST.txt").write_text(
        f"{_sha(data)}  START_HERE.html\n", encoding="utf-8")
    report = verifier.verify_extracted(root, required_files=["START_HERE.html"])
    assert report["passed"] is False
    assert report["sections"]["manifest"]["passed"] is False
    assert report["sections"]["html_links"]["broken"]
    assert report["sections"]["secret_scan"]["hits"]
