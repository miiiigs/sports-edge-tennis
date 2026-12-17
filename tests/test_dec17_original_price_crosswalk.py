"""Synthetic original-time join tests; never upload retained company rows."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops/validation"))
import dec17_original_price_crosswalk as crosswalk
import dec17_integrated_selection_scorecard as score

PLAYERS = ["synthetic-a", "synthetic-b"]
ISSUE = {
    "fixture_id": 1, "players": PLAYERS, "run_id": 3,
    "as_of": "2026-11-15T01:00:00Z", "locked_at": "2026-11-15T01:01:00Z",
    "votes": {score.A1: {"status":"PREDICTED","side":1,"confidence":"0.72"},
              score.A2: {"status":"PREDICTED","side":1,"confidence":"0.70"},
              score.A3: {"status":"ABSTAINED"}},
    "stored_manager": {"status":"CONSENSUS","side":1,"confidence":"0.71","reason":"NONE"},
}
DIAG = {
    "match": "1", "run": "3", "cutoff": ISSUE["as_of"], "market": "",
    "first_lock": "", "binding": "unknown", "fresh_pair": "unknown", "prediction": "4",
    "observation_time_inferred": "",
}
ROSTER = {1: {"players": PLAYERS,"scheduled_start":"2026-11-15T03:00:00Z","tour":"ATP_MAIN"}}
GRADE = {1: {"players": PLAYERS,"status":"COMPLETED","winner_side":1,"known_at":"2026-11-15T04:00:00Z"}}


class CrosswalkTest(unittest.TestCase):
    def test_missing_diag_not_market_unavailable(self):
        self.assertEqual(crosswalk.classify_price(ISSUE, None), ("no_diagnostic_fixture", False, False))

    def test_same_issue_missing_composite(self):
        self.assertEqual(crosswalk.classify_price(ISSUE, DIAG),
                         ("same_run_and_cutoff_no_composite", True, True))

    def test_later_run_same_fixture_not_original(self):
        self.assertEqual(crosswalk.classify_price(ISSUE, {**DIAG, "run":"8"}),
                         ("other_run_or_cutoff_no_composite", False, True))

    def test_same_run_different_cutoff_not_original(self):
        stage, run, cutoff = crosswalk.classify_price(ISSUE, {**DIAG,"cutoff":"2026-11-15T02:00:00Z"})
        self.assertEqual((stage,run,cutoff), ("other_run_or_cutoff_no_composite", True, False))

    def test_later_composite_never_bound(self):
        stage, _, _ = crosswalk.classify_price(ISSUE, {**DIAG, "market":"0.7",
                                                       "observation_time_inferred":"2026-11-15T02:00:00Z"})
        self.assertEqual(stage, "composite_after_original_lock")

    def test_earlier_composite_also_not_executable(self):
        stage, _, _ = crosswalk.classify_price(ISSUE, {**DIAG, "market":"0.7",
                                                       "observation_time_inferred":"2026-11-15T00:00:00Z"})
        self.assertEqual(stage, "composite_unbound_or_clock_unknown")

    def test_archive_integrity_and_unique_identity(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"november.csv"
            p.write_text("tampered")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                crosswalk.csv_rows(p)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            crosswalk.unique_by_id([DIAG, DIAG],"match")

    def test_later_publication_is_not_original_delivery_or_return(self):
        result = crosswalk.analyze(ROSTER, {1:ISSUE}, GRADE, [DIAG],
            [{"match_id":"1","prediction_id":"4"}],
            [{"match_id":"1","status":"BET","as_of":"2026-11-15T02:00:00Z",
              "published_at":"2026-11-15T02:02:00Z"}],
            [{"canonical_match_id_production":1,"bookmaker":"synthetic","prices":{"PLAYER_1":2,"PLAYER_2":2}}])
        row=result["groups"]["eligible"]["arms"]["fixed_raw_fallback"]
        self.assertEqual(row["fixtures"],1)
        self.assertEqual(row["correct"],1)
        self.assertEqual(row["direct_rows_published_later_than_lock"],1)
        self.assertEqual(row["survivor_same_diagnostic_prediction"],1)
        self.assertEqual(row["named_isolated_fixture"],1)
        self.assertEqual(row["original_executable_price_rows_established_from_supplied_sources"],0)
        for field in ("original_qualification_count","original_publication_count","original_delivery_count","commercial_return"):
            self.assertIsNone(row[field])

    def test_paired_probability_population_not_selected_population(self):
        issue = {**ISSUE, "votes": {**ISSUE["votes"],
                 score.A1: {"status":"PREDICTED","side":1,"confidence":"0.61"},
                 score.A2: {"status":"PREDICTED","side":1,"confidence":"0.63"}}}
        r = crosswalk.analyze(ROSTER,{1:issue},GRADE,[],[],[],[])
        block = r["groups"]["eligible"]
        self.assertEqual(block["arms"]["fixed_raw_fallback"]["fixtures"], 0)
        matched = block["matched_probability_scores"]["both_agents_predicted"]
        self.assertEqual(matched["scores"]["p_a1"]["n"], 1)
        self.assertEqual(matched["scores"]["p_raw_fallback"]["n"], 1)
        self.assertLess(matched["raw_fallback_minus_a1_brier"], 0)
        self.assertLess(matched["raw_fallback_minus_a1_log_loss"], 0)

    def test_excluded_late_lock_does_not_inflate_denominator(self):
        result=crosswalk.analyze({1:{**ROSTER[1],"scheduled_start":"2026-11-15T01:25:00Z"}},
                                  {1:ISSUE}, GRADE, [DIAG],[],[],[])
        self.assertEqual(result["groups"]["retained_all"]["population"]["fixtures"],1)
        self.assertEqual(result["groups"]["eligible"]["population"]["fixtures"],0)

    def test_identity_and_cutoff_conflict_fail_closed(self):
        with self.assertRaisesRegex(ValueError,"participants"):
            crosswalk.analyze(ROSTER,{1:{**ISSUE,"players":PLAYERS[::-1]}},GRADE,[],[],[],[])
        with self.assertRaisesRegex(ValueError,"cutoff"):
            crosswalk.analyze(ROSTER,{1:{**ISSUE,"as_of":"2026-11-15T01:02:00Z"}},GRADE,[],[],[],[])


if __name__ == "__main__":
    unittest.main()
