from sports_edge_tennis.validation.prospective_reporting_v2 import report_progress
from sports_edge_tennis.validation.prospective_policy_registry import CHECKPOINTS


def test_supplementary_checkpoint_does_not_modify_frozen_registry():
    assert CHECKPOINTS == (25,50,100,300,600,1000,1500,2000)
    result = report_progress(descriptive_settled=200)
    row = next(row for row in result["progress"] if row["target"] == 200)
    assert row["descriptive_count_reached"] is True
    assert row["independent_count_reached"] is None
    assert not result["activation_eligible"]
