from datetime import UTC, datetime
from decimal import Decimal

import pytest

from sports_edge_tennis.validation.recent_product_account import (
    A1, A2, A3, build_account, oriented_p1,
)

AS_OF = datetime(2026, 12, 15, 15, 5, 46, tzinfo=UTC)
FIRST_AT = datetime(2026, 12, 12, 16, 8, 14, tzinfo=UTC)
START = datetime(2026, 12, 14, 4, 0, tzinfo=UTC)


def _prediction(agent, status="PREDICTED", side=1, probability=Decimal("0.60"),
                reason=None):
    return {
        "prediction_id": {"AGENT_1_SURFACE_ELO": 1,
                          "AGENT_2_HIERARCHICAL_MARKOV": 2,
                          "AGENT_3_INTRANSITIVITY": 3}[agent],
        "agent_code": agent, "prediction_status": status,
        "selection_side": side if status == "PREDICTED" else None,
        "win_probability": probability if status == "PREDICTED" else None,
        "abstain_reason_code": reason,
    }


def _manager(status="CONSENSUS", side=2, probability=Decimal("0.70"),
             reason="NONE"):
    return {
        "manager_consensus_result_id": 10, "manager_status": status,
        "selected_side": side if status == "CONSENSUS" else None,
        "consensus_probability": probability if status == "CONSENSUS" else None,
        "reason_code": reason,
    }


def _detail(*, observation=None, decisions=(), latest_run=3436):
    return {
        "match_version": {
            "match_version_id": 55, "player_1_id": 1, "player_2_id": 2,
            "match_start_at": START, "tour_scope": "CHALLENGER",
            "qualifying_flag": False, "round_code": "R32",
        },
        "first_predictions": [
            _prediction(A1, side=1, probability=Decimal("0.600000")),
            _prediction(A2, side=2, probability=Decimal("0.400000")),
            _prediction(A3, status="ABSTAINED", reason="INSUFFICIENT_MATCHUP_SUPPORT"),
        ],
        "first_manager": _manager(),
        "roster_latest_run_id": latest_run,
        "roster_latest_predictions": [
            _prediction(A1, side=2, probability=Decimal("0.550000")),
        ],
        "roster_latest_manager": _manager(status="NO_BET", reason="NO_MODEL_EDGE"),
        "result_observation": observation,
        "decisions": list(decisions),
    }


def _roster_rows():
    return [
        {"prediction_run_id": 3435, "match_id": 100},
        {"prediction_run_id": 3436, "match_id": 101},
    ]


def _evaluations():
    return {
        100: [{"prediction_run_id": 3407, "prediction_finalized_at": FIRST_AT},
              {"prediction_run_id": 3435, "prediction_finalized_at": FIRST_AT}],
        101: [{"prediction_run_id": 3428, "prediction_finalized_at": FIRST_AT},
              {"prediction_run_id": 3436, "prediction_finalized_at": FIRST_AT}],
    }


def test_recent_membership_is_distinct_fixtures_and_first_issue_is_separate():
    observation = {
        "match_result_observation_id": 9, "outcome_status": "COMPLETED",
        "winner_side": 1, "known_at": datetime(2026, 12, 15, 10, tzinfo=UTC),
    }
    decisions = [
        {"decision_id": 1, "prediction_run_id": 3435, "decision_status": "NO_BET",
         "reason_code": "NOT_MANAGER_ELIGIBLE", "created_at": AS_OF},
        {"decision_id": 2, "prediction_run_id": 3442, "decision_status": "NO_BET",
         "reason_code": "NOT_MANAGER_ELIGIBLE", "created_at": AS_OF},
    ]
    rows, summary = build_account(
        roster_rows=_roster_rows(),
        evaluations=_evaluations(),
        fixture_details={
            100: _detail(observation=observation, decisions=decisions),
            101: _detail(observation=None, decisions=[]),
        },
        as_of=AS_OF,
    )
    assert len(rows) == 2
    assert summary["roster"]["distinct_fixtures"] == 2
    assert summary["roster"]["membership_rows"] == 2
    assert summary["lineage"]["fixtures_first_issued_in_roster_runs"] == 0
    assert summary["lineage"]["fixtures_later_evaluation_only"] == 2
    assert rows[0]["first_issue_run_id"] == 3407
    assert rows[0]["first_issue_relation"] == "ROSTER_IS_LATER_EVALUATION_ONLY"
    assert rows[0]["roster_run_ids"] == "3435"
    assert rows[1]["first_issue_run_id"] == 3428
    assert rows[0]["first_issue_a1_p1"] == "0.600000"
    assert rows[0]["first_issue_a2_p1"] == "0.600000"
    assert rows[0]["first_issue_manager_p1"] == "0.30"
    assert rows[0]["roster_run_decision_rows"] == 1
    assert rows[0]["decision_rows_total"] == 2
    assert summary["decisions"]["decision_rows_total_up_to_as_of"] == 2
    assert summary["decisions"]["fixtures_with_any_decision"] == 1
    assert summary["decisions"]["fixtures_without_recorded_decision"] == 1


def test_missing_result_evidence_is_not_imputed_as_zero_outcome():
    rows, summary = build_account(
        roster_rows=_roster_rows(),
        evaluations=_evaluations(),
        fixture_details={
            100: _detail(observation=None),
            101: {
                **_detail(observation=None),
                "match_version": {
                    **(_detail()["match_version"]),
                    "match_start_at": datetime(2026, 12, 16, 9, tzinfo=UTC),
                },
            },
        },
        as_of=AS_OF,
    )
    assert rows[0]["result_evidence_state"] == "MISSING_RESULT_OBSERVATION_AFTER_START"
    assert rows[1]["result_evidence_state"] == "NO_RESULT_OBSERVATION_NOT_YET_STARTED"
    assert summary["outcomes"]["completed_with_winner"] == 0
    assert summary["outcomes"]["ungraded_or_missing_evidence"] == 2
    arms = summary["first_issue_forecast_metrics"]["arms"]
    assert arms["a1_surface_elo"]["graded_completed"] == 0
    assert arms["a1_surface_elo"]["accuracy"] is None
    assert arms["a1_surface_elo"]["mean_brier"] is None
    assert arms["a1_surface_elo"]["score_status"] == "UNAVAILABLE_NO_COMPLETED_OUTCOME_EVIDENCE"


def test_native_decimal_orientation_preserves_full_precision():
    value = "0.60000000000000000000000000000000000000000000000001"
    p1 = oriented_p1(2, value)
    assert p1 == "0.39999999999999999999999999999999999999999999999999"
    assert oriented_p1(1, value) == value
    with pytest.raises(ValueError):
        oriented_p1(3, "0.5")
