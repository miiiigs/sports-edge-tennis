"""Synthetic regression tests for the December 18 complete comparison."""
from __future__ import annotations

import sys
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/validation"))

import dec17_integrated_selection_scorecard as score  # noqa: E402
import dec18_complete_predictive_comparison as comparison  # noqa: E402
from sports_edge_tennis.manager.consensus import evaluate_consensus  # noqa: E402


PLAYERS = ["synthetic-a", "synthetic-b"]


def _issue(fid, *, a1=("1", "0.80"), a2=("1", "0.78"), a3_abstain=True,
           as_of="2026-11-15T01:00:00Z", locked_at="2026-11-15T01:01:00Z",
           run_id=3):
    votes = {
        score.A1: ({"status": "PREDICTED", "side": int(a1[0]), "confidence": a1[1]}
                   if a1 else {"status": "ABSTAINED", "reason": "UNKNOWN_SURFACE"}),
        score.A2: ({"status": "PREDICTED", "side": int(a2[0]), "confidence": a2[1]}
                   if a2 else {"status": "ABSTAINED", "reason": "INSUFFICIENT_HISTORY"}),
        score.A3: ({"status": "ABSTAINED", "reason": "INSUFFICIENT_MATCHUP_SUPPORT"}
                   if a3_abstain else {"status": "PREDICTED", "side": 1, "confidence": "0.70"}),
    }
    frozen = {agent: score.vote(agent, body) for agent, body in votes.items()}
    result = evaluate_consensus(
        tuple(frozen.values()), match_id=fid, prediction_run_id=run_id,
        policy=score.POLICY, as_of=score.ts(as_of))
    stored = {
        "status": result.manager_status,
        "reason": result.reason_code,
        "side": result.selected_side,
        "confidence": (str(result.consensus_probability)
                       if result.consensus_probability is not None else None),
    }
    return {
        "fixture_id": fid, "players": PLAYERS, "run_id": run_id,
        "policy_version": "v1", "as_of": as_of, "locked_at": locked_at,
        "votes": votes, "stored_manager": stored,
    }


def _roster(fid, start="2026-11-15T03:00:00Z", tour="CHALLENGER"):
    return {"fixture_id": fid, "players": PLAYERS, "scheduled_start": start, "tour": tour}


def _grade(fid, winner=1, status="COMPLETED", known_at="2026-11-15T04:00:00Z"):
    return {"fixture_id": fid, "players": PLAYERS, "status": status,
            "winner_side": winner, "known_at": known_at}


class ComparisonSyntheticTests(unittest.TestCase):
    def build(self):
        roster = {
            1: _roster(1), 2: _roster(2), 3: _roster(3), 4: _roster(4),
            5: _roster(5), 6: _roster(6, start="2026-11-15T01:10:00Z"),
        }
        issues = {
            1: _issue(1, a1=("1", "0.80"), a2=("1", "0.78")),
            2: _issue(2, a1=("1", "0.61"), a2=("1", "0.60")),
            3: _issue(3, a1=("1", "0.70"), a2=("2", "0.70")),
            4: _issue(4, a1=("1", "0.70"), a2=None),
            5: _issue(5, a1=("2", "0.75"), a2=("2", "0.74")),
            6: _issue(6, a1=("1", "0.90"), a2=("1", "0.89")),
        }
        grades = {
            1: _grade(1, 1),
            2: _grade(2, 2),
            3: _grade(3, 1),
            4: _grade(4, 2),
            5: _grade(5, None, status="CANCELLED"),
            # fixture 6 excluded by late lock even though a grade exists
            6: _grade(6, 1),
        }
        return comparison.analyze(roster, issues, grades)

    def test_population_and_checks(self):
        report = self.build()
        self.assertEqual(report["population"]["roster"], 6)
        self.assertEqual(report["population"]["eligible"], 5)
        self.assertEqual(report["population"]["eligible_excluded_late_lock"], 1)
        self.assertEqual(report["population"]["completed_eligible"], 4)
        self.assertEqual(report["checks"], [])

    def test_manager_and_abstention_accounting(self):
        report = self.build()
        manager = report["comparators"]["actual_manager_v1"]["selection_metrics"]
        self.assertEqual(manager["selected"], 3)
        self.assertEqual(manager["graded_completed"], 2)
        self.assertEqual(manager["correct"], 1)
        self.assertEqual(manager["ungraded_by_status"], {"CANCELLED": 1})
        reasons = report["selection_attribution"]["manager_reason_breakdown"]
        self.assertEqual(reasons["DIRECTIONAL_DISAGREEMENT"]["fixtures"], 1)
        self.assertEqual(reasons["TWO_OR_MORE_ABSTENTIONS"]["fixtures"], 1)
        self.assertEqual(reasons["NONE"]["fixtures"], 3)

    def test_probability_quality_and_selective_accuracy_are_separate(self):
        report = self.build()
        a1 = report["comparators"]["original_a1_surface_elo"]["probability_quality"]
        self.assertEqual(a1["issued"], 5)
        self.assertEqual(a1["graded_completed"], 4)
        self.assertEqual(a1["correct_direction"], 2)
        fixed = report["comparators"]["fixed_a1_threshold"]["selection_metrics"]
        # A1 confidence >= 0.692287 on fixtures 1,3,4,5
        self.assertEqual(fixed["selected"], 4)
        self.assertEqual(report["comparators"]["fixed_a1_threshold"]["probability_quality"]["issued"], 5)

    def test_equal_coverage_membership_and_sums(self):
        attr = self.build()["selection_attribution"]
        eq = attr["equal_coverage_a1_top_k"]
        self.assertEqual(eq["selected"], attr["equal_coverage_k"])
        for comp in attr["comparisons"].values():
            self.assertEqual(
                comp["shared_fixtures"] + comp["arm_only_fixtures"] +
                comp["baseline_only_fixtures"] + comp["neither_fixtures"], 5)
        self.assertEqual(attr["comparisons"]["actual_manager_vs_equal_coverage_a1"]["shared_fixtures"],
                         eq["shared_with_actual_manager"])

    def test_a3_zero_contribution_and_commercial_unavailable(self):
        report = self.build()
        self.assertEqual(report["a3_incremental"]["added"], 0)
        self.assertEqual(report["a3_incremental"]["removed"], 0)
        self.assertEqual(report["a3_incremental"]["with_a3_selected"],
                         report["a3_incremental"]["without_a3_selected"])
        self.assertIsNone(report["commercial"]["roi"])
        self.assertEqual(report["commercial"]["status"],
                         "UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES")
        self.assertEqual(report["unavailable_comparators"]["model_picks"]["status"],
                         "UNAVAILABLE_MISSING_EXECUTABLE_PRICE_EVIDENCE")
        self.assertIsNone(report["comparators"]["agent3_intransitivity"]["selection_metrics"]["accuracy"])

    def test_duplicate_orientation_and_cutoff_fail_closed(self):
        roster = {1: _roster(1), 2: _roster(2)}
        issues = {1: _issue(1), 2: _issue(2)}
        grades = {1: _grade(1), 2: _grade(2)}
        with self.assertRaisesRegex(ValueError, "membership"):
            comparison.analyze({1: _roster(1)}, issues, grades)
        bad = dict(issues)
        bad[1] = {**issues[1], "players": PLAYERS[::-1]}
        with self.assertRaisesRegex(ValueError, "orientation"):
            comparison.analyze(roster, bad, grades)
        late = dict(issues)
        late[1] = {**issues[1], "as_of": "2026-11-15T01:02:00Z"}
        with self.assertRaisesRegex(ValueError, "cutoff"):
            comparison.analyze(roster, late, grades)

    def test_markdown_has_required_sections(self):
        text = comparison.markdown(self.build())
        for heading in ("Comparator selection metrics", "Probability quality",
                        "Matched probability-quality comparisons",
                        "Selection attribution", "A2 recovery and A3",
                        "Commercial performance", "Unavailable comparators"):
            self.assertIn(heading, text)
        self.assertIn("All consistency checks passed", text)


if __name__ == "__main__":
    unittest.main()
