"""Synthetic tests for the December 22 operational conversion audit and enrichment."""
from __future__ import annotations

import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/validation"))

import dec18_fixture_conversion_ledger as ledger  # noqa: E402
import dec22_operational_conversion_audit as audit  # noqa: E402

START = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


def raw_row(raw_id: int, received: datetime) -> dict:
    return {
        "raw_odds_observation_id": raw_id,
        "received_at": received,
        "provider_event_id": "event",
        "payload_hash": f"hash-{raw_id}",
    }


def snapshot_row(raw_id: int | None, bookmaker: str = "PINNACLE",
                 source_system: str | None = None) -> dict:
    if source_system is None:
        source_system = "SHARP" if bookmaker == "PINNACLE" else "OFFERED"
    return {"raw_odds_observation_id": raw_id, "bookmaker": bookmaker,
            "source_system": source_system}


class OperationalAuditSyntheticTests(unittest.TestCase):
    def test_no_raw_rows_distinguishes_never_selected_and_attempt_unproven(self):
        never = audit.classify_fixture([], [], START, manager_ever_selected=False)
        self.assertEqual(
            never["stage_9_acquisition_attempt"],
            "NO_RAW_OBSERVATION_RETAINED_MANAGER_NEVER_SELECTED_NOT_ACQUISITION_PROOF")
        attempted = audit.classify_fixture([], [], START, manager_ever_selected=True)
        self.assertEqual(
            attempted["stage_9_acquisition_attempt"],
            "NO_RAW_OBSERVATION_RETAINED_ACQUISITION_ATTEMPT_NOT_PROVEN")
        self.assertEqual(attempted["stage_10_http_parsing_outcome"],
                         "NO_RAW_RESPONSE_RETAINED_REQUEST_LEDGER_NOT_FIXTURE_LINKABLE")
        self.assertEqual(attempted["stage_11_bookmaker_mapping"],
                         "NO_BOOKMAKER_MAPPING_OBSERVED")

    def test_all_raw_normalized_reports_mapped_bookmakers(self):
        result = audit.classify_fixture(
            [raw_row(1, START.replace(hour=7)), raw_row(2, START.replace(hour=7))],
            [snapshot_row(1, "PINNACLE"), snapshot_row(2, "BET365")],
            START, manager_ever_selected=True)
        self.assertEqual(result["stage_9_acquisition_attempt"], "RAW_OBSERVATION_RETAINED")
        self.assertEqual(result["stage_10_http_parsing_outcome"], "ALL_RETAINED_RAW_NORMALIZED")
        self.assertEqual(result["stage_11_bookmaker_mapping"],
                         "MAPPED_BOOKMAKERS:BET365:OFFERED,PINNACLE:SHARP")
        self.assertEqual(result["unmatched_raw_rows"], 0)

    def test_pre_start_unmatched_is_defect_not_unavailability(self):
        result = audit.classify_fixture(
            [raw_row(1, START.replace(hour=7)), raw_row(2, START.replace(hour=7, minute=30))],
            [snapshot_row(1)], START, manager_ever_selected=True)
        self.assertEqual(result["pre_start_unmatched_raw_rows"], 1)
        self.assertEqual(result["stage_10_http_parsing_outcome"],
                         "PRE_START_UNMATCHED_RAW_ROWS_PARSING_OR_MAPPING_DEFECT:1")
        self.assertEqual(result["stage_11_bookmaker_mapping"],
                         "MAPPING_OR_PARSER_DEFECT_PRESENT")

    def test_post_start_unmatched_is_inadmissible_not_pre_start_defect(self):
        result = audit.classify_fixture(
            [raw_row(1, START.replace(hour=7)), raw_row(2, START.replace(minute=3))],
            [snapshot_row(1, "PINNACLE")], START, manager_ever_selected=True)
        self.assertEqual(result["pre_start_unmatched_raw_rows"], 0)
        self.assertEqual(result["post_start_unmatched_raw_rows"], 1)
        self.assertEqual(result["stage_10_http_parsing_outcome"],
                         "RETAINED_RAW_NORMALIZED_POST_START_ROWS_NOT_ADMISSIBLE:1")
        self.assertEqual(result["stage_11_bookmaker_mapping"],
                         "MAPPED_BOOKMAKERS:PINNACLE:SHARP")

    def test_boundary_at_scheduled_start_is_post_start(self):
        result = audit.classify_fixture(
            [raw_row(1, START)], [], START, manager_ever_selected=True)
        self.assertEqual(result["post_start_unmatched_raw_rows"], 1)
        self.assertEqual(result["pre_start_unmatched_raw_rows"], 0)

    def test_enrichment_updates_ledger_without_inventing_other_fields(self):
        row = {
            "fixture_id": 5,
            "stage_9_bookmaker_acquisition_attempt": "ORIGINAL",
            "stage_10_http_parsing_outcome": "ORIGINAL",
            "stage_11_bookmaker_mapping": "ORIGINAL",
        }
        enrichment = {
            "5": {
                "raw_rows": 2,
                "unmatched_raw_rows": 0,
                "stage_9_acquisition_attempt": "RAW_OBSERVATION_RETAINED",
                "stage_10_http_parsing_outcome": "ALL_RETAINED_RAW_NORMALIZED",
                "stage_11_bookmaker_mapping": "MAPPED_BOOKMAKERS:PINNACLE:SHARP",
            }
        }
        applied = ledger.apply_operational_enrichment([row], enrichment)
        self.assertEqual(applied, 1)
        self.assertEqual(row["stage_10_http_parsing_outcome"],
                         "ALL_RETAINED_RAW_NORMALIZED")
        self.assertEqual(row["raw_observation_rows_from_audit"], 2)
        untouched = {"fixture_id": 6, "stage_9_bookmaker_acquisition_attempt": "ORIGINAL"}
        self.assertEqual(ledger.apply_operational_enrichment([untouched], enrichment), 0)
        self.assertEqual(untouched["stage_9_bookmaker_acquisition_attempt"], "ORIGINAL")

    def test_loopback_guard_rejects_remote_database(self):
        with self.assertRaises(SystemExit):
            audit._assert_loopback("postgresql://user@db.example.com:5432/tennis")
        audit._assert_loopback("postgresql://postgres@127.0.0.1:55441/railway_restore")
        audit._assert_loopback("postgresql://postgres@localhost:5432/db")

    def test_markdown_contains_checks(self):
        report = {
            "schema": audit.SCHEMA,
            "source_csv_sha256": "abc",
            "raw_linkage": {"fixtures_with_raw_observations": 1},
            "stage_10_classification_counts": {"ALL_RETAINED_RAW_NORMALIZED": 1},
            "request_ledger_counts_20261201": {"SUCCESS|200|": 1},
            "checks": [],
        }
        text = audit.markdown(report)
        self.assertIn(audit.SCHEMA, text)
        self.assertIn("All consistency checks passed.", text)


if __name__ == "__main__":
    unittest.main()
