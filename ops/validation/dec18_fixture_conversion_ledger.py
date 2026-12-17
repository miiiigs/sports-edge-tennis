"""Denominator-preserving fixture conversion ledger (December 18).

Builds one row per originally eligible/targeted fixture and traces every stage
from eligibility through settlement/reconciliation.  Missing operational
evidence is labelled as missing evidence, never as genuine market
unavailability.  Supports two retained source populations without mixing them:

* P06 fixed research roster (681 rows, 675 eligible after the 30-minute
  pre-match screen; optional December 17 original-price crosswalk capsules);
* the retained operational 67-fixture fixed roster CSV produced by
  ``product_account_fixed_roster_20261215.py`` from the local read-only
  snapshot.

Fixture-level CSV may contain private data and is written outside the public
repository by the operator; only aggregate JSON/Markdown is committed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from dec17_integrated_selection_scorecard import (
    A1,
    A2,
    A3,
    EXPECTED,
    GRADE_CUTOFF,
    SPLIT,
    load_bound,
    p_one,
    present_grade,
    research_picks,
    stored_pick,
    ts,
    vote,
)
from dec17_original_price_crosswalk import (
    PRICE_HASHES,
    analyze as crosswalk_analyze,
    bound_bytes,
    classify_price,
    csv_rows,
)

SCHEMA = "DEC18_FIXTURE_CONVERSION_LEDGER_V1"
P06_STAGES = (
    "stage_1_original_eligibility",
    "stage_2_fixture_matching",
    "stage_3_targeting",
    "stage_4_a1_prediction",
    "stage_5_a2_prediction",
    "stage_6_a3_prediction",
    "stage_7_manager_decision",
    "stage_8_manager_exclusion_reason",
    "stage_9_bookmaker_acquisition_attempt",
    "stage_10_http_parsing_outcome",
    "stage_11_bookmaker_mapping",
    "stage_12_two_sided_price_availability",
    "stage_13_decision_time_validity",
    "stage_14_price_qualification",
    "stage_15_final_model_picks_eligibility",
    "stage_16_private_delivery",
    "stage_17_independent_receipt",
    "stage_18_settlement",
    "stage_19_reconciliation",
)
PRODUCT_STAGES = P06_STAGES


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _agent_state(body: dict | None) -> str:
    if not isinstance(body, dict):
        return "MISSING"
    status = body.get("status")
    if status == "ABSTAINED":
        return f"ABSTAINED:{body.get('reason') or 'UNSPECIFIED'}"
    if status == "PREDICTED":
        side = body.get("side")
        confidence = body.get("confidence")
        return f"PREDICTED:SIDE_{side}" if side in (1, 2) and confidence is not None else "PREDICTED:INVALID"
    return f"MISSING:{status}"


def _price_stage12(stage: str) -> str:
    return {
        "no_diagnostic_fixture": "NO_DIAGNOSTIC_FIXTURE_IN_ARCHIVE_NOT_MARKET_UNAVAILABLE",
        "same_run_and_cutoff_no_composite": "SAME_RUN_CUTOFF_NO_COMPOSITE_RETAINED",
        "other_run_or_cutoff_no_composite": "OTHER_RUN_OR_CUTOFF_NO_COMPOSITE_RETAINED",
        "composite_after_original_lock": "COMPOSITE_OBSERVATION_AFTER_ORIGINAL_LOCK_NOT_EXECUTABLE",
        "composite_unbound_or_clock_unknown": "COMPOSITE_UNBOUND_OR_CLOCK_UNKNOWN",
    }.get(stage, "UNCLASSIFIED_EVIDENCE_STATE")


def build_p06_ledger(roster: dict[int, dict], issues: dict[int, dict], grades: dict[int, dict],
                     *, diagnostic: list[dict] | None = None,
                     survivors: list[dict] | None = None,
                     direct: list[dict] | None = None,
                     named: list[dict] | None = None) -> list[dict[str, Any]]:
    if set(roster) != set(issues) or not set(grades) <= set(roster):
        raise ValueError("unmatched P06 membership")
    diag_by = {}
    if diagnostic is not None:
        for row in diagnostic:
            fid = int(row["match"])
            if fid <= 0 or fid in diag_by:
                raise ValueError("invalid/duplicate diagnostic fixture")
            diag_by[fid] = row
    survivor_by = {}
    if survivors is not None:
        for row in survivors:
            fid = int(row["match_id"])
            if fid <= 0 or fid in survivor_by:
                raise ValueError("invalid/duplicate survivor fixture")
            survivor_by[fid] = row
    direct_by: dict[int, list[dict]] = defaultdict(list)
    for row in direct or []:
        direct_by[int(row["match_id"])].append(row)
    named_by = {int(row["canonical_match_id_production"]): row for row in named or []}
    rows: list[dict[str, Any]] = []
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        if issue["players"] != fixture["players"] or (
                grade is not None and grade["players"] != fixture["players"]):
            raise ValueError("P06 participant orientation mismatch")
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        if asof > lock:
            raise ValueError("P06 issue cutoff after lock")
        eligible = lock <= start - timedelta(minutes=30)
        votes = issue["votes"]
        manager = issue["stored_manager"]
        manager_selected = manager.get("status") in ("CONSENSUS", "SELECTED")
        winner = present_grade(grade, lock) if eligible else None
        d = diag_by.get(fid)
        price_stage, same_run, same_cutoff = classify_price(issue, d) if diagnostic is not None else (
            "not_evaluated_no_price_archive", False, False)
        if diagnostic is not None:
            stage9 = "DIAGNOSTIC_ARCHIVE_ROW_PRESENT" if d else \
                "NO_DIAGNOSTIC_FIXTURE_IN_ARCHIVE_NOT_ACQUISITION_PROOF"
            stage11 = ("DIAGNOSTIC_BINDING_UNKNOWN" if d and d.get("binding") == "unknown"
                       else "DIAGNOSTIC_ROW_PRESENT_BINDING_UNSPECIFIED" if d else "NO_DIAGNOSTIC_ROW")
        else:
            stage9 = "PRICE_ARCHIVE_NOT_SUPPLIED"
            stage11 = "PRICE_ARCHIVE_NOT_SUPPLIED"
        grade_status = (grade or {}).get("status", "MISSING")
        if grade is None:
            settlement = "NO_GRADE_RECORD"
        elif winner is not None:
            settlement = "SPORTS_GRADE_COMPLETED_KNOWN_BY_CUTOFF"
        elif grade_status == "COMPLETED":
            settlement = "COMPLETED_GRADE_OUTSIDE_LOCK_OR_CUTOFF_WINDOW"
        else:
            settlement = f"SPORTS_GRADE_{grade_status}_NOT_COMPLETED"
        row = {
            "source_population": "P06_FIXED_ROSTER",
            "fixture_id": fid,
            "tour": fixture["tour"],
            "scheduled_start_utc": start.isoformat(),
            "issue_as_of_utc": asof.isoformat(),
            "locked_at_utc": lock.isoformat(),
            "original_run_id": issue["run_id"],
            "manager_policy_version": issue.get("policy_version"),
            "selection_period": "earlier" if lock < SPLIT else "later",
            P06_STAGES[0]: "ELIGIBLE" if eligible else "EXCLUDED_LATE_LOCK",
            P06_STAGES[1]: "MATCHED_ROSTER_ISSUE" + ("" if grade is not None else "_NO_GRADE_ROW"),
            P06_STAGES[2]: "TARGETED_ORIGINAL_ISSUE",
            P06_STAGES[3]: _agent_state(votes.get(A1)),
            P06_STAGES[4]: _agent_state(votes.get(A2)),
            P06_STAGES[5]: _agent_state(votes.get(A3)),
            P06_STAGES[6]: "CONSENSUS_SELECTED" if manager_selected else f"NO_BET:{manager.get('reason')}",
            P06_STAGES[7]: str(manager.get("reason")),
            P06_STAGES[8]: stage9,
            P06_STAGES[9]: "EVIDENCE_NOT_RETAINED_IN_SUPPLIED_SOURCES" if diagnostic is not None else "NOT_EVALUATED",
            P06_STAGES[10]: stage11,
            P06_STAGES[11]: _price_stage12(price_stage),
            P06_STAGES[12]: "NO_ORIGINAL_DECISION_TIME_EXECUTABLE_PRICE_ESTABLISHED",
            P06_STAGES[13]: "NOT_ESTABLISHED_NO_EXECUTABLE_PRICE",
            P06_STAGES[14]: "UNAVAILABLE_NO_EXECUTABLE_PRICE_OR_DELIVERY",
            P06_STAGES[15]: "DELIVERY_LEDGER_NOT_RETAINED_FOR_P06",
            P06_STAGES[16]: "INDEPENDENT_RECEIPT_NOT_RETAINED",
            P06_STAGES[17]: settlement,
            P06_STAGES[18]: "RECONCILED_TO_ORIGINAL_ROSTER",
            "winner_side": winner,
            "grade_status": grade_status,
            "first_unsupported_stage": "MANAGER_SELECTION_OR_PRICE_EVIDENCE_MISSING",
            "price_evidence_class": price_stage,
            "diagnostic_fixture_present": d is not None,
            "diagnostic_same_run": same_run,
            "diagnostic_same_cutoff": same_cutoff,
            "survivor_fixture_present": fid in survivor_by,
            "direct_decision_rows": len(direct_by.get(fid, [])),
            "named_two_price_fixture": fid in named_by,
            "player_names_excluded_from_aggregate": True,
        }
        if not eligible:
            row["first_unsupported_stage"] = "ORIGINAL_ELIGIBILITY_LATE_LOCK"
        elif not manager_selected:
            row["first_unsupported_stage"] = "MANAGER_SELECTION"
        rows.append(row)
    return rows


def _int(value: Any, default: int = 0) -> int:
    if value in (None, ""):
        return default
    return int(float(value))


def _bool(value: Any) -> bool:
    if isinstance(value, (int, float)):
        return value > 0
    text = str(value).strip().lower()
    if text in ("true", "yes"):
        return True
    if text in ("", "false", "no", "none", "null"):
        return False
    try:
        return float(text) > 0
    except ValueError:
        return False


def build_product_ledger(rows_in: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parse the retained operational 67-fixture product-account CSV."""
    if not isinstance(rows_in, list) or not rows_in:
        raise ValueError("empty product-account input")
    seen = set()
    rows = []
    for source in rows_in:
        fid = _int(source.get("match_id"))
        if fid <= 0 or fid in seen:
            raise ValueError("invalid/duplicate product fixture id")
        seen.add(fid)
        a1 = source.get("a1_first_status", "MISSING")
        a2 = source.get("a2_first_status", "MISSING")
        a3 = source.get("a3_first_status", "MISSING")
        def agent_label(status: str, reason: str) -> str:
            if status == "PREDICTED":
                return "PREDICTED"
            if status == "ABSTAINED":
                return f"ABSTAINED:{reason or 'UNSPECIFIED'}"
            return f"{status or 'MISSING'}:{reason or 'UNSPECIFIED'}"
        first_issue_selected = source.get("manager_first_status") == "CONSENSUS"
        ever_selected = _bool(source.get("manager_ever_consensus"))
        manager_label = (
            "FIRST_ISSUE_CONSENSUS_SELECTED" if first_issue_selected else
            "EVER_CONSENSUS_LATER_EVALUATION" if ever_selected else
            f"NO_CONSENSUS:{source.get('manager_latest_reason') or source.get('manager_first_reason')}")
        odds_rows = _int(source.get("raw_odds_observation_rows"))
        sharp_both = _bool(source.get("sharp_both_sides_open_snapshot"))
        decision_rows = _int(source.get("decision_rows"))
        bet_rows = _int(source.get("bet_decision_rows"))
        published_rows = _int(source.get("published_decision_rows"))
        delivery_rows = _int(source.get("delivery_event_rows"))
        settlement_rows = _int(source.get("settlement_rows"))
        first_stage = source.get("first_unsupported_stage") or ""
        first_reason = source.get("first_unsupported_reason") or ""
        if odds_rows > 0:
            stage9 = "RETAINED_ODDS_OBSERVATIONS_PRESENT"
        elif first_reason in ("MISSING_SHARP_REFERENCE", "NOT_MANAGER_ELIGIBLE"):
            stage9 = f"NO_RETAINED_ODDS_OBSERVATION:{first_reason}"
        else:
            stage9 = "NO_RETAINED_ODDS_OBSERVATION_ACQUISITION_ATTEMPT_NOT_PROVEN"
        stage12 = ("OPEN_TWO_SIDED_SHARP_SNAPSHOT_RETAINED" if sharp_both
                   else "NO_OPEN_TWO_SIDED_SHARP_SNAPSHOT_RETAINED")
        if _bool(source.get("bet_and_published_decision_rows")):
            stage14 = "PRICE_QUALIFIED_BET"
        elif decision_rows > 0:
            stage14 = f"NO_BET:{source.get('latest_decision_reason') or first_reason}"
        else:
            stage14 = "NO_DECISION_RECORD"
        if published_rows > 0:
            stage15 = "PUBLISHED_DECISION_PRESENT"
        elif first_stage == "PRICE_QUALIFICATION":
            stage15 = f"NOT_ELIGIBLE_PRICE_QUALIFICATION:{first_reason}"
        elif first_stage == "MANAGER_SELECTION":
            stage15 = f"NOT_ELIGIBLE_MANAGER_SELECTION:{first_reason}"
        elif first_stage == "BOOKMAKER_ACQUISITION":
            stage15 = f"NOT_ELIGIBLE_BOOKMAKER_ACQUISITION:{first_reason}"
        else:
            stage15 = "NOT_PUBLISHED"
        if delivery_rows > 0:
            stage16 = "DELIVERY_EVENT_PRESENT"
        else:
            stage16 = "DELIVERY_RECEIPT_UNAVAILABLE_NOT_ZERO_DELIVERY"
        if settlement_rows > 0:
            stage18 = "CANONICAL_SPORTING_SETTLEMENT_RECORDED:" + (
                source.get("settlement_statuses") or "UNKNOWN")
        else:
            stage18 = "NO_SETTLEMENT_RECORD"
        rows.append({
            "source_population": "PRODUCT_ACCOUNT_67_FIXED_ROSTER",
            "fixture_id": fid,
            "tour": source.get("tour") or source.get("tour_scope"),
            "tournament": source.get("tournament_name"),
            "surface": source.get("surface"),
            "scheduled_start_utc": source.get("scheduled_start_at_utc"),
            "original_run_id": _int(source.get("roster_run_id")),
            "selection_period": "operational_single_day",
            PRODUCT_STAGES[0]: "ROSTER_TARGETED",
            PRODUCT_STAGES[1]: "MATCHED_VERSION_BOUND" if source.get("match_version_id") else "MATCHED_VERSION_MISSING",
            PRODUCT_STAGES[2]: "TARGETED_EXPLICIT_ROSTER",
            PRODUCT_STAGES[3]: agent_label(a1, source.get("a1_first_reason", "")),
            PRODUCT_STAGES[4]: agent_label(a2, source.get("a2_first_reason", "")),
            PRODUCT_STAGES[5]: agent_label(a3, source.get("a3_first_reason", "")),
            PRODUCT_STAGES[6]: manager_label,
            PRODUCT_STAGES[7]: source.get("manager_first_reason") if first_issue_selected else
                (source.get("manager_latest_reason") or source.get("manager_first_reason")),
            PRODUCT_STAGES[8]: stage9,
            PRODUCT_STAGES[9]: "NOT_LINKABLE_TO_FIXTURE_IN_RETAINED_LEDGER_SOURCE",
            PRODUCT_STAGES[10]: source.get("odds_bookmakers") or "NO_BOOKMAKER_OBSERVED",
            PRODUCT_STAGES[11]: stage12,
            PRODUCT_STAGES[12]: (
                f"DECISION_TIME_POLICY_OUTCOME:{source.get('latest_decision_status') or 'UNKNOWN'}:"
                f"{source.get('latest_decision_reason') or first_reason}"
                if decision_rows > 0 else "NO_RETAINED_DECISION_RECORD"),
            PRODUCT_STAGES[13]: stage14,
            PRODUCT_STAGES[14]: stage15,
            PRODUCT_STAGES[15]: stage16,
            PRODUCT_STAGES[16]: "INDEPENDENT_RECEIPT_UNAVAILABLE_IN_RETAINED_SOURCE",
            PRODUCT_STAGES[17]: stage18,
            PRODUCT_STAGES[18]: "RECONCILED_TO_FIXED_ROSTER",
            "winner_side": None,
            "grade_status": None,
            "first_unsupported_stage": first_stage or "UNSPECIFIED",
            "first_unsupported_reason": first_reason or "UNSPECIFIED",
            "raw_odds_observation_rows": odds_rows,
            "sharp_snapshot_rows": _int(source.get("sharp_snapshot_rows")),
            "offered_snapshot_rows": _int(source.get("offered_snapshot_rows")),
            "decision_rows": decision_rows,
            "bet_decision_rows": bet_rows,
            "published_decision_rows": published_rows,
            "delivery_event_rows": delivery_rows,
            "settlement_rows": settlement_rows,
            "player_names_excluded_from_aggregate": True,
        })
    return rows


def apply_operational_enrichment(rows: list[dict[str, Any]],
                                 enrichment: dict[str, dict[str, Any]]) -> int:
    """Apply fixture-level request/raw linkage audit classifications in place.

    Returns the number of enriched rows.  Missing fixture keys remain on the
    original retained-source classification; no evidence is invented.
    """
    applied = 0
    for row in rows:
        item = enrichment.get(str(row["fixture_id"]))
        if not item:
            continue
        for target_key, source_key in (
            ("stage_9_bookmaker_acquisition_attempt", "stage_9_acquisition_attempt"),
            ("stage_10_http_parsing_outcome", "stage_10_http_parsing_outcome"),
            ("stage_11_bookmaker_mapping", "stage_11_bookmaker_mapping"),
        ):
            value = item.get(source_key)
            if value:
                row[target_key] = str(value)
        row["raw_observation_rows_from_audit"] = item.get("raw_rows")
        row["unmatched_raw_rows_from_audit"] = item.get("unmatched_raw_rows")
        applied += 1
    return applied


def validate_ledger(rows: list[dict[str, Any]], *, expected_count: int,
                    source_population: str) -> list[str]:
    problems: list[str] = []
    if len(rows) != expected_count:
        problems.append(f"row count {len(rows)} != expected {expected_count}")
    ids = [row["fixture_id"] for row in rows]
    if len(ids) != len(set(ids)):
        problems.append("duplicate fixture_id inflation detected")
    if any(type(fid) is not int or fid <= 0 for fid in ids):
        problems.append("invalid fixture_id detected")
    if any(row.get("source_population") != source_population for row in rows):
        problems.append("mixed source populations")
    stages = P06_STAGES if source_population == "P06_FIXED_ROSTER" else PRODUCT_STAGES
    for row in rows:
        fid = row["fixture_id"]
        for stage in stages:
            if not row.get(stage):
                problems.append(f"{fid}: empty {stage}")
        # Cutoff consistency for P06 rows.
        if source_population == "P06_FIXED_ROSTER":
            try:
                asof = ts(row["issue_as_of_utc"])
                lock = ts(row["locked_at_utc"])
                start = ts(row["scheduled_start_utc"])
            except Exception:
                problems.append(f"{fid}: invalid time field")
                continue
            if asof > lock:
                problems.append(f"{fid}: issue cutoff after lock")
            if row[stages[0]] == "ELIGIBLE" and lock > start - timedelta(minutes=30):
                problems.append(f"{fid}: eligible row violates 30-minute lead")
            if row[stages[6]] == "CONSENSUS_SELECTED" and row[stages[4]].startswith("ABSTAINED"):
                # A2 was the only second agent available on P06 (A3 always abstained).
                problems.append(f"{fid}: Manager consensus with A2 abstained and A3 abstained")
        else:
            # Operational lifecycle checks.
            if _int(row.get("published_decision_rows")) > 0 and _int(row.get("bet_decision_rows")) <= 0:
                problems.append(f"{fid}: published decision without price-qualified BET")
            if _int(row.get("settlement_rows")) > 0 and _int(row.get("published_decision_rows")) <= 0:
                problems.append(f"{fid}: settlement without published decision")
            if row[stages[14]] == "PUBLISHED_DECISION_PRESENT" and not (
                    row[stages[6]].endswith("CONSENSUS_SELECTED") or
                    row[stages[6]] == "EVER_CONSENSUS_LATER_EVALUATION"):
                problems.append(f"{fid}: publication without Manager consensus")
    return problems


def summarize(rows: list[dict[str, Any]], *, source_population: str) -> dict[str, Any]:
    stages = P06_STAGES if source_population == "P06_FIXED_ROSTER" else PRODUCT_STAGES
    waterfall = {}
    for stage in stages:
        waterfall[stage] = dict(sorted(Counter(str(row.get(stage, "MISSING")) for row in rows).items()))
    transitions = {}
    if source_population == "PRODUCT_ACCOUNT_67_FIXED_ROSTER":
        def count(predicate) -> int:
            return sum(1 for row in rows if predicate(row))
        selected_first = lambda row: row.get(stages[6]) == "FIRST_ISSUE_CONSENSUS_SELECTED"
        selected_any = lambda row: row.get(stages[6]) in (
            "FIRST_ISSUE_CONSENSUS_SELECTED", "EVER_CONSENSUS_LATER_EVALUATION")
        sharp = lambda row: str(row.get(stages[11], "")).startswith("OPEN_TWO_SIDED")
        price_bet = lambda row: row.get(stages[13]) == "PRICE_QUALIFIED_BET"
        published = lambda row: row.get(stages[14]) == "PUBLISHED_DECISION_PRESENT"
        transitions = {
            "first_issue_manager_selected": count(selected_first),
            "any_evaluation_manager_selected": count(selected_any),
            "open_two_sided_sharp_snapshot": count(sharp),
            "any_selected_and_open_two_sided_sharp": count(lambda row: selected_any(row) and sharp(row)),
            "price_qualified_bet": count(price_bet),
            "published_decision": count(published),
            "published_and_settlement_recorded": count(
                lambda row: published(row) and str(row.get(stages[17], "")).startswith(
                    "CANONICAL_SPORTING_SETTLEMENT_RECORDED")),
            "delivery_receipt_unavailable_not_zero_delivery": count(
                lambda row: row.get(stages[15]) == "DELIVERY_RECEIPT_UNAVAILABLE_NOT_ZERO_DELIVERY"),
            "independent_receipt_unavailable": count(
                lambda row: row.get(stages[16]) == "INDEPENDENT_RECEIPT_UNAVAILABLE_IN_RETAINED_SOURCE"),
        }
    return {
        "schema": SCHEMA,
        "source_population": source_population,
        "fixture_rows": len(rows),
        "unique_fixture_ids": len({row["fixture_id"] for row in rows}),
        "tours": dict(sorted(Counter(str(row.get("tour") or "UNKNOWN") for row in rows).items())),
        "waterfall": waterfall,
        "transition_counts": transitions,
        "first_unsupported_stage_counts": dict(sorted(
            Counter(str(row.get("first_unsupported_stage") or "UNSPECIFIED") for row in rows).items())),
        "first_unsupported_reason_counts": dict(sorted(
            Counter(str(row.get("first_unsupported_reason") or "UNSPECIFIED") for row in rows).items()))
            if source_population != "P06_FIXED_ROSTER" else {},
        "price_evidence_classes": dict(sorted(
            Counter(str(row.get("price_evidence_class") or "UNKNOWN") for row in rows).items())),
        "stage_12_bookmaker_mapping_counts": dict(list(sorted(
            Counter(str(row.get(stages[10]) or "UNKNOWN") for row in rows).items()))[:40]),
    }


def p06_summary(rows: list[dict[str, Any]], roster: dict[int, dict], issues: dict[int, dict],
                grades: dict[int, dict], *, diagnostic, survivors, direct, named) -> dict[str, Any]:
    base = summarize(rows, source_population="P06_FIXED_ROSTER")
    # Reuse the existing crosswalk aggregate for the exact per-arm price classes.
    if diagnostic is not None:
        cross = crosswalk_analyze(roster, issues, grades, diagnostic, survivors or [],
                                  direct or [], named or [])
        base["crosswalk_eligible_arm_price_evidence"] = {
            arm: {
                "fixtures": block["fixtures"],
                "graded": block["graded"],
                "correct": block["correct"],
                "evidence_classes": block["price_evidence_classes"],
                "original_executable_price_rows_established":
                    block["original_executable_price_rows_established_from_supplied_sources"],
                "commercial_return": block["commercial_return"],
            }
            for arm, block in cross["groups"]["eligible"]["arms"].items()
        }
        base["crosswalk_source_hashes"] = cross["source_sha256"]
        base["crosswalk_source_counts"] = cross["source_counts"]
    return base


def write_csv(path: Path, rows: list[dict[str, Any]], stages: tuple[str, ...]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["source_population", "fixture_id", "tour", "scheduled_start_utc",
                  "original_run_id", "selection_period", *stages,
                  "first_unsupported_stage", "first_unsupported_reason",
                  "winner_side", "grade_status"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p06-dir", type=Path, default=None)
    parser.add_argument("--price-dir", type=Path, default=None)
    parser.add_argument("--product-account-csv", type=Path, default=None)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--fixture-csv", type=Path, default=None,
                        help="optional private fixture-level ledger CSV outside the public repo")
    parser.add_argument("--enrichment-json", type=Path, default=None,
                        help="optional fixture-level operational audit enrichment mapping")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if bool(args.p06_dir) == bool(args.product_account_csv):
        parser.error("choose exactly one of --p06-dir or --product-account-csv")
    output: dict[str, Any] = {
        "schema": SCHEMA,
        "classification": "HISTORICAL_OPERATIONAL_RECONCILIATION_NOT_PROSPECTIVE",
        "checks": [],
    }
    problems: list[str] = []
    if args.p06_dir:
        roster = load_bound(args.p06_dir / "roster.jsonl")
        issues = load_bound(args.p06_dir / "issues.jsonl")
        grades = load_bound(args.p06_dir / "grades.jsonl")
        diag = survivor = direct = named = None
        price_hashes = {}
        if args.price_dir:
            diag = csv_rows(args.price_dir / "november.csv")
            survivor = csv_rows(args.price_dir / "survivor_501_reconciliation.csv")
            direct = csv_rows(args.price_dir / "direct_decision_lineage.csv")
            named = json.loads(bound_bytes(args.price_dir / "named_prices.json"))["evidence"]
            price_hashes = dict(PRICE_HASHES)
        rows = build_p06_ledger(roster, issues, grades, diagnostic=diag,
                                survivors=survivor, direct=direct, named=named)
        eligible_rows = [row for row in rows if row[P06_STAGES[0]] == "ELIGIBLE"]
        problems = validate_ledger(eligible_rows, expected_count=675,
                                   source_population="P06_FIXED_ROSTER")
        summary = p06_summary(rows, roster, issues, grades, diagnostic=diag,
                              survivors=survivor, direct=direct, named=named)
        summary["roster_rows"] = len(rows)
        summary["eligible_rows"] = len(eligible_rows)
        summary["source_hashes"] = {**EXPECTED, **price_hashes}
        summary["eligible_fixture_rows"] = len(eligible_rows)
        summary["missing_source_notes"] = {
            "http_parsing_stage": "Original HTTP/parsing outcomes are not present in the P06 or price-capsule archives.",
            "independent_delivery_receipt": "No P06 fixture-level delivery ledger or independent receipt is retained.",
            "original_executable_prices": "Zero original-time executable two-sided price pairs established from supplied archives; not zero historical market availability.",
            "warm_cache_correction": "The December 17 warm-cache all-board omission containment is an engineering correction on the review branch; it does not retroactively create P06 acquisition evidence.",
        }
        output.update(summary)
        if args.fixture_csv:
            write_csv(args.fixture_csv, rows, P06_STAGES)
    else:
        with args.product_account_csv.open(encoding="utf-8-sig", newline="") as handle:
            input_rows = list(csv.DictReader(handle))
        rows = build_product_ledger(input_rows)
        enrichment_applied = 0
        if args.enrichment_json:
            enrichment = json.loads(args.enrichment_json.read_text(encoding="utf-8"))
            enrichment_applied = apply_operational_enrichment(rows, enrichment)
        problems = validate_ledger(rows, expected_count=len(input_rows),
                                   source_population="PRODUCT_ACCOUNT_67_FIXED_ROSTER")
        summary = summarize(rows, source_population="PRODUCT_ACCOUNT_67_FIXED_ROSTER")
        summary["source_csv_sha256"] = _sha256(args.product_account_csv)
        summary["operational_enrichment_rows_applied"] = enrichment_applied
        if args.enrichment_json:
            summary["operational_enrichment_sha256"] = _sha256(args.enrichment_json)
        summary["missing_source_notes"] = {
            "acquisition_http_parsing_mapping": "The retained snapshot request ledger has no fixture-level join key; HTTP/parsing/bookmaker-mapping stages are not attributable per fixture from retained evidence.",
            "delivery_receipt": "forward_delivery_events has 0 retained rows; this is unavailable delivery evidence, not proof of zero delivery.",
            "independent_receipt": "No independent receipt ledger exists in the retained snapshot.",
            "warm_cache_correction": "The warm-cache correction is implemented on the review branch and tested separately; this snapshot predates it.",
        }
        output.update(summary)
        if args.fixture_csv:
            write_csv(args.fixture_csv, rows, PRODUCT_STAGES)
    output["checks"] = problems
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(output, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    lines = [
        "# Fixture conversion ledger",
        "",
        f"Schema `{output['schema']}` — source population `{output['source_population']}`.",
        "",
        f"Fixture rows: {output['fixture_rows']}; unique IDs: {output['unique_fixture_ids']}; tours: {output['tours']}.",
        "",
        "## Conversion waterfall",
        "",
        "| Stage | Classifications |",
        "|---|---|",
    ]
    for stage, counts in output["waterfall"].items():
        lines.append(f"| {stage} | {counts} |")
    lines += [
        "",
        "## First unsupported stage",
        "",
        f"{output['first_unsupported_stage_counts']}",
        "",
    ]
    if output.get("first_unsupported_reason_counts"):
        lines += ["## First unsupported reason", "", f"{output['first_unsupported_reason_counts']}", ""]
    lines += [
        "## Checks",
        "",
        "All consistency checks passed." if not problems else "\n".join(f"- {p}" for p in problems),
        "",
    ]
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    if args.check and problems:
        print(json.dumps(problems, indent=2))
        return 2
    print(json.dumps({"fixture_rows": output["fixture_rows"],
                      "eligible_rows": output.get("eligible_rows"),
                      "problems": problems}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
