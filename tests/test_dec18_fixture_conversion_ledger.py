"""Synthetic regression tests for the December 18 fixture conversion ledger."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/validation"))

import dec17_integrated_selection_scorecard as score  # noqa: E402
import dec18_fixture_conversion_ledger as ledger  # noqa: E402
from sports_edge_tennis.manager.consensus import evaluate_consensus  # noqa: E402


PLAYERS = ["synthetic-a", "synthetic-b"]


def _issue(fid):
    votes = {
        score.A1: {"status": "PREDICTED", "side": 1, "confidence": "0.80"},
        score.A2: {"status": "PREDICTED", "side": 1, "confidence": "0.78"},
        score.A3: {"status": "ABSTAINED", "reason": "UNKNOWN_SURFACE"},
    }
    frozen = {agent: score.vote(agent, body) for agent, body in votes.items()}
    result = evaluate_consensus(
        tuple(frozen.values()), match_id=fid, prediction_run_id=3,
        policy=score.POLICY, as_of=score.ts("2026-11-15T01:00:00Z"))
    return {
        "fixture_id": fid, "players": PLAYERS, "run_id": 3, "policy_version": "v1",
        "as_of": "2026-11-15T01:00:00Z", "locked_at": "2026-11-15T01:01:00Z",
        "votes": votes,
        "stored_manager": {
            "status": result.manager_status, "reason": result.reason_code,
            "side": result.selected_side,
            "confidence": str(result.consensus_probability),
        },
    }


class LedgerSyntheticTests(unittest.TestCase):
    def test_p06_ledger_preserves_every_fixture_and_missing_evidence(self):
        roster = {
            1: {"fixture_id": 1, "players": PLAYERS, "scheduled_start": "2026-11-15T03:00:00Z", "tour": "CHALLENGER"},
            2: {"fixture_id": 2, "players": PLAYERS, "scheduled_start": "2026-11-15T03:00:00Z", "tour": "ATP_MAIN"},
        }
        issues = {1: _issue(1), 2: _issue(2)}
        grades = {1: {"fixture_id": 1, "players": PLAYERS, "status": "COMPLETED",
                      "winner_side": 1, "known_at": "2026-11-15T04:00:00Z"}}
        diagnostic = [{"match": "1", "run": "3", "cutoff": "2026-11-15T01:00:00Z",
                       "market": "", "first_lock": "", "binding": "unknown",
                       "fresh_pair": "unknown", "prediction": "4",
                       "observation_time_inferred": ""}]
        rows = ledger.build_p06_ledger(roster, issues, grades, diagnostic=diagnostic,
                                       survivors=[], direct=[], named=[])
        self.assertEqual(len(rows), 2)
        self.assertEqual({row["fixture_id"] for row in rows}, {1, 2})
        self.assertEqual(rows[0]["stage_9_bookmaker_acquisition_attempt"],
                         "DIAGNOSTIC_ARCHIVE_ROW_PRESENT")
        self.assertEqual(rows[1]["stage_9_bookmaker_acquisition_attempt"],
                         "NO_DIAGNOSTIC_FIXTURE_IN_ARCHIVE_NOT_ACQUISITION_PROOF")
        self.assertIn("NOT_MARKET_UNAVAILABLE",
                      rows[1]["stage_12_two_sided_price_availability"])
        self.assertEqual(rows[1]["stage_18_settlement"], "NO_GRADE_RECORD")
        self.assertEqual(ledger.validate_ledger(rows, expected_count=2,
                                                source_population="P06_FIXED_ROSTER"), [])
        dup = rows + [rows[0]]
        self.assertIn("duplicate fixture_id inflation detected",
                      ledger.validate_ledger(dup, expected_count=3,
                                             source_population="P06_FIXED_ROSTER"))

    def test_p06_late_lock_excluded_but_retained(self):
        roster = {1: {"fixture_id": 1, "players": PLAYERS,
                      "scheduled_start": "2026-11-15T01:10:00Z", "tour": "CHALLENGER"}}
        issues = {1: _issue(1)}
        rows = ledger.build_p06_ledger(roster, issues, {}, diagnostic=None,
                                       survivors=None, direct=None, named=None)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["stage_1_original_eligibility"], "EXCLUDED_LATE_LOCK")
        self.assertEqual(ledger.validate_ledger(rows, expected_count=1,
                                                source_population="P06_FIXED_ROSTER"), [])

    def test_product_ledger_numeric_true_and_impossible_lifecycle(self):
        base = {
            "match_id": "10", "roster_run_id": "1", "tour": "CHALLENGER",
            "tournament_name": "Synthetic", "surface": "HARD",
            "scheduled_start_at_utc": "2026-12-01T09:00:00Z",
            "match_version_id": "100", "a1_first_status": "PREDICTED",
            "a1_first_reason": "", "a2_first_status": "PREDICTED",
            "a2_first_reason": "", "a3_first_status": "ABSTAINED",
            "a3_first_reason": "UNKNOWN_SURFACE", "manager_first_status": "CONSENSUS",
            "manager_first_reason": "NONE", "manager_ever_consensus": "True",
            "manager_latest_status": "CONSENSUS", "manager_latest_reason": "NONE",
            "sharp_both_sides_open_snapshot": "True", "raw_odds_observation_rows": "4",
            "odds_bookmakers": "BET365:OFFERED,PINNACLE:SHARP",
            "decision_rows": "2", "bet_decision_rows": "1",
            "published_decision_rows": "1", "bet_and_published_decision_rows": "1",
            "latest_decision_status": "BET", "latest_decision_reason": "NONE",
            "delivery_event_rows": "0", "settlement_rows": "1",
            "settlement_statuses": "LOST", "first_unsupported_stage": "DELIVERY_RECEIPT_UNAVAILABLE",
            "first_unsupported_reason": "NO_RETAINED_INDIVIDUAL_DELIVERY_RECEIPT",
        }
        rows = ledger.build_product_ledger([base])
        self.assertEqual(rows[0]["stage_14_price_qualification"], "PRICE_QUALIFIED_BET")
        self.assertEqual(rows[0]["stage_15_final_model_picks_eligibility"],
                         "PUBLISHED_DECISION_PRESENT")
        self.assertEqual(rows[0]["stage_16_private_delivery"],
                         "DELIVERY_RECEIPT_UNAVAILABLE_NOT_ZERO_DELIVERY")
        self.assertEqual(ledger.validate_ledger(rows, expected_count=1,
                                                source_population="PRODUCT_ACCOUNT_67_FIXED_ROSTER"), [])
        impossible = {**base, "match_id": "11", "bet_decision_rows": "0",
                      "published_decision_rows": "1", "bet_and_published_decision_rows": "0"}
        bad_rows = ledger.build_product_ledger([impossible])
        problems = ledger.validate_ledger(
            bad_rows, expected_count=1,
            source_population="PRODUCT_ACCOUNT_67_FIXED_ROSTER")
        self.assertTrue(any("published decision without price-qualified BET" in item
                            for item in problems))

    def test_summary_has_denominator_and_waterfall(self):
        roster = {1: {"fixture_id": 1, "players": PLAYERS,
                      "scheduled_start": "2026-11-15T03:00:00Z", "tour": "CHALLENGER"}}
        rows = ledger.build_p06_ledger(roster, {1: _issue(1)}, {}, diagnostic=None,
                                       survivors=None, direct=None, named=None)
        summary = ledger.summarize(rows, source_population="P06_FIXED_ROSTER")
        self.assertEqual(summary["fixture_rows"], 1)
        self.assertEqual(summary["unique_fixture_ids"], 1)
        self.assertIn("stage_19_reconciliation", summary["waterfall"])
        self.assertEqual(summary["waterfall"]["stage_1_original_eligibility"], {"ELIGIBLE": 1})


if __name__ == "__main__":
    unittest.main()
