"""Synthetic regression tests; no private P06 rows or supplier inputs."""
import importlib.util
import sys
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

# Accommodate the repository layout and the standalone local acceptance layout.
here = Path(__file__).resolve().parent
path = here / "dec17_integrated_selection_scorecard.py"
if not path.exists():
    path = here.parent / "ops/validation/dec17_integrated_selection_scorecard.py"
spec = importlib.util.spec_from_file_location("dec17_integrated_selection_scorecard", path)
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)

class ScorecardTests(unittest.TestCase):
    def test_duplicate_id_rejected(self):
        with self.assertRaises(ValueError):
            mod.index_unique([{"fixture_id":1},{"fixture_id":1}])

    def test_malformed_bool_id_rejected(self):
        with self.assertRaises(ValueError):
            mod.index_unique([{"fixture_id":True}])

    def test_digest_fail_closed(self):
        with TemporaryDirectory() as d:
            p = Path(d)/"roster.jsonl"
            p.write_text('{"fixture_id": 1}\n')
            with self.assertRaisesRegex(ValueError,"digest mismatch"):
                mod.load_bound(p)

    def test_abstained_numerical_ballot_rejected(self):
        with self.assertRaises(ValueError):
            mod.vote(mod.A2,{"status":"ABSTAINED","confidence":"0.7"})

    def test_nan_rejected(self):
        with self.assertRaises(ValueError):
            mod.vote(mod.A1,{"status":"PREDICTED","side":1,"confidence":"NaN"})

    def test_explicit_abstention_fallback(self):
        votes={mod.A1:mod.vote(mod.A1,{"status":"PREDICTED","side":2,"confidence":"0.7"}),
               mod.A2:mod.vote(mod.A2,{"status":"ABSTAINED","reason":"UNKNOWN_SURFACE"}),
               mod.A3:mod.vote(mod.A3,{"status":"ABSTAINED","reason":"UNKNOWN_SURFACE"})}
        self.assertEqual(mod.research_picks(votes)["fixed_raw_fallback"],mod.Pick(2,Decimal("0.7")))
        del votes[mod.A2]
        with self.assertRaises(ValueError):
            mod.research_picks(votes)

    def test_exact_threshold_and_tie(self):
        self.assertEqual(mod.threshold_pick(Decimal("0.6478905"),mod.FALLBACK_FLOOR).side,1)
        self.assertIsNone(mod.threshold_pick(Decimal("0.647890499999999999"),mod.FALLBACK_FLOOR))
        self.assertIsNone(mod.threshold_pick(Decimal("0.5"),Decimal("0.5")))

    def test_cutoff_and_noncompletion(self):
        lock = datetime(2026,11,13,tzinfo=UTC)
        grade={"status":"COMPLETED","winner_side":1,"known_at":"2026-11-14T00:00:00Z"}
        self.assertEqual(mod.present_grade(grade,lock),1)
        self.assertIsNone(mod.present_grade({**grade,"status":"RETIRED"},lock))
        self.assertIsNone(mod.present_grade({**grade,"known_at":lock.isoformat()},lock))
        self.assertIsNone(mod.present_grade({**grade,"known_at":"2026-12-13T00:00:01Z"},lock))
        self.assertIsNone(mod.present_grade(None,lock))

    def test_shared_flip_and_added_removed_account(self):
        p1,p2 = mod.Pick(1,Decimal("0.7")),mod.Pick(2,Decimal("0.7"))
        rows=[
            {"stored_manager":p1,"alt":p2,"winner":2,"manager_reason":"NONE"},
            {"stored_manager":None,"alt":p1,"winner":1,"manager_reason":"DIRECTIONAL_DISAGREEMENT"},
            {"stored_manager":p1,"alt":None,"winner":1,"manager_reason":"NONE"},
            {"stored_manager":None,"alt":p1,"winner":None,"manager_reason":"TWO_OR_MORE_ABSTENTIONS"},
            {"stored_manager":None,"alt":None,"winner":2,"manager_reason":"DIRECTIONAL_DISAGREEMENT"},
        ]
        r=mod.compare(rows,"alt")
        self.assertEqual(r["net_selected"],1)
        self.assertEqual(r["net_correct"],1)
        self.assertEqual(r["shared_wrong_to_right"],1)
        self.assertEqual(r["added"]["comparison"]["ungraded_selected"],1)
        self.assertEqual(r["removed"]["baseline"]["correct"],1)
        self.assertEqual(mod.score(rows,"alt")["graded_completed"],2)

    def test_native_v1_replay_and_zero_commercial_claim(self):
        start="2026-11-15T07:00:00Z"
        players=["synthetic1","synthetic2"]
        roster={1:{"fixture_id":1,"players":players,"scheduled_start":start,"tour":"CHALLENGER"}}
        base={"fixture_id":1,"players":players,"run_id":1,"policy_version":"v1","as_of":"2026-11-15T05:40:00Z","locked_at":"2026-11-15T05:45:00Z",
              "votes":{mod.A1:{"status":"PREDICTED","side":1,"confidence":"0.7"},
                       mod.A2:{"status":"PREDICTED","side":1,"confidence":"0.72"},
                       mod.A3:{"status":"ABSTAINED","reason":"UNKNOWN_SURFACE"}},
              "stored_manager":{"status":"CONSENSUS","side":1,"confidence":"0.71","reason":"NONE"}}
        grade={1:{"fixture_id":1,"players":players,"status":"COMPLETED","winner_side":1,"known_at":"2026-11-15T09:00:00Z"}}
        r=mod.analyze(roster,{1:base},grade)
        self.assertEqual(r["native_replay_all_original_issues"]["status_reason_side_mismatches"],0)
        self.assertEqual(r["native_replay_all_original_issues"]["selected_confidence_mismatches_exact_decimal"],0)
        self.assertEqual(r["subsets"]["all"]["arms"]["native_v1_replay"]["correct"],1)
        self.assertIsNone(r["product_stages"]["roi"])
        self.assertIsNone(r["product_stages"]["delivery"])
        r2=mod.analyze(roster,{1:{**base,"locked_at":"2026-11-15T06:45:00Z"}},grade)
        self.assertEqual(r2["population"]["eligible"],0)
        with self.assertRaisesRegex(ValueError,"orientation"):
            mod.analyze(roster,{1:{**base,"players":players[::-1]}},grade)
        with self.assertRaisesRegex(ValueError,"cutoff"):
            mod.analyze(roster,{1:{**base,"as_of":"2026-11-15T06:00:00Z"}},grade)

if __name__=="__main__":
    unittest.main()
