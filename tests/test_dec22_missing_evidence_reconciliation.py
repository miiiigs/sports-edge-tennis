"""Synthetic tests for the December 22 bounded missing-evidence reconciliation."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/validation"))

import dec22_missing_evidence_reconciliation as recon  # noqa: E402


class MissingEvidenceSyntheticTests(unittest.TestCase):
    def test_scan_finds_exact_patch_and_inventories_p06_and_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            patch = root / "Combined_Operational_Repair_5e571335.patch"
            patch.write_bytes(b"not the expected bytes")
            p06 = root / "bundle" / "p06"
            p06.mkdir(parents=True)
            (p06 / "roster.jsonl").write_text('{"fixture_id": 1}\n', encoding="utf-8")
            (p06 / "issues.jsonl").write_text('{"fixture_id": 1, "run_id": 7}\n', encoding="utf-8")
            (p06 / "export_summary.json").write_text(
                json.dumps({"files": ["roster.jsonl", "issues.jsonl"]}), encoding="utf-8")
            (p06 / "README.txt").write_text("no request bytes here\n", encoding="utf-8")
            archive_path = root / "Brazzy365_Test_Evidence.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("p06/issues.jsonl", "{}")
                archive.writestr("notes.txt", "x")
            report = recon.analyze([root], max_depth=4)
            files = report["missing_package_exact_items"]
            self.assertTrue(files["combined_operational_repair_patch"]["present"])
            self.assertFalse(files["brian_dec15_complete_handover_zip"]["present"])
            self.assertFalse(files["brian_dec15_start_here_html"]["present"])
            self.assertFalse(report["missing_package_directories"][
                "brian_dec15_implementation_and_research"]["present"])
            self.assertEqual(len(report["p06_package_inventory"]), 1)
            package = report["p06_package_inventory"][0]
            self.assertFalse(package["request_or_price_file_present_by_name"])
            self.assertEqual(len(report["archives_scanned"]), 1)
            self.assertIn("p06/issues.jsonl", report["archives_scanned"][0]["matched_members"])
            # Found patch with wrong bytes must fail closed.
            self.assertIn("combined patch found but expected SHA-256 does not match",
                          report["checks"])
            text = recon.markdown(report)
            self.assertIn(recon.SCHEMA, text)
            self.assertIn("P06 package inventory", text)

    def test_archive_with_request_member_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive_path = root / "Brazzy365_Handover.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("agent2/original_requests.jsonl", "{}")
            report = recon.analyze([root], max_depth=3)
            self.assertTrue(any("original_requests.jsonl" in member
                                for item in report["archives_scanned"]
                                for member in item["matched_members"]))

    def test_loopback_guard_rejects_remote_database(self):
        with self.assertRaises(SystemExit):
            recon._assert_loopback("postgresql://postgres@db.example.com:5432/db")
        recon._assert_loopback("postgresql://postgres@127.0.0.1:55441/railway_restore")


if __name__ == "__main__":
    unittest.main()
