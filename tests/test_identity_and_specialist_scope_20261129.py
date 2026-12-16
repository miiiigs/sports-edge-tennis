"""Arithmetic acceptance of the committed identity and specialist audit."""
import json
from pathlib import Path
from math import isclose

ROOT=Path(__file__).resolve().parents[1]/"docs/research/evidence"

def test_identity_population_and_pairwise_counts():
    a=json.loads((ROOT/"identity_and_specialist_scope_20261129.json").read_text())
    assert a["slot_census"]["slots"]==7552
    assert sum(a["slot_census"]["status"].values())==7552
    for group in a["settled_history_effect"].values():
        assert group["slots"]==2*group["fixtures"]
        assert group["history_count_increased"]+group["history_count_decreased"]+group["history_count_unchanged"]==group["slots"]
        assert group["zero_to_positive"]<=group["original_zero"]
    assert a["settled_history_effect"]["ALL"]["fixtures"]==3223
    assert a["settled_history_effect"]["STRICT_SCHEDULED"]["fixtures"]==3202
    for cohort in a["agent2_paired_cohorts"].values():
        assert sum(cohort[k] for k in ("both_correct","a1_only_correct","a2_only_correct","both_wrong"))==cohort["n"]
        assert isclose(cohort["double_fault"],cohort["both_wrong"]/cohort["n"])
    assert a["can_promote"] is False
