"""Regression: an exploratory probability does not turn an abstention into a vote."""
from ops.validation.a3_profile_historical_execution_20261125 import _blend_eligible_rows


def _row(**changes):
    row = {
        "match_id": 1, "run_id": 1, "qualifying": False,
        "status": "EXPERIMENTAL_PREDICTION",
        "a1_p": 0.70, "a2_p": 0.55, "p1": 0.62,
        "y": 1, "reason": None,
    }
    row.update(changes)
    return row


def test_numeric_weak_signal_abstention_is_not_a_blend_vote():
    predicted = _row()
    weak = _row(match_id=2, status="ABSTAINED", p1=0.51,
                reason="WEAK_SHRUNK_SIGNAL")
    missing = _row(match_id=3, status="ABSTAINED", p1=None)
    assert _blend_eligible_rows([predicted, weak, missing]) == [predicted]
    assert weak["p1"] == 0.51  # keep the exploratory score, never overwrite it


def test_paired_population_excludes_qualifying_and_missing_baseline():
    predicted = _row()
    assert _blend_eligible_rows([
        predicted, _row(match_id=2, qualifying=True),
        _row(match_id=3, a1_p=None), _row(match_id=4, a2_p=None),
        _row(match_id=5, p1=None),
    ]) == [predicted]


def test_no_predictions_produces_empty_intersection():
    assert _blend_eligible_rows([
        _row(status="ABSTAINED", p1=0.51),
        _row(status="ABSTAINED", p1=None),
    ]) == []
