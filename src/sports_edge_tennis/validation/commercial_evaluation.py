"""Commercial evaluation infrastructure for settled priced selections.

Pure, deterministic flat-stake accounting.  Controlled synthetic fixtures are
only for testing the calculation logic and are never real performance evidence.
Genuine P06 original-time prices remain unavailable; callers must keep
``unavailable_metrics`` null rather than substituting later or synthetic prices.
"""
from __future__ import annotations

from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Mapping, Sequence

VERSION = "COMMERCIAL_EVALUATION_V1"
MONEY_QUANTUM = Decimal("0.0001")
SETTLED_OUTCOMES = {"WON", "LOST", "VOID", "PUSH", "CANCELLED"}
PENDING_OUTCOMES = {"PENDING", "UNSETTLED", "NO_RESULT"}


def _dec(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _validate_records(records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    seen_decisions = set()
    seen_fixtures = set()
    for record in records:
        row = dict(record)
        decision_id = row.get("decision_id")
        fixture_id = row.get("fixture_id")
        if decision_id is None or fixture_id is None:
            raise ValueError("every record needs decision_id and fixture_id")
        if decision_id in seen_decisions:
            raise ValueError(f"duplicate decision_id {decision_id}")
        if fixture_id in seen_fixtures:
            raise ValueError(f"duplicate fixture_id {fixture_id}")
        seen_decisions.add(decision_id)
        seen_fixtures.add(fixture_id)
        price = _dec(row["decimal_price"])
        if price <= Decimal("1"):
            raise ValueError("decimal odds must be strictly greater than 1")
        outcome = str(row.get("outcome", "PENDING")).upper()
        if outcome not in SETTLED_OUTCOMES | PENDING_OUTCOMES:
            raise ValueError(f"unsupported outcome {outcome}")
        row["decimal_price"] = price
        row["outcome"] = outcome
        rows.append(row)
    return rows


def evaluate_flat_stake(
    records: Sequence[Mapping[str, Any]],
    *,
    stake_units: Decimal = Decimal("1"),
    starting_bankroll: Decimal = Decimal("100"),
) -> dict[str, Any]:
    """Compute flat-stake ROI, units, drawdown, streaks, odds distribution and periods."""
    rows = _validate_records(records)
    if stake_units <= 0:
        raise ValueError("stake_units must be positive")
    if starting_bankroll <= 0:
        raise ValueError("starting_bankroll must be positive")
    ordered = sorted(rows, key=lambda r: (
        str(r.get("period", "")), str(r.get("settled_at", "")),
        str(r["decision_id"])))
    settled = [r for r in ordered if r["outcome"] in SETTLED_OUTCOMES and r["outcome"] != "VOID"
               and r["outcome"] != "PUSH" and r["outcome"] != "CANCELLED"]
    voids = [r for r in ordered if r["outcome"] in {"VOID", "PUSH", "CANCELLED"}]
    pending = [r for r in ordered if r["outcome"] in PENDING_OUTCOMES]
    units_risked = Decimal("0")
    units_returned = Decimal("0")
    profit = Decimal("0")
    wins = losses = 0
    for row in settled:
        price = row["decimal_price"]
        if row["outcome"] == "WON":
            returned = stake_units * price
            profit += returned - stake_units
            units_risked += stake_units
            units_returned += returned
            wins += 1
        elif row["outcome"] == "LOST":
            units_risked += stake_units
            units_returned += Decimal("0")
            profit -= stake_units
            losses += 1
    roi = (profit / units_risked) if units_risked > 0 else None
    # Drawdown from the settled chronological profit curve.
    equity = starting_bankroll
    peak = equity
    max_dd_units = Decimal("0")
    max_dd_fraction = Decimal("0")
    for row in settled:
        price = row["decimal_price"]
        delta = (stake_units * price - stake_units) if row["outcome"] == "WON" else -stake_units
        equity += delta
        if equity > peak:
            peak = equity
        dd = peak - equity
        if dd > max_dd_units:
            max_dd_units = dd
            max_dd_fraction = dd / peak if peak > 0 else Decimal("0")
    # Losing streak over settled WON/LOST outcomes in chronological order.
    max_losing = current_losing = max_winning = 0
    for row in settled:
        if row["outcome"] == "LOST":
            current_losing += 1
            max_losing = max(max_losing, current_losing)
        else:
            current_losing = 0
    current_losing = 0
    for row in reversed(settled):
        if row["outcome"] == "LOST":
            current_losing += 1
        else:
            break
    current_winning = 0
    for row in settled:
        if row["outcome"] == "WON":
            current_winning += 1
            max_winning = max(max_winning, current_winning)
        else:
            current_winning = 0
    # Odds distribution over all priced records.
    bins: Counter[str] = Counter()
    for row in rows:
        price = float(row["decimal_price"])
        if price < 1.5:
            bins["1.00-1.49"] += 1
        elif price < 2.0:
            bins["1.50-1.99"] += 1
        elif price < 3.0:
            bins["2.00-2.99"] += 1
        elif price < 5.0:
            bins["3.00-4.99"] += 1
        else:
            bins["5.00+"] += 1
    # Period breakdown.
    period_map: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        key = str(row.get("period", "UNKNOWN"))
        period_map.setdefault(key, []).append(row)
    periods = {}
    for key, members in sorted(period_map.items()):
        settled_members = [r for r in members if r["outcome"] in {"WON", "LOST"}]
        period_risk = stake_units * len(settled_members)
        period_profit = sum(
            (stake_units * (r["decimal_price"] - Decimal("1")) if r["outcome"] == "WON"
             else -stake_units) for r in settled_members)
        periods[key] = {
            "selections": len(members),
            "settled": len(settled_members),
            "units_risked": period_risk,
            "profit_units": period_profit,
            "roi": (period_profit / period_risk) if period_risk > 0 else None,
        }
    return {
        "selections_total": len(rows),
        "settled_won_lost": len(settled),
        "void_push_cancelled": len(voids),
        "pending": len(pending),
        "wins": wins,
        "losses": losses,
        "win_rate": (wins / len(settled)) if settled else None,
        "units_risked": units_risked,
        "units_returned": units_returned,
        "profit_units": profit,
        "roi": roi,
        "max_drawdown_units": max_dd_units,
        "max_drawdown_fraction_of_peak_equity": max_dd_fraction,
        "max_losing_streak": max_losing,
        "current_losing_streak": current_losing,
        "max_winning_streak": max_winning,
        "odds_distribution": dict(sorted(bins.items())),
        "periods": periods,
        "period_roi_range": (
            max((p["roi"] for p in periods.values() if p["roi"] is not None),
                default=None) - min((p["roi"] for p in periods.values()
                                     if p["roi"] is not None), default=None)
            if any(p["roi"] is not None for p in periods.values()) else None),
        "stake_units": stake_units,
        "starting_bankroll": starting_bankroll,
    }


def reconcile_execution_settlement(
    executions: Sequence[Mapping[str, Any]],
    settlements: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Reconcile intended/executed stake and settlement per decision."""
    problems = []
    execution_map: dict[int, dict[str, Any]] = {}
    for item in executions:
        decision = int(item["decision_id"])
        if decision in execution_map:
            problems.append(f"duplicate execution for decision {decision}")
        execution_map[decision] = dict(item)
    settlement_map: dict[int, dict[str, Any]] = {}
    for item in settlements:
        decision = int(item["decision_id"])
        if decision in settlement_map:
            problems.append(f"duplicate settlement for decision {decision}")
        settlement_map[decision] = dict(item)
    only_execution = sorted(set(execution_map) - set(settlement_map))
    only_settlement = sorted(set(settlement_map) - set(execution_map))
    if only_settlement:
        problems.append("settlement without execution: " + ",".join(map(str, only_settlement)))
    odds_mismatches = []
    for decision, execution in execution_map.items():
        if decision in settlement_map:
            if (execution.get("executed_odds") is not None
                    and execution.get("requested_odds") is not None
                    and Decimal(str(execution["executed_odds"]))
                    != Decimal(str(execution["requested_odds"]))):
                odds_mismatches.append(decision)
            if execution.get("stake") is None:
                problems.append(f"missing stake for decision {decision}")
    return {
        "executions": len(execution_map),
        "settlements": len(settlement_map),
        "pending_execution_without_settlement": only_execution,
        "settlement_without_execution": only_settlement,
        "odds_mismatch_decisions": odds_mismatches,
        "problems": problems,
        "reconciled": not problems and not odds_mismatches,
    }


def compare_competitor_arms(
    ours: Sequence[Mapping[str, Any]],
    competitor: Sequence[Mapping[str, Any]],
    *,
    p08_min_common_fixtures: int = 300,
) -> dict[str, Any]:
    """Compare two arms on unique fixture keys without fabricating missing tips."""
    ours_by_fixture = {}
    for row in ours:
        fid = row["fixture_id"]
        if fid in ours_by_fixture:
            raise ValueError("duplicate fixture in our arm")
        ours_by_fixture[fid] = row
    comp_by_fixture = {}
    for row in competitor:
        fid = row["fixture_id"]
        if fid in comp_by_fixture:
            raise ValueError("duplicate fixture in competitor arm")
        comp_by_fixture[fid] = row
    common = sorted(set(ours_by_fixture) & set(comp_by_fixture), key=str)
    ours_common = [ours_by_fixture[fid] for fid in common]
    comp_common = [comp_by_fixture[fid] for fid in common]
    ours_metrics = evaluate_flat_stake(ours_common) if ours_common else None
    comp_metrics = evaluate_flat_stake(comp_common) if comp_common else None
    return {
        "common_fixture_count": len(common),
        "ours_only_fixtures": len(set(ours_by_fixture) - set(comp_by_fixture)),
        "competitor_only_fixtures": len(set(comp_by_fixture) - set(ours_by_fixture)),
        "ours_common_metrics": ours_metrics,
        "competitor_common_metrics": comp_metrics,
        "roi_delta_ours_minus_competitor": (
            ours_metrics["roi"] - comp_metrics["roi"]
            if ours_metrics and comp_metrics
            and ours_metrics["roi"] is not None and comp_metrics["roi"] is not None else None),
        "meets_p08_min_300_common_fixtures": len(common) >= p08_min_common_fixtures,
    }


def unavailable_metrics(reason_code: str) -> dict[str, Any]:
    if not reason_code:
        raise ValueError("reason_code required")
    return {
        "status": "UNAVAILABLE",
        "reason_code": reason_code,
        "selections_total": None,
        "settled_won_lost": None,
        "units_risked": None,
        "units_returned": None,
        "profit_units": None,
        "roi": None,
        "max_drawdown_units": None,
        "max_losing_streak": None,
        "odds_distribution": None,
        "periods": None,
        "not_zero": True,
    }


__all__ = [
    "MONEY_QUANTUM",
    "VERSION",
    "compare_competitor_arms",
    "evaluate_flat_stake",
    "reconcile_execution_settlement",
    "unavailable_metrics",
]
