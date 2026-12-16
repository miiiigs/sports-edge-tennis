"""Read-only fixed-roster production account for recent prediction runs.

Extends the established first-issued production account to an explicitly
retained predecision roster (for example runs 3435 and 3436). The generator
keeps every distinct fixture in the supplied runs and separates:

* original membership from repeated evaluation rows,
* canonical first issue from later evaluations,
* distinct fixtures from repeated Manager decisions,
* missing result evidence from zero or void outcomes.

It is read-only, uses one repeatable-read snapshot and never calls a provider,
publishes or changes production state. Fixture-level output is private.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any, Iterable, Mapping

import psycopg

from sports_edge_tennis.validation.manager_abc_first_issue_ablation import (
    CODES, _utc,
)

VERSION = "RECENT_PRODUCT_ACCOUNT_V1"
A1, A2, A3 = CODES
COMPLETED = "COMPLETED"
VOID_STATUSES = frozenset({"RETIRED", "WALKOVER", "DEFAULTED", "CANCELLED"})
RESULT_STATUSES = frozenset({"COMPLETED", "RETIRED", "WALKOVER", "DEFAULTED",
                             "CANCELLED", "PENDING", "UNRESOLVED"})
PREMATCH_MINUTES = 30

FIXTURE_FIELDS = (
    "match_id", "tour", "draw_class", "match_version_id", "match_start_at",
    "roster_run_ids", "roster_run_count", "roster_contains_original_issue",
    "first_issue_run_id", "first_issue_issued_at", "first_issue_relation",
    "evaluation_rows_completed_total", "evaluation_run_count",
    "roster_evaluation_rows", "roster_run_decision_rows",
    "decision_rows_total", "decision_run_count", "latest_decision_run_id",
    "latest_decision_status", "latest_decision_reason",
    "first_issue_a1_status", "first_issue_a1_side", "first_issue_a1_p1",
    "first_issue_a2_status", "first_issue_a2_side", "first_issue_a2_p1",
    "first_issue_a3_status", "first_issue_a3_reason",
    "first_issue_manager_status", "first_issue_manager_reason",
    "first_issue_manager_side", "first_issue_manager_p1",
    "roster_latest_run_id", "roster_latest_a1_status",
    "roster_latest_a2_status", "roster_latest_a3_status",
    "roster_latest_manager_status", "roster_latest_manager_reason",
    "result_evidence_state", "result_status", "result_winner_side",
    "result_known_at", "result_evidence_ref",
)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("stored timestamp lacks timezone")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _decimal(value: Any, label: str) -> Decimal | None:
    if value is None:
        return None
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid decimal for {label}") from exc
    if not result.is_finite():
        raise ValueError(f"non-finite decimal for {label}")
    return result


def oriented_p1(side: Any, confidence: Any, *, label: str = "probability") -> str | None:
    """Convert stored selected-side confidence to player-one probability.

    Decimal arithmetic preserves source precision exactly. Side two is
    complemented with enough local decimal context; no float conversion or
    display rounding occurs.
    """
    p = _decimal(confidence, label)
    if p is None:
        return None
    if not Decimal("0") < p < Decimal("1"):
        raise ValueError(f"{label} must be strictly between zero and one")
    if side in (1, "1"):
        return format(p, "f")
    if side in (2, "2"):
        digits = p.as_tuple().digits
        precision = max(50, len(digits) + abs(p.as_tuple().exponent) + 4)
        with localcontext() as context:
            context.prec = precision
            return format(Decimal(1) - p, "f")
    raise ValueError("selected side must be 1 or 2")


def _score_arm(rows: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    issued = abstained = missing = invalid = 0
    graded = correct = 0
    brier_values: list[float] = []
    log_values: list[float] = []
    for row in rows:
        record = row[arm]
        state = record["state"]
        if state == "ABSTAINED":
            abstained += 1
            continue
        if state == "MISSING":
            missing += 1
            continue
        if state != "ISSUED":
            invalid += 1
            continue
        issued += 1
        winner = row["result_winner_side"]
        if row["result_status"] != COMPLETED or winner not in (1, 2):
            continue
        graded += 1
        won = int(record["side"] == winner)
        correct += won
        confidence = float(record["confidence"])
        brier_values.append((confidence - won) ** 2)
        clipped = min(max(confidence, 1e-12), 1 - 1e-12)
        log_values.append(-math.log(clipped if won else 1 - clipped))
    return {
        "issued": issued,
        "abstained": abstained,
        "missing_row": missing,
        "invalid": invalid,
        "graded_completed": graded,
        "ungraded_issued": issued - graded,
        "correct": correct if graded else None,
        "accuracy": round(correct / graded, 6) if graded else None,
        "mean_brier": round(math.fsum(brier_values) / graded, 6) if graded else None,
        "mean_log_loss": round(math.fsum(log_values) / graded, 6) if graded else None,
        "score_status": ("AVAILABLE" if graded
                         else "UNAVAILABLE_NO_COMPLETED_OUTCOME_EVIDENCE"),
    }


def _result_state(observation: Mapping[str, Any] | None,
                  start: datetime | None, as_of: datetime) -> tuple[str, str | None]:
    if observation is not None:
        status = str(observation["outcome_status"] or "UNRESOLVED")
        if status not in RESULT_STATUSES:
            return "UNRECOGNIZED_RESULT_STATUS", status
        if status == COMPLETED:
            if observation.get("winner_side") in (1, 2):
                return "COMPLETED_WITH_WINNER", status
            return "COMPLETED_MISSING_WINNER_EVIDENCE", status
        if status in VOID_STATUSES:
            return "TERMINAL_NONCOMPLETED_VOID", status
        return "PENDING_OR_UNRESOLVED", status
    if start is None:
        return "MISSING_RESULT_OBSERVATION_UNKNOWN_START", None
    if start > as_of:
        return "NO_RESULT_OBSERVATION_NOT_YET_STARTED", None
    return "MISSING_RESULT_OBSERVATION_AFTER_START", None


def _prediction_account(prediction: Mapping[str, Any] | None) -> dict[str, Any]:
    if prediction is None:
        return {"state": "MISSING", "status": None, "side": None,
                "confidence": None, "p1": None, "reason": None}
    status = str(prediction.get("prediction_status") or "UNKNOWN")
    side = prediction.get("selection_side")
    probability = prediction.get("win_probability")
    if status == "PREDICTED" and side in (1, 2) and probability is not None:
        p = _decimal(probability, "win_probability")
        if not Decimal("0") < p < Decimal("1"):
            raise ValueError("invalid predicted probability")
        return {"state": "ISSUED", "status": status, "side": side,
                "confidence": format(p, "f"),
                "p1": oriented_p1(side, p), "reason": None}
    if status == "ABSTAINED":
        if side is not None or probability is not None:
            raise ValueError("abstention carries a side or probability")
        return {"state": "ABSTAINED", "status": status, "side": None,
                "confidence": None, "p1": None,
                "reason": prediction.get("abstain_reason_code")}
    raise ValueError("unrecognized prediction status or incomplete prediction")


def _manager_account(manager: Mapping[str, Any] | None) -> dict[str, Any]:
    if manager is None:
        return {"state": "MISSING", "status": None, "side": None,
                "confidence": None, "p1": None, "reason": None}
    status = str(manager.get("manager_status") or "UNKNOWN")
    side = manager.get("selected_side")
    probability = manager.get("consensus_probability")
    reason = manager.get("reason_code")
    if status == "CONSENSUS" and side in (1, 2) and probability is not None:
        p = _decimal(probability, "consensus_probability")
        if not Decimal("0") < p < Decimal("1"):
            raise ValueError("invalid Manager probability")
        return {"state": "ISSUED", "status": status, "side": side,
                "confidence": format(p, "f"),
                "p1": oriented_p1(side, p), "reason": reason}
    if status == "NO_BET":
        if side is not None or probability is not None:
            raise ValueError("NO_BET carries a selection or probability")
        return {"state": "ABSTAINED", "status": status, "side": None,
                "confidence": None, "p1": None, "reason": reason}
    if status in ("ABSTAINED", "NOT_ELIGIBLE", "MISSING"):
        return {"state": "ABSTAINED", "status": status, "side": None,
                "confidence": None, "p1": None, "reason": reason}
    raise ValueError("unrecognized Manager status")


def build_account(
    *,
    roster_rows: Iterable[Mapping[str, Any]],
    evaluations: Mapping[int, list[Mapping[str, Any]]],
    fixture_details: Mapping[int, Mapping[str, Any]],
    as_of: datetime,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Pure account builder from already-read database snapshots."""
    as_of = _utc(as_of)
    by_fixture: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    seen_memberships: set[tuple[int, int]] = set()
    for membership in roster_rows:
        mid = int(membership["match_id"])
        run_id = int(membership["prediction_run_id"])
        if (mid, run_id) in seen_memberships:
            raise ValueError("duplicate roster run/fixture membership")
        seen_memberships.add((mid, run_id))
        by_fixture[mid].append(membership)
    if not by_fixture:
        raise ValueError("roster has no fixture membership")

    rows: list[dict[str, Any]] = []
    arm_records: list[dict[str, Any]] = []
    for match_id in sorted(by_fixture):
        memberships = sorted(by_fixture[match_id],
                             key=lambda item: int(item["prediction_run_id"]))
        roster_run_ids = [int(item["prediction_run_id"]) for item in memberships]
        detail = fixture_details.get(match_id)
        if detail is None:
            raise ValueError(f"fixture {match_id} lacks fixture details")
        evaluation_rows = sorted(evaluations.get(match_id, []),
                                 key=lambda item: (item["prediction_finalized_at"],
                                                   int(item["prediction_run_id"])))
        if not evaluation_rows:
            raise ValueError(f"fixture {match_id} lacks production evaluation evidence")
        first = evaluation_rows[0]
        first_run_id = int(first["prediction_run_id"])
        first_issued = first["prediction_finalized_at"]
        contains_original = first_run_id in roster_run_ids
        relation = ("ROSTER_CONTAINS_CANONICAL_FIRST_ISSUE" if contains_original
                    else "ROSTER_IS_LATER_EVALUATION_ONLY")

        version = detail.get("match_version") or {}
        tour = version.get("tour_scope")
        if tour not in ("ATP_MAIN", "CHALLENGER"):
            raise ValueError(f"fixture {match_id} has no valid ATP/CHALLENGER PIT tour")
        qualifying = version.get("qualifying_flag")
        round_code = str(version.get("round_code") or "").upper()
        if qualifying is True or round_code.startswith("Q"):
            draw_class = "QUALIFYING"
        elif qualifying is False:
            draw_class = "MAIN"
        else:
            draw_class = "UNKNOWN"

        first_predictions = {r["agent_code"]: dict(r)
                             for r in detail.get("first_predictions", [])}
        if len(first_predictions) != len(detail.get("first_predictions", [])):
            raise ValueError(f"duplicate first-issue prediction for fixture {match_id}")
        latest_run_id = int(detail.get("roster_latest_run_id") or max(roster_run_ids))
        latest_predictions = {r["agent_code"]: dict(r)
                              for r in detail.get("roster_latest_predictions", [])}
        first_manager = detail.get("first_manager")
        latest_manager = detail.get("roster_latest_manager")

        a1 = _prediction_account(first_predictions.get(A1))
        a2 = _prediction_account(first_predictions.get(A2))
        a3_row = first_predictions.get(A3)
        if a3_row is None:
            a3_state = "MISSING"
            a3_reason = None
            a3_metric = {"state": "MISSING"}
        else:
            a3_status = str(a3_row.get("prediction_status") or "UNKNOWN")
            if a3_status == "ABSTAINED":
                if (a3_row.get("selection_side") is not None
                        or a3_row.get("win_probability") is not None):
                    raise ValueError("Agent 3 abstention carries a value")
                a3_state = "ABSTAINED"
                a3_reason = a3_row.get("abstain_reason_code")
                a3_metric = {"state": "ABSTAINED"}
            elif a3_status == "PREDICTED":
                a3_issued = _prediction_account(a3_row)
                a3_state = "ACTIVE"
                a3_reason = None
                a3_metric = {"state": "ISSUED", "side": a3_issued["side"],
                             "confidence": a3_issued["confidence"]}
            else:
                raise ValueError("unrecognized Agent 3 status")
        manager = _manager_account(first_manager)

        observation = detail.get("result_observation")
        winner = observation.get("winner_side") if observation else None
        if winner not in (1, 2):
            winner = None
        result_status = str(observation["outcome_status"]) if observation else None
        result_known = observation.get("known_at") if observation else None
        result_state, _ = _result_state(observation, version.get("match_start_at"), as_of)

        decisions = list(detail.get("decisions") or [])
        decision_runs = {int(d["prediction_run_id"]) for d in decisions
                         if d.get("prediction_run_id") is not None}
        latest_decision = decisions[-1] if decisions else None
        roster_decision_rows = sum(
            1 for d in decisions if d.get("prediction_run_id") in set(roster_run_ids)
        )

        rows.append({
            "match_id": match_id,
            "tour": tour,
            "draw_class": draw_class,
            "match_version_id": version.get("match_version_id"),
            "match_start_at": _iso(version.get("match_start_at")),
            "roster_run_ids": ";".join(str(value) for value in roster_run_ids),
            "roster_run_count": len(roster_run_ids),
            "roster_contains_original_issue": contains_original,
            "first_issue_run_id": first_run_id,
            "first_issue_issued_at": _iso(first_issued),
            "first_issue_relation": relation,
            "evaluation_rows_completed_total": len(evaluation_rows),
            "evaluation_run_count": len({int(e["prediction_run_id"]) for e in evaluation_rows}),
            "roster_evaluation_rows": len(roster_run_ids),
            "roster_run_decision_rows": roster_decision_rows,
            "decision_rows_total": len(decisions),
            "decision_run_count": len(decision_runs),
            "latest_decision_run_id": (latest_decision.get("prediction_run_id")
                                       if latest_decision else None),
            "latest_decision_status": (latest_decision.get("decision_status")
                                       if latest_decision else None),
            "latest_decision_reason": (latest_decision.get("reason_code")
                                       if latest_decision else None),
            "first_issue_a1_status": a1["status"],
            "first_issue_a1_side": a1["side"],
            "first_issue_a1_p1": a1["p1"],
            "first_issue_a2_status": a2["status"],
            "first_issue_a2_side": a2["side"],
            "first_issue_a2_p1": a2["p1"],
            "first_issue_a3_status": a3_state,
            "first_issue_a3_reason": a3_reason,
            "first_issue_manager_status": manager["status"],
            "first_issue_manager_reason": manager["reason"],
            "first_issue_manager_side": manager["side"],
            "first_issue_manager_p1": manager["p1"],
            "roster_latest_run_id": latest_run_id,
            "roster_latest_a1_status": (latest_predictions.get(A1) or {}).get("prediction_status"),
            "roster_latest_a2_status": (latest_predictions.get(A2) or {}).get("prediction_status"),
            "roster_latest_a3_status": (latest_predictions.get(A3) or {}).get("prediction_status"),
            "roster_latest_manager_status": (latest_manager or {}).get("manager_status"),
            "roster_latest_manager_reason": (latest_manager or {}).get("reason_code"),
            "result_evidence_state": result_state,
            "result_status": result_status,
            "result_winner_side": winner,
            "result_known_at": _iso(result_known),
            "result_evidence_ref": (
                f"match_result_observations:{observation['match_result_observation_id']}"
                if observation else None
            ),
        })
        arm_records.append({
            "result_status": result_status,
            "result_winner_side": winner,
            A1: ({ "state": "ISSUED", "side": a1["side"], "confidence": a1["confidence"]}
                 if a1["state"] == "ISSUED" else {"state": a1["state"].replace("MISSING", "MISSING")}),
            A2: ({ "state": "ISSUED", "side": a2["side"], "confidence": a2["confidence"]}
                 if a2["state"] == "ISSUED" else {"state": a2["state"]}),
            A3: a3_metric,
            "manager": ({ "state": "ISSUED", "side": manager["side"],
                          "confidence": manager["confidence"]}
                        if manager["state"] == "ISSUED"
                        else {"state": manager["state"]}),
        })

    summary = _summarize(rows, fixture_details, arm_records, as_of=as_of)
    exported = [{key: row[key] for key in FIXTURE_FIELDS} for row in rows]
    return exported, summary


def _summarize(
    rows: list[dict[str, Any]],
    fixture_details: Mapping[int, Mapping[str, Any]],
    arm_records: list[dict[str, Any]],
    *,
    as_of: datetime,
) -> dict[str, Any]:
    evaluation_distribution = Counter(row["evaluation_rows_completed_total"] for row in rows)
    decision_row_counts = Counter(row["decision_rows_total"] for row in rows)
    result_states = Counter(row["result_evidence_state"] for row in rows)
    result_statuses = Counter(row["result_status"] for row in rows if row["result_status"])
    first_issue_runs = Counter(row["first_issue_run_id"] for row in rows)
    relations = Counter(row["first_issue_relation"] for row in rows)
    first_manager_reasons = Counter(
        str(row["first_issue_manager_reason"]) for row in rows
        if row["first_issue_manager_status"] != "CONSENSUS"
    )
    decision_statuses = Counter()
    decision_reasons = Counter()
    for detail in fixture_details.values():
        for decision in detail.get("decisions") or []:
            decision_statuses[str(decision.get("decision_status"))] += 1
            decision_reasons[str(decision.get("reason_code"))] += 1
    completed_rows = [r for r in rows if r["result_status"] == COMPLETED
                      and r["result_winner_side"] in (1, 2)]
    arms = {
        "a1_surface_elo": _score_arm(arm_records, A1),
        "a2_hierarchical_markov": _score_arm(arm_records, A2),
        "agent3_intransitivity": _score_arm(arm_records, A3),
        "actual_manager": _score_arm(arm_records, "manager"),
    }
    missing_states = {
        state: count for state, count in result_states.items()
        if state.startswith("MISSING_RESULT_OBSERVATION")
        or state == "NO_RESULT_OBSERVATION_NOT_YET_STARTED"
    }
    return {
        "version": VERSION,
        "as_of_utc": _iso(as_of),
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "source_mode": "READ_ONLY_REPEATABLE_READ",
        "roster": {
            "distinct_fixtures": len(rows),
            "membership_rows": sum(row["roster_run_count"] for row in rows),
            "run_membership_counts": dict(sorted(Counter(
                int(run_id) for row in rows
                for run_id in str(row["roster_run_ids"]).split(";") if run_id
            ).items())),
            "tour_counts": dict(sorted(Counter(row["tour"] for row in rows).items())),
            "draw_counts": dict(sorted(Counter(row["draw_class"] for row in rows).items())),
        },
        "lineage": {
            "first_issue_relation_counts": dict(sorted(relations.items())),
            "fixtures_first_issued_in_roster_runs": relations.get(
                "ROSTER_CONTAINS_CANONICAL_FIRST_ISSUE", 0),
            "fixtures_later_evaluation_only": relations.get(
                "ROSTER_IS_LATER_EVALUATION_ONLY", 0),
            "first_issue_run_distribution": {
                str(k): v for k, v in sorted(first_issue_runs.items())
            },
            "evaluation_rows_completed_up_to_as_of": sum(
                row["evaluation_rows_completed_total"] for row in rows),
            "evaluation_rows_per_fixture_distribution": {
                str(k): v for k, v in sorted(evaluation_distribution.items())
            },
            "first_issue_manager_nonconsensus_reasons": dict(sorted(first_manager_reasons.items())),
        },
        "decisions": {
            "decision_rows_total_up_to_as_of": sum(row["decision_rows_total"] for row in rows),
            "fixtures_with_any_decision": sum(1 for row in rows if row["decision_rows_total"] > 0),
            "fixtures_without_recorded_decision": sum(1 for row in rows if row["decision_rows_total"] == 0),
            "decision_rows_per_fixture_distribution": {
                str(k): v for k, v in sorted(decision_row_counts.items())
            },
            "distinct_decision_runs": len({
                int(d["prediction_run_id"])
                for detail in fixture_details.values()
                for d in (detail.get("decisions") or [])
                if d.get("prediction_run_id") is not None
            }),
            "roster_run_decision_rows": sum(row["roster_run_decision_rows"] for row in rows),
            "decision_status_counts": dict(sorted(decision_statuses.items())),
            "decision_reason_counts": dict(sorted(decision_reasons.items())),
            "note": ("Decision rows are repeated evaluations across runs, not unique fixtures. "
                     "A missing decision row is reported as missing, not as a zero outcome."),
        },
        "outcomes": {
            "fixtures": len(rows),
            "result_evidence_state_counts": dict(sorted(result_states.items())),
            "missing_result_observation_state_counts": dict(sorted(missing_states.items())),
            "result_status_counts": dict(sorted(result_statuses.items())),
            "completed_with_winner": len(completed_rows),
            "ungraded_or_missing_evidence": len(rows) - len(completed_rows),
            "note": ("Missing result evidence is retained explicitly and is not converted to a "
                     "zero/win/loss outcome. Metrics are null when graded_completed is zero."),
        },
        "first_issue_forecast_metrics": {
            "population": "canonical first-issued production forecasts for the roster fixtures",
            "arms": arms,
            "score_interpretation": ("Descriptive current snapshot only; outcomes are incomplete, "
                                     "no prospective activation, no price/ROI or customer claim."),
        },
        "guards": {
            "no_database_writes": True,
            "no_provider_calls": True,
            "no_publication": True,
            "no_study_activation": True,
            "distinct_fixture_count": len(rows),
            "repeated_decision_rows_separate": True,
            "missing_evidence_not_zero_outcome": True,
        },
    }


def _read_snapshot(conn: psycopg.Connection, run_ids: list[int], as_of: datetime):
    if not conn.autocommit:
        raise ValueError("dedicated autocommit connection required")
    run_ids = sorted(set(int(value) for value in run_ids))
    if not run_ids or any(value <= 0 for value in run_ids):
        raise ValueError("positive roster run ids required")
    as_of = _utc(as_of)
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SELECT set_config('statement_timeout', %s, true)", ("60s",))
        conn.execute("SELECT set_config('lock_timeout', '3s', true)")
        # Validate the declared runs before the target join. A missing run must
        # not disappear from the fixed population; a valid empty run is known
        # zero membership and is retained explicitly in the summary.
        requested_runs = {
            int(row[0]): row for row in conn.execute("""
                SELECT prediction_run_id, run_status, prediction_finalized_at,
                       experiment_id, prediction_contract_version
                FROM prediction_runs
                WHERE prediction_run_id = ANY (%s)
            """, (run_ids,)).fetchall()
        }
        missing_runs = sorted(set(run_ids) - set(requested_runs))
        if missing_runs:
            raise ValueError(f"requested roster runs missing from snapshot: {missing_runs}")
        for run_id in run_ids:
            _, status, finalized_at, experiment_id, contract = requested_runs[run_id]
            if (status != "COMPLETED" or experiment_id is not None
                    or contract != "predictive_agent_result_v1"):
                raise ValueError(
                    f"roster run {run_id} must be a completed non-experiment "
                    "predictive_agent_result_v1 run")
            if finalized_at is None or finalized_at > as_of:
                raise ValueError(f"roster run {run_id} is not finalized by the account cutoff")
        roster_rows = [
            dict(zip(("prediction_run_id", "match_id", "created_at",
                      "as_of", "prediction_finalized_at", "run_status",
                      "experiment_id"), row))
            for row in conn.execute("""
                SELECT t.prediction_run_id, t.match_id, t.created_at,
                       pr.as_of, pr.prediction_finalized_at,
                       pr.run_status::text, pr.experiment_id
                FROM prediction_run_targets t
                JOIN prediction_runs pr USING (prediction_run_id)
                WHERE t.prediction_run_id = ANY (%s)
                ORDER BY t.prediction_run_id, t.match_id
            """, (run_ids,)).fetchall()
        ]
        if any(row["experiment_id"] is not None or row["run_status"] != "COMPLETED"
               for row in roster_rows):
            raise ValueError("roster run must be a completed non-experiment production run")
        match_ids = sorted({int(row["match_id"]) for row in roster_rows})
        evaluation_rows = conn.execute("""
            SELECT t.match_id, pr.prediction_run_id, pr.as_of,
                   pr.prediction_finalized_at
            FROM prediction_run_targets t
            JOIN prediction_runs pr USING (prediction_run_id)
            WHERE t.match_id = ANY (%s)
              AND pr.run_status = 'COMPLETED'
              AND pr.prediction_finalized_at IS NOT NULL
              AND pr.prediction_finalized_at <= %s
              AND pr.experiment_id IS NULL
              AND pr.prediction_contract_version = 'predictive_agent_result_v1'
            ORDER BY t.match_id, pr.prediction_finalized_at, pr.prediction_run_id
        """, (match_ids, as_of)).fetchall()
        evaluations: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for row in evaluation_rows:
            evaluations[int(row[0])].append({
                "match_id": int(row[0]),
                "prediction_run_id": int(row[1]),
                "as_of": row[2],
                "prediction_finalized_at": row[3],
            })
        decision_rows = conn.execute("""
            SELECT match_id, decision_id, prediction_run_id,
                   decision_status::text, reason_code, created_at
            FROM decisions
            WHERE match_id = ANY (%s) AND created_at <= %s
            ORDER BY match_id, created_at, decision_id
        """, (match_ids, as_of)).fetchall()
        decisions: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for row in decision_rows:
            decisions[int(row[0])].append({
                "match_id": int(row[0]), "decision_id": int(row[1]),
                "prediction_run_id": int(row[2]) if row[2] is not None else None,
                "decision_status": row[3], "reason_code": row[4],
                "created_at": row[5],
            })
        roster_latest_run: dict[int, int] = {}
        for membership in roster_rows:
            mid = int(membership["match_id"])
            rid = int(membership["prediction_run_id"])
            roster_latest_run[mid] = max(roster_latest_run.get(mid, rid), rid)

        details: dict[int, dict[str, Any]] = {}
        prediction_columns = (
            "prediction_id", "agent_code", "prediction_status",
            "selection_side", "win_probability", "model_version",
            "feature_version", "experiment_id", "as_of",
            "prediction_locked_at", "created_at", "prediction_run_id",
            "agent_config_version_id", "abstain_reason_code",
            "probability_representation",
        )
        manager_columns = (
            "manager_consensus_result_id", "manager_status",
            "selected_side", "consensus_probability", "reason_code",
            "active_agent_count", "abstaining_agent_count",
            "probability_spread", "manager_policy_version_id",
            "as_of", "created_at",
        )

        def load_predictions(run_id: int, match_id: int):
            return [dict(zip(prediction_columns, row)) for row in conn.execute("""
                SELECT prediction_id, agent_code::text, prediction_status::text,
                       selection_side, win_probability, model_version,
                       feature_version, experiment_id, as_of,
                       prediction_locked_at, created_at, prediction_run_id,
                       agent_config_version_id, abstain_reason_code,
                       probability_representation
                FROM predictions
                WHERE prediction_run_id = %s AND match_id = %s
                  AND experiment_id IS NULL
                ORDER BY agent_code, prediction_id
            """, (run_id, match_id)).fetchall()]

        def load_manager(run_id: int, match_id: int):
            rows = conn.execute("""
                SELECT manager_consensus_result_id, manager_status::text,
                       selected_side, consensus_probability, reason_code,
                       active_agent_count, abstaining_agent_count,
                       probability_spread, manager_policy_version_id,
                       as_of, created_at
                FROM manager_consensus_results
                WHERE prediction_run_id = %s AND match_id = %s
                  AND created_at <= %s
            """, (run_id, match_id, as_of)).fetchall()
            if len(rows) > 1:
                raise ValueError(f"duplicate Manager result for fixture {match_id}")
            return dict(zip(manager_columns, rows[0])) if rows else None

        for match_id in match_ids:
            evals = evaluations.get(match_id) or []
            if not evals:
                raise ValueError(f"fixture {match_id} has no completed production evaluation")
            first = evals[0]
            cutoff = first["prediction_finalized_at"]
            version_row = conn.execute("""
                SELECT mv.match_version_id, mv.player_1_id, mv.player_2_id,
                       mv.match_start_at, mv.tour_scope::text,
                       mv.competition_tier::text, mv.surface::text,
                       mv.round_code, mv.qualifying_flag, mv.as_of,
                       mv.source_observed_at, mv.ingested_at, mv.created_at
                FROM match_versions mv
                WHERE mv.match_id = %s
                  AND mv.as_of <= %s
                  AND mv.source_observed_at <= %s
                  AND mv.ingested_at <= %s
                ORDER BY mv.as_of DESC, mv.source_observed_at DESC, mv.match_version_id DESC
                LIMIT 1
            """, (match_id, cutoff, cutoff, cutoff)).fetchone()
            if version_row is None:
                raise ValueError(f"fixture {match_id} lacks point-in-time match version")
            version = dict(zip((
                "match_version_id", "player_1_id", "player_2_id", "match_start_at",
                "tour_scope", "competition_tier", "surface", "round_code",
                "qualifying_flag", "as_of", "source_observed_at", "ingested_at",
                "created_at"), version_row))
            latest_run = roster_latest_run[match_id]
            result_row = conn.execute("""
                SELECT match_result_observation_id, outcome_status::text,
                       winner_side, as_of, source_observed_at, ingested_at,
                       GREATEST(as_of, source_observed_at, ingested_at) AS known_at
                FROM match_result_observations
                WHERE match_id = %s AND as_of <= %s
                  AND source_observed_at <= %s AND ingested_at <= %s
                ORDER BY as_of DESC, source_observed_at DESC, ingested_at DESC,
                         match_result_observation_id DESC
                LIMIT 1
            """, (match_id, as_of, as_of, as_of)).fetchone()
            result_observation = None
            if result_row is not None:
                result_observation = dict(zip((
                    "match_result_observation_id", "outcome_status",
                    "winner_side", "as_of", "source_observed_at",
                    "ingested_at", "known_at"), result_row))
            details[match_id] = {
                "match_version": version,
                "first_predictions": load_predictions(first["prediction_run_id"], match_id),
                "first_manager": load_manager(first["prediction_run_id"], match_id),
                "roster_latest_run_id": latest_run,
                "roster_latest_predictions": load_predictions(latest_run, match_id),
                "roster_latest_manager": load_manager(latest_run, match_id),
                "result_observation": result_observation,
                "decisions": decisions.get(match_id, []),
            }
    return roster_rows, evaluations, details


def run(conn: psycopg.Connection, *, run_ids: list[int], as_of: datetime) -> dict[str, Any]:
    as_of = _utc(as_of)
    requested_run_ids = sorted(set(int(value) for value in run_ids))
    roster_rows, evaluations, details = _read_snapshot(conn, run_ids, as_of)
    rows, summary = build_account(
        roster_rows=roster_rows, evaluations=evaluations,
        fixture_details=details, as_of=as_of)
    summary["roster"]["requested_run_ids"] = requested_run_ids
    counts = summary["roster"]["run_membership_counts"]
    summary["roster"]["run_membership_counts"] = {
        run_id: counts.get(run_id, 0) for run_id in requested_run_ids
    }
    return {"rows": rows, "summary": summary}


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return _iso(value)
    return value


def write_output(path: Path, *, rows: list[dict[str, Any]], summary: dict[str, Any]) -> dict[str, str]:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    csv_path = path / "recent_product_account_fixtures.csv"
    json_path = path / "recent_product_account_summary.json"
    if csv_path.exists() or json_path.exists():
        raise FileExistsError("refusing to overwrite private product-account evidence")
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(FIXTURE_FIELDS))
        writer.writeheader()
        for row in rows:
            writer.writerow({key: ("" if row[key] is None else row[key])
                             for key in FIXTURE_FIELDS})
    summary_body = _json_safe(summary)
    summary_body["fixture_csv_sha256"] = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    json_path.write_text(json.dumps(summary_body, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8")
    return {
        "fixture_csv": str(csv_path),
        "summary_json": str(json_path),
        "fixture_csv_sha256": summary_body["fixture_csv_sha256"],
        "summary_json_sha256": hashlib.sha256(json_path.read_bytes()).hexdigest(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", action="append", type=int, required=True,
                        help="roster prediction run id; repeat for each run")
    parser.add_argument("--as-of-utc", required=True)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--dsn-env", default="TENNIS_DATABASE_URL")
    args = parser.parse_args(argv)
    dsn = os.environ.get(args.dsn_env)
    if not dsn:
        parser.error(f"{args.dsn_env} required in environment")
    as_of = _utc(datetime.fromisoformat(args.as_of_utc.replace("Z", "+00:00")))
    with psycopg.connect(dsn, autocommit=True, connect_timeout=10,
                         options="-c default_transaction_read_only=on") as conn:
        output = run(conn, run_ids=args.run_id, as_of=as_of)
    written = write_output(args.out_dir, rows=output["rows"], summary=output["summary"])
    safe = {
        "version": output["summary"]["version"],
        "as_of_utc": output["summary"]["as_of_utc"],
        "distinct_fixtures": output["summary"]["roster"]["distinct_fixtures"],
        "membership_rows": output["summary"]["roster"]["membership_rows"],
        "first_issue_relation_counts": output["summary"]["lineage"]["first_issue_relation_counts"],
        "decision_rows_total": output["summary"]["decisions"]["decision_rows_total_up_to_as_of"],
        "distinct_decision_fixtures": output["summary"]["decisions"]["fixtures_with_any_decision"],
        "result_evidence_state_counts": output["summary"]["outcomes"]["result_evidence_state_counts"],
        "files": written,
    }
    print(json.dumps(safe, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
