"""Pure report-binding checks; retained native inputs are explicitly synthetic."""
import base64
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "src/sports_edge_tennis/live/genuine_forecast_evidence.py"
spec = importlib.util.spec_from_file_location("review_forecast_evidence", MODULE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
inspect = module.inspect_forecast_evidence
NATIVE = json.loads((Path(__file__).parent / "fixtures/native_originals_reference.json").read_text())
assert NATIVE["classification"] == "CONTROLLED_SYNTHETIC_LOCAL"


def native_case(index=0):
    reference = deepcopy(NATIVE["originals"][index])
    raw = base64.b64decode(reference["payload_b64"])
    record = json.loads(raw)
    fixture = json.loads(record["fixture_json"])
    frozen = dict(
        canonical_match_id=record["canonical_match_id"],
        canonical_match_version_id=fixture["match_version_id"],
        player_1_canonical_id=fixture["player_1_id"],
        player_2_canonical_id=fixture["player_2_id"],
        scheduled_start_utc=record["scheduled_start_at_utc"],
    )
    return raw, record, reference, frozen


def rehash(record, reference):
    raw = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    reference = {**reference, "payload_sha256": hashlib.sha256(raw).hexdigest(),
                 "payload_b64": base64.b64encode(raw).decode()}
    return raw, reference


class ForecastBindingTests(unittest.TestCase):
    def assert_unqualified(self, report):
        for key in ("first_issue_verified", "independent_receipt_verified",
                    "reference_custody_verified", "eligible_for_activation_evidence"):
            self.assertIs(report[key], False)

    def test_legacy_latest_or_unrelated_rows_are_not_called_original(self):
        raw = json.dumps({"manager_consensus": [
            {"match_id": 4242, "prediction_run_id": 100, "manager_status": "NO_BET"},
            {"match_id": 4242, "prediction_run_id": 101, "manager_status": "CONSENSUS"},
            {"match_id": 9000, "prediction_run_id": 999, "manager_status": "CONSENSUS"},
        ]}).encode()
        report = inspect(raw, frozen_fixture={"canonical_match_id": 4242})
        self.assertEqual(report["status"], "UNVERIFIED_IMPORTED_ARTIFACT")
        self.assertIsNone(report["selected_manager"])
        self.assert_unqualified(report)

    def test_native_packet_without_reference_is_not_a_verified_original(self):
        raw, record, reference, frozen = native_case()
        record["independent_receipt_verified"] = True
        raw, reference = rehash(record, reference)
        report = inspect(raw, frozen_fixture=frozen)
        self.assertIsNone(report["selected_manager"])
        self.assert_unqualified(report)

    def test_two_retained_native_originals_bind_structurally_only(self):
        for i in range(len(NATIVE["originals"])):
            with self.subTest(native_index=i):
                raw, record, reference, frozen = native_case(i)
                report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
                self.assertEqual(report["status"], "STRUCTURALLY_BOUND_TO_REFERENCED_RECORD")
                self.assertEqual(report["issues"], [])
                self.assertTrue(report["structural_binding_verified"])
                self.assertEqual(report["selected_manager"], json.loads(record["manager_json"][0]))
                self.assert_unqualified(report)

    def test_even_whitespace_change_fails_original_byte_reference(self):
        raw, _, reference, frozen = native_case()
        report = inspect(raw + b" ", frozen_fixture=frozen, original_reference=reference)
        self.assertIn("ORIGINAL_BYTES_REFERENCE_MISMATCH", report["issues"])
        self.assertIsNone(report["selected_manager"])

    def test_wrong_frozen_fixture_is_not_selected(self):
        raw, _, reference, frozen = native_case()
        frozen["canonical_match_id"] += 1000
        report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
        self.assertIn("ORIGINAL_FIXTURE_REFERENCE_MISMATCH", report["issues"])
        self.assertIsNone(report["selected_manager"])

    def test_wrong_referenced_run_is_not_selected(self):
        raw, _, reference, frozen = native_case()
        reference["prediction_run_id"] += 1000
        report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
        self.assertIn("ORIGINAL_RUN_REFERENCE_MISMATCH", report["issues"])
        self.assertIsNone(report["selected_manager"])

    def test_rehashed_manager_for_other_fixture_is_not_selected(self):
        raw, record, reference, frozen = native_case()
        manager = json.loads(record["manager_json"][0]); manager["match_id"] += 500
        record["manager_json"][0] = json.dumps(manager)
        raw, reference = rehash(record, reference)
        report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
        self.assertIn("MANAGER_FIXTURE_RUN_MISMATCH", report["issues"])
        self.assertIsNone(report["selected_manager"])
        self.assert_unqualified(report)

    def test_rehashed_later_manager_is_not_selected(self):
        raw, record, reference, frozen = native_case()
        manager = json.loads(record["manager_json"][0])
        manager["as_of"] = (datetime.fromisoformat(record["original_issued_at_utc"])
                            + timedelta(seconds=1)).isoformat()
        record["manager_json"][0] = json.dumps(manager)
        raw, reference = rehash(record, reference)
        report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
        self.assertIn("MANAGER_AFTER_ORIGINAL_ISSUE", report["issues"])
        self.assertIsNone(report["selected_manager"])

    def test_reversed_frozen_participants_are_not_selected(self):
        raw, _, reference, frozen = native_case()
        frozen["player_1_canonical_id"], frozen["player_2_canonical_id"] = (
            frozen["player_2_canonical_id"], frozen["player_1_canonical_id"])
        report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
        self.assertIn("FROZEN_PARTICIPANT_ORIENTATION_MISMATCH", report["issues"])
        self.assertIsNone(report["selected_manager"])

    def test_frozen_version_and_schedule_are_checked(self):
        for field in ("canonical_match_version_id", "scheduled_start_utc"):
            with self.subTest(field=field):
                raw, _, reference, frozen = native_case()
                if field.endswith("id"):
                    frozen[field] += 1
                else:
                    frozen[field] = (datetime.fromisoformat(frozen[field])
                                     + timedelta(minutes=1)).isoformat()
                report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
                self.assertIsNone(report["selected_manager"])
                self.assertTrue(report["issues"])

    def test_reference_issue_clock_must_match(self):
        raw, _, reference, frozen = native_case()
        reference["issued_at"] = (datetime.fromisoformat(reference["issued_at"])
                                  + timedelta(seconds=1)).isoformat()
        report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
        self.assertIn("ORIGINAL_ISSUE_CLOCK_REFERENCE_MISMATCH", report["issues"])
        self.assertIsNone(report["selected_manager"])

    def test_missing_fields_naive_clock_or_boolean_id_stay_unverified(self):
        for change in (lambda r: r.pop("issued_at"),
                       lambda r: r.update(issued_at="2026-12-14T08:00:00"),
                       lambda r: r.update(prediction_run_id=True)):
            raw, _, reference, frozen = native_case()
            change(reference)
            report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
            self.assertIsNone(report["selected_manager"])
            self.assertFalse(report["structural_binding_verified"])
            self.assert_unqualified(report)

    def test_duplicate_keys_or_nonfinite_json_stay_unverified(self):
        for raw in (b'{"schema": "x", "schema": "y"}', b'{"probability": NaN}'):
            report = inspect(raw, frozen_fixture={})
            self.assertEqual(report["issues"], ["INVALID_FORECAST_JSON"])
            self.assertIsNone(report["selected_manager"])

    def test_missing_native_manager_never_falls_back_to_latest_legacy_row(self):
        raw, record, reference, frozen = native_case()
        record.pop("manager_json")
        record["manager_consensus"] = [{"prediction_run_id": 999, "manager_status": "CONSENSUS"}]
        raw, reference = rehash(record, reference)
        report = inspect(raw, frozen_fixture=frozen, original_reference=reference)
        self.assertIsNone(report["selected_manager"])
        self.assertIn("INCOMPLETE_OR_INVALID_NATIVE_ORIGINAL_REFERENCE", report["issues"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
