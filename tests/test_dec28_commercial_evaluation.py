"""Synthetic tests for commercial evaluation infrastructure."""
from __future__ import annotations

from decimal import Decimal

from sports_edge_tennis.validation.commercial_evaluation import (
    compare_competitor_arms,
    evaluate_flat_stake,
    reconcile_execution_settlement,
    unavailable_metrics,
)


def fixture(decision_id, fixture_id, price, outcome, period="2027-01-04"):
    return {
        "decision_id": decision_id, "fixture_id": fixture_id,
        "decimal_price": Decimal(price), "outcome": outcome, "period": period,
    }


def test_flat_stake_units_roi_drawdown_streaks_and_odds():
    records = [
        fixture(1, 101, "2.00", "WON", "2027-01-04"),
        fixture(2, 102, "1.80", "LOST", "2027-01-04"),
        fixture(3, 103, "2.50", "LOST", "2027-01-05"),
        fixture(4, 104, "1.50", "VOID", "2027-01-05"),
        fixture(5, 105, "3.00", "PENDING", "2027-01-05"),
    ]
    result = evaluate_flat_stake(records, stake_units=Decimal("1"),
                                 starting_bankroll=Decimal("100"))
    # WON 2.00 -> +1; LOST -> -1; LOST -> -1 => profit -1, risked 3, ROI -1/3
    assert result["selections_total"] == 5
    assert result["settled_won_lost"] == 3
    assert result["void_push_cancelled"] == 1
    assert result["pending"] == 1
    assert result["units_risked"] == Decimal("3")
    assert result["units_returned"] == Decimal("2")
    assert result["profit_units"] == Decimal("-1")
    assert result["roi"] == Decimal("-1") / Decimal("3")
    assert result["max_drawdown_units"] == Decimal("2")
    assert result["max_losing_streak"] == 2
    assert result["current_losing_streak"] == 2
    assert result["max_winning_streak"] == 1
    assert result["odds_distribution"] == {
        "1.50-1.99": 2, "2.00-2.99": 2, "3.00-4.99": 1}
    assert result["periods"]["2027-01-04"]["profit_units"] == Decimal("0")


def test_duplicate_or_invalid_records_fail_closed():
    records = [fixture(1, 101, "2.00", "WON")]
    for bad in (
        records + [fixture(1, 102, "2.00", "WON")],
        records + [fixture(2, 101, "2.00", "WON")],
        [fixture(1, 101, "1.00", "WON")],
        [fixture(1, 101, "2.00", "MYSTERY")],
    ):
        try:
            evaluate_flat_stake(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid records must fail closed")


def test_execution_settlement_reconciliation():
    report = reconcile_execution_settlement(
        executions=[
            {"decision_id": 1, "requested_odds": "2.00", "executed_odds": "2.00", "stake": "1"},
            {"decision_id": 2, "requested_odds": "1.80", "executed_odds": "1.80", "stake": "1"},
        ],
        settlements=[{"decision_id": 1, "status": "WON"}])
    assert report["reconciled"] is True
    assert report["pending_execution_without_settlement"] == [2]
    mismatch = reconcile_execution_settlement(
        executions=[{"decision_id": 1, "requested_odds": "2.00",
                     "executed_odds": "1.90", "stake": "1"}],
        settlements=[{"decision_id": 1, "status": "WON"}])
    assert mismatch["reconciled"] is False
    assert mismatch["odds_mismatch_decisions"] == [1]
    dup = reconcile_execution_settlement(
        executions=[{"decision_id": 1, "stake": "1"},
                    {"decision_id": 1, "stake": "1"}],
        settlements=[{"decision_id": 1, "status": "WON"}])
    assert any("duplicate execution" in p for p in dup["problems"])


def test_competitor_arm_comparison_and_p08_requirement():
    ours = [fixture(1, 101, "2.00", "WON"), fixture(2, 102, "2.00", "LOST")]
    comp = [fixture(11, 101, "2.00", "LOST"), fixture(12, 103, "2.00", "WON")]
    report = compare_competitor_arms(ours, comp)
    assert report["common_fixture_count"] == 1
    assert report["ours_only_fixtures"] == 1
    assert report["competitor_only_fixtures"] == 1
    assert report["meets_p08_min_300_common_fixtures"] is False
    assert report["ours_common_metrics"]["profit_units"] == Decimal("1")
    assert report["competitor_common_metrics"]["profit_units"] == Decimal("-1")
    assert report["roi_delta_ours_minus_competitor"] == Decimal("2")


def test_unavailable_metrics_are_null_not_zero():
    report = unavailable_metrics("UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES")
    assert report["status"] == "UNAVAILABLE"
    assert report["roi"] is None
    assert report["profit_units"] is None
    assert report["not_zero"] is True
