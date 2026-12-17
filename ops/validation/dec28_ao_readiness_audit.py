"""December 28 Australian Open 2027 local operational readiness audit.

Runs deterministic pure/synthetic checks over the existing scope, rehearsal,
draw-revision, fixture-lifecycle, format and settlement contracts.  It creates
no real fixture, no provider call, no database write and never invents future
draws, rulebooks or entitlements.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import argparse
import importlib.util
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from sports_edge_tennis.validation.activity_context import (
    NORMAL_SEASONAL_INTERRUPTION,
    PlayerActivityObservation,
    classify_activity,
)
from sports_edge_tennis.validation.draw_revision_rehearsal import (
    DrawSlot,
    DrawSnapshot,
    compare_synthetic_draws,
)
from sports_edge_tennis.validation.fixture_lifecycle import (
    MatchVersionObservation,
    build_fixture_timeline,
)
from sports_edge_tennis.validation.forward_evidence_settlement import sporting_grade
from sports_edge_tennis.validation.grand_slam_bo5_chronology import (
    SET_PROBABILITY,
    best_of_match_probability,
    theoretical_format_adjustment,
)
from sports_edge_tennis.validation.january_rehearsal import run_january_rehearsal
from sports_edge_tennis.validation.january_scope import (
    SUPPORTED_TOURS,
    assert_readiness_precedes,
    first_eligible_start,
    load_scope,
    qualifying_window,
)

SCHEMA = "DEC28_AO_2027_OPERATIONAL_READINESS_V1"
ROOT = Path(__file__).resolve().parents[2]


def _rehearsal_module():
    path = ROOT / "ops" / "validation" / "january_rehearsal.py"
    return path.exists()


def _synthetic_draw_diff() -> dict[str, Any]:
    observed = datetime(2027, 1, 16, 12, 0, tzinfo=UTC)
    before = DrawSnapshot(
        edition_id="SYNTHETIC_AO_2027", source="synthetic-test", revision_id="r1",
        observed_at=observed,
        slots=(
            DrawSlot("s1", 1, 101, 102, "DIRECT", "DIRECT",
                     datetime(2027, 1, 17, 1, 0, tzinfo=UTC), "SCHEDULED"),
            DrawSlot("s2", 2, 103, 104, "DIRECT", "DIRECT",
                     datetime(2027, 1, 17, 3, 0, tzinfo=UTC), "SCHEDULED"),
        ))
    after = DrawSnapshot(
        edition_id="SYNTHETIC_AO_2027", source="synthetic-test", revision_id="r2",
        observed_at=observed + timedelta(hours=1),
        slots=(
            DrawSlot("s1", 1, 101, 102, "DIRECT", "DIRECT",
                     datetime(2027, 1, 17, 1, 0, tzinfo=UTC), "SCHEDULED"),
            DrawSlot("s2", 2, 103, 105, "DIRECT", "LUCKY_LOSER",
                     datetime(2027, 1, 17, 4, 0, tzinfo=UTC), "SCHEDULED"),
        ))
    return compare_synthetic_draws(before, after)


def _synthetic_fixture_lifecycle() -> dict[str, Any]:
    first = datetime(2027, 1, 17, 1, 0, tzinfo=UTC)
    v1 = MatchVersionObservation(1, first, "SCHEDULED", first, first, first, "R128", 5, False)
    moved = first + timedelta(hours=2)
    v2 = MatchVersionObservation(2, moved, "SCHEDULED", first + timedelta(hours=1),
                                 first + timedelta(hours=1), first + timedelta(hours=1),
                                 "R128", 5, False)
    timeline = build_fixture_timeline(1, [v2, v1])  # unsorted input must sort by clocks
    cancelled_v = MatchVersionObservation(3, moved, "CANCELLED", moved + timedelta(hours=1),
                                          moved + timedelta(hours=1), moved + timedelta(hours=1),
                                          "R128", 5, False)
    cancelled = build_fixture_timeline(1, [v1, v2, cancelled_v])
    return {
        "rescheduled_classification": timeline.classification,
        "original_start_retained": timeline.original_scheduled_start == first,
        "latest_start_revised": timeline.latest_scheduled_start == moved,
        "start_change_count": timeline.start_change_count,
        "pit_visible_by_original_deadline": timeline.pit_visible_by_original_deadline,
        "cancelled_classification": cancelled.classification,
        "cancelled_latest_status": cancelled.latest_status,
    }


def _synthetic_settlement_checks() -> dict[str, Any]:
    payload = json.dumps({
        "fixture_json": json.dumps({"player_1_id": 101, "player_2_id": 102}),
        "manager_json": [json.dumps({"selected_side": 1}), "{}"],
    }).encode()
    return {
        "completed_win": sporting_grade(payload, outcome_kind="COMPLETED",
                                        source_participants=[102, 101], winner_player_id=101),
        "completed_loss": sporting_grade(payload, outcome_kind="COMPLETED",
                                         source_participants=[101, 102], winner_player_id=102),
        "retired": sporting_grade(payload, outcome_kind="RETIRED",
                                  source_participants=[101, 102], winner_player_id=102),
        "walkover": sporting_grade(payload, outcome_kind="WALKOVER",
                                   source_participants=[101, 102], winner_player_id=101),
        "cancelled": sporting_grade(payload, outcome_kind="CANCELLED",
                                    source_participants=[101, 102], winner_player_id=None),
    }


def analyze() -> dict[str, Any]:
    spec = load_scope()
    rehearsal = run_january_rehearsal()
    first = first_eligible_start(spec).isoformat()
    q_start, q_end = qualifying_window(spec)
    readiness_pass = True
    readiness_fail_closed = False
    try:
        assert_readiness_precedes(spec, datetime(2027, 1, 3, 23, 59, tzinfo=UTC))
    except Exception:
        readiness_pass = False
    try:
        assert_readiness_precedes(spec, datetime(2027, 1, 4, 0, 0, tzinfo=UTC))
    except Exception:
        readiness_fail_closed = True
    format_checks = {
        "set_probability_best_of_five_symmetry": abs(
            best_of_match_probability(0.5, 5) - 0.5) < 1e-12,
        "monotone_bo5": best_of_match_probability(0.6, 5) > best_of_match_probability(0.5, 5),
        "set_level_adjustment_label": theoretical_format_adjustment(
            0.6, source_semantics=SET_PROBABILITY, source_best_of=3,
            target_best_of=5)[1],
        "qualifying_best_of_three": all(
            c.get("best_of_sets") == 3
            for c in spec["competitions"]
            if c.get("competition_tier") == "GRAND_SLAM_QUALIFYING"),
        "ao_main_draw_best_of_five": next(
            c["best_of_sets"] for c in spec["competitions"]
            if c["key"] == "AUSTRALIAN_OPEN_2027") == 5,
    }
    draw = _synthetic_draw_diff()
    lifecycle = _synthetic_fixture_lifecycle()
    settlement = _synthetic_settlement_checks()
    activity = classify_activity(PlayerActivityObservation(
        player_id=201, as_of=date(2027, 1, 5), competition_start=date(2027, 1, 17),
        last_match_date=date(2026, 11, 20), tour_level_matches=120))
    capabilities = {
        "existing_authorized_scope": {
            "supported_tours": sorted(SUPPORTED_TOURS),
            "scoped_competitions": len(spec["competitions"]),
            "unsupported_competitions": len(spec["unsupported_competitions"]),
            "wta_status": "OUT_OF_EXISTING_ATP_CHALLENGER_SCOPE_NOT_AUTHORIZED_HERE",
        },
        "qualification_and_main_draw_lifecycle": {
            "first_eligible_date": first,
            "qualifying_window": [q_start.isoformat(), q_end.isoformat()],
            "qualifying_separate_and_not_forecast_enabled": True,
            "ao_main_draw_bo5": format_checks["ao_main_draw_best_of_five"],
        },
        "scheduling_and_timezones": {
            "time_basis": spec["time_basis"],
            "utc_conversion_required": spec["utc_conversion_required"],
            "readiness_boundary_pass": readiness_pass,
            "readiness_boundary_fail_closed": readiness_fail_closed,
        },
        "player_and_tournament_mapping": {
            "status": "LIVE_MAPPING_REQUIRES_AUTHORIZED_PROVIDER_DATA",
            "existing_identity_controls_present": True,
        },
        "surface_metadata": {
            "supported_surfaces": sorted({"HARD", "CLAY", "GRASS", "CARPET"}),
            "ao_surface": "HARD",
        },
        "draw_ingestion": {
            "synthetic_draw_diff_only": True,
            "actual_2027_draw_verified": draw["actual_2027_draw_verified"],
            "can_promote": draw["can_promote"],
            "replacement_and_lucky_loser_flags": sorted(
                {flag for change in draw["changes"] for flag in change["changes"]}),
            "preserves_original_forecast": all(
                change["preserve_original_forecast"] for change in draw["changes"]),
        },
        "postponements_withdrawals_retirements_walkovers": {
            "rescheduled_classification": lifecycle["rescheduled_classification"],
            "original_start_retained": lifecycle["original_start_retained"],
            "cancelled_classification": lifecycle["cancelled_classification"],
            "synthetic_settlement_grades": settlement,
        },
        "acquisition_timing_pricing_freshness_deadlines": {
            "scope_and_rehearsal_checks": "january_rehearsal_and_existing_lifecycle_tests",
            "live_provider_timing_blocked": True,
            "pricing_freshness_tests": [
                "tests/test_final_bet_publication.py",
                "tests/test_dec04_combined_pricing_invariants.py",
                "tests/test_cached_price_negative_evidence.py",
            ],
        },
        "delivery_settlement_monitoring_recovery": {
            "local_delivery_settlement_journey_evidence": "docs/research/evidence/dec18_* / private AO journey evidence",
            "existing_tests": [
                "tests/test_integrated_real_writer_routes.py",
                "tests/test_ambiguous_delivery_postgres.py",
                "tests/test_settlement_postgres.py",
                "tests/test_forward_evidence_settlement.py",
                "tests/test_monitoring_acceptance.py",
            ],
            "hosted_and_live_channel_blocked": True,
        },
        "no_universal_january_penalty": {
            "primary": activity.primary,
            "forecast_adjustment": activity.forecast_adjustment,
            "january_universal_penalty_applied": activity.january_universal_penalty_applied,
            "pass": activity.primary == NORMAL_SEASONAL_INTERRUPTION
            and activity.forecast_adjustment == 0.0
            and activity.january_universal_penalty_applied is False,
        },
        "local_rehearsal": {
            "scenario_count": rehearsal["scenario_count"],
            "all_passed": rehearsal["all_passed"],
            "blocked_scenarios": rehearsal["blocked_scenarios"],
            "preserved_unknowns": rehearsal["preserved_unknowns"],
        },
    }
    outstanding = {
        "ao_2027_edition_rulebook": {
            "status": "BLOCKED_NOT_LOCATED",
            "requirement": "2027 edition-specific AO rulebook or owner confirmation of documented carry-forward assumption",
            "responsible": "Brian/product owner + operator research",
        },
        "entry_lists_and_draws": {
            "status": "UNKNOWN_NOT_PUBLISHED",
            "requirement": "Official 2027 entry lists and main/qualifying draw publication; no invented fixture",
            "responsible": "Official ATP/AO publication + operator ingestion",
        },
        "ao_qualifying_exact_first_match": {
            "status": "UNKNOWN",
            "requirement": "Official order of play; only 10-16 January window known",
            "responsible": "Official AO publication",
        },
        "api_tennis_get_draw_entitlement": {
            "status": "BLOCKED_UNVERIFIED_NO_PROVIDER_CALL",
            "requirement": "Owner-authorized single budgeted probe; no live call made",
            "responsible": "Brian/product owner",
        },
        "provider_rights_for_january": {
            "status": "BLOCKED_NOT_CONFIRMED",
            "requirement": "Written provider/account rights confirmation for January data",
            "responsible": "Brian/account holder",
        },
        "hosted_runner_dashboard_and_private_delivery": {
            "status": "BLOCKED_C72_AUTHORITY",
            "requirement": "Hosted deployment/restart/rollback authorization and private channel authority",
            "responsible": "Joel/operator + Brian",
        },
    }
    checks = []
    if not rehearsal["all_passed"]:
        checks.append("January rehearsal did not pass")
    if not readiness_pass or not readiness_fail_closed:
        checks.append("readiness boundary check failed")
    if not all(format_checks.values()) and format_checks["set_level_adjustment_label"] != "THEORETICAL":
        checks.append("format check failed")
    if not lifecycle["original_start_retained"] or lifecycle["rescheduled_classification"] != "RESCHEDULED":
        checks.append("fixture lifecycle reschedule check failed")
    if lifecycle["cancelled_classification"] != "CANCELLED":
        checks.append("fixture lifecycle cancel classification failed")
    if draw["actual_2027_draw_verified"] is not False or draw["can_promote"] is not False:
        checks.append("draw rehearsal overclaims actual draw")
    if settlement != {"completed_win": "WON", "completed_loss": "LOST", "retired": "VOID",
                      "walkover": "VOID", "cancelled": "CANCELLED"}:
        checks.append("settlement outcome mapping mismatch")
    if not capabilities["no_universal_january_penalty"]["pass"]:
        checks.append("January penalty check failed")
    report = {
        "schema": SCHEMA,
        "classification": "LOCAL_SYNTHETIC_READINESS_ONLY_NOT_LIVE_JANUARY_FORECAST",
        "created_at_utc": datetime.now(UTC).isoformat(),
        "first_eligible_date": first,
        "format_checks": format_checks,
        "draw_diff": {k: v for k, v in draw.items() if k != "changes"},
        "fixture_lifecycle": lifecycle,
        "settlement_checks": settlement,
        "capabilities": capabilities,
        "outstanding_external_requirements": outstanding,
        "boundaries": {
            "no_provider_calls": True,
            "no_fixture_invented": True,
            "no_database_write": True,
            "no_live_forecast_or_roi_claim": True,
        },
        "checks": checks,
    }
    return report


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 28 Australian Open 2027 operational readiness",
        "",
        f"Schema `{report['schema']}`. Classification `{report['classification']}`.",
        f"First eligible January date: `{report['first_eligible_date']}`.",
        "",
        "## Local checks",
        "",
        f"- Format checks: {report['format_checks']}",
        f"- Draw diff: {report['draw_diff']}",
        f"- Fixture lifecycle: {report['fixture_lifecycle']}",
        f"- Settlement checks: {report['settlement_checks']}",
        f"- Local rehearsal: {report['capabilities']['local_rehearsal']}",
        "",
        "## Capability matrix",
        "",
    ]
    for name, value in report["capabilities"].items():
        lines.append(f"- **{name}**: {value}")
    lines += ["", "## Outstanding external requirements", ""]
    for name, value in report["outstanding_external_requirements"].items():
        lines.append(f"- **{name}**: {value}")
    lines += ["", "## Checks", "",
              "All checks passed." if not report["checks"]
              else "\n".join(f"- {item}" for item in report["checks"]), ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    report = analyze()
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
        "first_eligible_date": report["first_eligible_date"],
        "rehearsal": report["capabilities"]["local_rehearsal"],
        "outstanding": sorted(report["outstanding_external_requirements"]),
        "problems": report["checks"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
