"""December 28 commercial evaluation infrastructure and genuine-evidence boundary.

Tests flat-stake ROI/drawdown/streak/odds/execution/competitor calculation logic
using clearly labelled controlled synthetic fixtures.  Genuine P06 prices remain
unavailable, so genuine commercial metrics stay null (not zero).  No provider
call or database write occurs.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import argparse
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from sports_edge_tennis.validation.commercial_evaluation import (
    compare_competitor_arms,
    evaluate_flat_stake,
    reconcile_execution_settlement,
    unavailable_metrics,
)

SCHEMA = "DEC28_COMMERCIAL_EVALUATION_INFRASTRUCTURE_V1"


def controlled_fixtures() -> list[dict[str, Any]]:
    return [
        {"decision_id": 1, "fixture_id": 9001, "decimal_price": Decimal("2.10"),
         "outcome": "WON", "period": "2027-01-04", "settled_at": "2027-01-04T10:00:00Z"},
        {"decision_id": 2, "fixture_id": 9002, "decimal_price": Decimal("1.85"),
         "outcome": "LOST", "period": "2027-01-04", "settled_at": "2027-01-04T12:00:00Z"},
        {"decision_id": 3, "fixture_id": 9003, "decimal_price": Decimal("2.40"),
         "outcome": "LOST", "period": "2027-01-05", "settled_at": "2027-01-05T10:00:00Z"},
        {"decision_id": 4, "fixture_id": 9004, "decimal_price": Decimal("1.70"),
         "outcome": "WON", "period": "2027-01-05", "settled_at": "2027-01-05T12:00:00Z"},
        {"decision_id": 5, "fixture_id": 9005, "decimal_price": Decimal("3.20"),
         "outcome": "VOID", "period": "2027-01-06", "settled_at": "2027-01-06T09:00:00Z"},
    ]


def controlled_competitor_fixtures() -> list[dict[str, Any]]:
    return [
        {"decision_id": 101, "fixture_id": 9001, "decimal_price": Decimal("2.00"),
         "outcome": "LOST", "period": "2027-01-04"},
        {"decision_id": 102, "fixture_id": 9002, "decimal_price": Decimal("1.90"),
         "outcome": "WON", "period": "2027-01-04"},
        {"decision_id": 103, "fixture_id": 9003, "decimal_price": Decimal("2.20"),
         "outcome": "LOST", "period": "2027-01-05"},
        {"decision_id": 104, "fixture_id": 9006, "decimal_price": Decimal("2.00"),
         "outcome": "WON", "period": "2027-01-05"},
    ]


def analyze(crosswalk_path: Path) -> dict[str, Any]:
    crosswalk = json.loads(crosswalk_path.read_text(encoding="utf-8"))
    arms = crosswalk.get("groups", {}).get("eligible", {}).get("arms", {})
    original_price_rows = sum(
        int(arm.get("original_executable_price_rows_established_from_supplied_sources", 0))
        for arm in arms.values())
    genuine = unavailable_metrics("UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES")
    genuine.update({
        "source_crosswalk_sha256": hashlib.sha256(crosswalk_path.read_bytes()).hexdigest(),
        "crosswalk_classification": crosswalk.get("classification"),
        "arms_checked": sorted(arms.keys()),
        "original_executable_price_rows_across_arms": original_price_rows,
        "original_commercial_return": {name: arm.get("commercial_return")
                                       for name, arm in sorted(arms.items())},
        "note": ("No original-time executable two-sided price pair exists for the "
                 "P06 arms; ROI, units, drawdown, streaks, odds distribution and "
                 "period consistency remain null rather than zero."),
    })
    synthetic_records = controlled_fixtures()
    synthetic_metrics = evaluate_flat_stake(
        synthetic_records, stake_units=Decimal("1"), starting_bankroll=Decimal("100"))
    synthetic_competitor = compare_competitor_arms(
        synthetic_records, controlled_competitor_fixtures())
    synthetic_reconciliation = reconcile_execution_settlement(
        executions=[
            {"decision_id": row["decision_id"], "requested_odds": str(row["decimal_price"]),
             "executed_odds": str(row["decimal_price"]), "stake": "1"}
            for row in synthetic_records if row["outcome"] in {"WON", "LOST"}],
        settlements=[
            {"decision_id": row["decision_id"], "status": row["outcome"]}
            for row in synthetic_records if row["outcome"] in {"WON", "LOST"}])
    # Exact controlled arithmetic: wins at 2.10 and 1.70; losses at 1.85 and 2.40
    # profit = 1.10 + 0.70 - 1 - 1 = -0.20; risked 4 => ROI -0.05.
    expected_profit = Decimal("1.10") + Decimal("0.70") - Decimal("2")
    expected_roi = expected_profit / Decimal("4")
    checks = []
    if original_price_rows != 0:
        checks.append("expected zero original executable price rows")
    if genuine["roi"] is not None or genuine["profit_units"] is not None:
        checks.append("genuine unavailable metrics must be null")
    if synthetic_metrics["profit_units"] != expected_profit:
        checks.append("controlled synthetic profit mismatch")
    if synthetic_metrics["roi"] != expected_roi:
        checks.append("controlled synthetic ROI mismatch")
    if synthetic_metrics["max_losing_streak"] != 2:
        checks.append("controlled synthetic losing streak mismatch")
    if synthetic_metrics["max_drawdown_units"] <= Decimal("0"):
        checks.append("controlled synthetic drawdown must be positive")
    if not synthetic_reconciliation["reconciled"]:
        checks.append("controlled synthetic execution reconciliation failed")
    if synthetic_competitor["meets_p08_min_300_common_fixtures"]:
        checks.append("synthetic comparison must not satisfy P08 300 requirement")
    report = {
        "schema": SCHEMA,
        "classification": "COMMERCIAL_INFRASTRUCTURE_VERIFIED_WITH_CONTROLLED_SYNTHETIC_FIXTURES_NOT_REAL_PERFORMANCE",
        "genuine_p06_commercial_status": genuine,
        "controlled_synthetic_demonstration": {
            "label": "CONTROLLED_SYNTHETIC_FIXTURES_NOT_REAL_PERFORMANCE",
            "fixtures_count": len(synthetic_records),
            "metrics": synthetic_metrics,
            "execution_settlement_reconciliation": synthetic_reconciliation,
            "competitor_comparison": synthetic_competitor,
            "competitor_note": "Synthetic control only; P08 real competitor evidence remains 0/300.",
        },
        "p08_competitor_requirement": {
            "required_common_settled_fixtures": 300,
            "available_genuine_fixtures": 0,
            "status": "OPEN_BLOCKED_EXTERNAL_PRESERVED",
            "synthetic_control_does_not_satisfy_p08": True,
        },
        "boundaries": {
            "no_provider_calls": True,
            "no_database_writes": True,
            "synthetic_not_real_profitability": True,
        },
        "checks": checks,
    }
    return report


def markdown(report: dict[str, Any]) -> str:
    genuine = report["genuine_p06_commercial_status"]
    synthetic = report["controlled_synthetic_demonstration"]
    lines = [
        "# December 28 commercial evaluation infrastructure",
        "",
        f"Schema `{report['schema']}`. Classification `{report['classification']}`.",
        "",
        "## Genuine P06 status",
        "",
        f"- Status: `{genuine['status']}` / `{genuine['reason_code']}`",
        f"- Original executable price rows across arms: {genuine['original_executable_price_rows_across_arms']}",
        f"- ROI: `{genuine['roi']}` (null, not zero)",
        f"- Crosswalk SHA-256: `{genuine['source_crosswalk_sha256']}`",
        "",
        "## Controlled synthetic calculation demonstration",
        "",
        f"Label: `{synthetic['label']}`.",
        "",
        f"{synthetic['metrics']}",
        "",
        f"Execution/settlement reconciliation: {synthetic['execution_settlement_reconciliation']}",
        "",
        f"Competitor comparison (synthetic only): common={synthetic['competitor_comparison']['common_fixture_count']}, P08 met={synthetic['competitor_comparison']['meets_p08_min_300_common_fixtures']}",
        "",
        "## P08 competitor requirement",
        "",
        f"{report['p08_competitor_requirement']}",
        "",
        "## Checks",
        "",
        "All checks passed." if not report["checks"]
        else "\n".join(f"- {item}" for item in report["checks"]),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosswalk-json", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    report = analyze(args.crosswalk_json)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({
        "genuine_status": report["genuine_p06_commercial_status"]["status"],
        "synthetic_profit": str(report["controlled_synthetic_demonstration"]["metrics"]["profit_units"]),
        "synthetic_roi": str(report["controlled_synthetic_demonstration"]["metrics"]["roi"]),
        "problems": report["checks"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
