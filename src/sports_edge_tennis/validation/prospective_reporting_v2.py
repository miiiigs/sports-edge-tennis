"""Supplementary reporting checkpoint, without changing frozen V1 policy.

Brian requested 100, 200, 300, 600 and 1000 settled predictions.
These descriptive reporting thresholds do not alter candidate selection,
independent evidence requirements or promotion criteria.
"""
from sports_edge_tennis.validation.prospective_policy_registry import CHECKPOINTS as V1_CHECKPOINTS

VERSION = "BRIAN_PROSPECTIVE_CHECKPOINT_REPORT_V2"
REQUESTED_CHECKPOINTS = (100, 200, 300, 600, 1000)
REPORTING_CHECKPOINTS = tuple(sorted(set(V1_CHECKPOINTS) | set(REQUESTED_CHECKPOINTS)))


def report_progress(*, descriptive_settled: int, independently_qualified_settled: int | None = None):
    if type(descriptive_settled) is not int or descriptive_settled < 0:
        raise ValueError("invalid descriptive count")
    if independently_qualified_settled is not None and (
        type(independently_qualified_settled) is not int
        or not 0 <= independently_qualified_settled <= descriptive_settled
    ):
        raise ValueError("invalid independently qualified count")
    return {
        "version": VERSION,
        "progress": [
            {"target": target, "descriptive_count": descriptive_settled,
             "descriptive_count_reached": descriptive_settled >= target,
             "independent_qualified_count": independently_qualified_settled,
             "independent_count_reached": None if independently_qualified_settled is None
                else independently_qualified_settled >= target}
            for target in REPORTING_CHECKPOINTS
        ],
        "activation_eligible": False,
    }
