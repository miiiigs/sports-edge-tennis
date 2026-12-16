"""Smallest version-bound original-forecast export adapter.

Produces the neutral three-file exchange contract consumed by Brian's
``model_compare/compare_models.py`` checker, using exact persisted production
rows. It is deliberately narrow:

* one canonical first-issued production issue per fixture, bound to the exact
  prediction run, match version, ordered players, issue clocks and input bundle;
* source lineage is explicit: stored original records are ``ORIGINAL``; no
  later evaluation is promoted to first issue and no replay is invented;
* Decimal probabilities stay as full-precision decimal text (native DB parity);
* experiment/non-production, incomplete, late or out-of-scope rows fail closed;
* internal database clocks are referenced as internal only; no independent
  external receipt timestamp is fabricated;
* this adapter never runs a model, grades a bet, publishes, or activates a study.

Fixture-level exports must stay in the private evidence area.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any, Mapping

import psycopg

from sports_edge_tennis.validation.manager_abc_first_issue_ablation import (
    CODES, _utc,
)
from sports_edge_tennis.validation.recent_product_account import oriented_p1
from sports_edge_tennis.validation.manager_c_original_source import research_snapshot

VERSION = "VERSION_BOUND_ORIGINAL_FORECAST_EXPORT_V1"
NEUTRAL_SCHEMA_VERSION = 1
A1, A2, A3 = CODES
ARM_A1 = "a1_surface_elo"
ARM_A2 = "a2_hierarchical_markov"
ARM_MANAGER = "actual_manager"
EXPECTED_ARMS = (ARM_A1, ARM_A2, ARM_MANAGER)
ROSTER_ROW_FIELDS = (
    "fixture_id", "players", "match_version_id", "original_run_id",
    "issue_id", "tour", "draw_class", "information_cutoff",
    "original_locked_at", "scheduled_start", "input_snapshot_sha256",
    "first_issue_evidence_ref", "clock_evidence_ref",
    "schedule_evidence_ref", "source_revision_ref", "agent3_state",
    "agent3_evidence_ref",
)
FORECAST_ROW_FIELDS = (
    "fixture_id", "arm_id", "players", "match_version_id",
    "original_run_id", "issue_id", "information_cutoff",
    "original_locked_at", "input_snapshot_sha256", "status", "p1",
    "selected_side", "reason", "recorded_at", "record_evidence_ref",
    "non_a3_inputs_sha256",
)
GRADE_ROW_FIELDS = (
    "fixture_id", "players", "match_version_id", "known_at", "status",
    "winner_side", "evidence_ref",
)
ALLOWED_RESULT_STATUSES = frozenset({
    "COMPLETED", "RETIRED", "CANCELLED", "WALKOVER", "PENDING",
    "UNRESOLVED", "DEFAULTED",
})


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp lacks timezone")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return _iso(value)
    return value


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(_jsonable(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("utf-8")


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _decimal_string(value: Any, label: str) -> str:
    try:
        parsed = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid decimal {label}") from exc
    if not parsed.is_finite() or not Decimal("0") < parsed < Decimal("1"):
        raise ValueError(f"{label} must lie strictly between zero and one")
    return format(parsed, "f")


def validate_arm_metadata(arms: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Validate caller-supplied real implementation/configuration metadata."""
    if set(arms) != set(EXPECTED_ARMS):
        raise ValueError("arm metadata must define exactly the three exported arms")
    required = {"role", "basis", "implementation_ref", "implementation_sha256",
                "configuration_sha256", "selection_rule_ref", "frozen_at"}
    output = []
    for arm_id in EXPECTED_ARMS:
        entry = dict(arms[arm_id])
        if set(entry) != required | {"arm_id"} and set(entry) != required:
            raise ValueError(f"arm metadata for {arm_id} has wrong fields")
        arm_id_value = entry.get("arm_id", arm_id)
        if arm_id_value != arm_id:
            raise ValueError("arm metadata arm_id mismatch")
        if entry["role"] != ("ACTUAL_MANAGER" if arm_id == ARM_MANAGER else "MODEL"):
            raise ValueError("arm role mismatch")
        if entry["basis"] != "ORIGINAL":
            raise ValueError("stored original export requires ORIGINAL arm basis")
        for key in ("implementation_ref", "selection_rule_ref"):
            if not isinstance(entry[key], str) or not entry[key].strip():
                raise ValueError(f"{key} must be nonempty text")
        for key in ("implementation_sha256", "configuration_sha256"):
            value = entry[key]
            if (not isinstance(value, str) or len(value) != 64
                    or any(c not in "0123456789abcdef" for c in value)):
                raise ValueError(f"{key} must be lowercase SHA-256")
        _utc(datetime.fromisoformat(str(entry["frozen_at"]).replace("Z", "+00:00")))
        output.append({"arm_id": arm_id, **{k: entry[k] for k in sorted(required)}})
    return output


def _build_input_bundle(
    *,
    match_id: int,
    run: Mapping[str, Any],
    match_version: Mapping[str, Any],
    predictions: list[Mapping[str, Any]],
    manager: Mapping[str, Any] | None,
    feature_snapshots: list[Mapping[str, Any]],
    agent_configs: list[Mapping[str, Any]],
    manager_policy: Mapping[str, Any] | None,
) -> dict[str, Any]:
    return {
        "schema": "ORIGINAL_FORECAST_INPUT_BUNDLE_V1",
        "match_id": int(match_id),
        "prediction_run_id": int(run["prediction_run_id"]),
        "match_version_id": int(match_version["match_version_id"]),
        "prediction_run": {
            key: run.get(key) for key in (
                "prediction_run_id", "as_of", "prediction_finalized_at",
                "prediction_contract_version", "run_status", "experiment_id",
            )
        },
        "predictions": [
            {key: value for key, value in sorted(prediction.items())}
            for prediction in sorted(
                predictions,
                key=lambda row: (str(row.get("agent_code")),
                                 int(row.get("prediction_id") or 0)),
            )
        ],
        "manager_consensus": (dict(sorted(manager.items())) if manager else None),
        "feature_snapshots": [
            dict(sorted(snapshot.items()))
            for snapshot in sorted(
                feature_snapshots,
                key=lambda row: int(row.get("prediction_feature_snapshot_id") or 0),
            )
        ],
        "agent_config_versions": [
            dict(sorted(config.items()))
            for config in sorted(
                agent_configs,
                key=lambda row: int(row.get("agent_config_version_id") or 0),
            )
        ],
        "manager_policy_version": (dict(sorted(manager_policy.items()))
                                   if manager_policy else None),
    }


def build_neutral_export(
    *,
    fixtures: list[int],
    as_of: datetime,
    grade_at: datetime,
    arms: Mapping[str, Any],
    population_evidence_ref: str,
    records: Mapping[int, Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build the three neutral documents from loaded exact DB records."""
    as_of = _utc(as_of)
    grade_at = _utc(grade_at)
    if grade_at < as_of:
        raise ValueError("grade_at must not precede export as_of")
    ordered_fixtures = sorted({int(value) for value in fixtures})
    if not ordered_fixtures:
        raise ValueError("empty fixture roster")
    arm_definitions = validate_arm_metadata(arms)
    if len(arm_definitions) != len(EXPECTED_ARMS):
        raise ValueError("arm metadata incomplete")
    roster_rows: list[dict[str, Any]] = []
    forecast_rows: list[dict[str, Any]] = []
    grade_rows: list[dict[str, Any]] = []

    for fixture_id in ordered_fixtures:
        record = records.get(fixture_id)
        if record is None:
            raise ValueError(f"missing loaded record for fixture {fixture_id}")
        version = record["match_version"]
        tour = version["tour_scope"]
        if tour not in ("ATP_MAIN", "CHALLENGER"):
            raise ValueError(f"fixture {fixture_id} outside ATP_MAIN/CHALLENGER")
        if version.get("player_1_id") in (None, "") or version.get("player_2_id") in (None, ""):
            raise ValueError(f"fixture {fixture_id} missing ordered players")
        if version["player_1_id"] == version["player_2_id"]:
            raise ValueError(f"fixture {fixture_id} repeats one player")
        players = [str(version["player_1_id"]), str(version["player_2_id"])]
        round_code = str(version.get("round_code") or "").upper()
        if version.get("qualifying_flag") is True or round_code.startswith("Q"):
            draw_class = "QUALIFYING"
        elif version.get("qualifying_flag") is False:
            draw_class = "MAIN"
        else:
            draw_class = "UNKNOWN"

        issue = record.get("first_issue")
        if issue is None:
            roster_rows.append({
                "fixture_id": fixture_id, "players": players,
                "match_version_id": version.get("match_version_id"),
                "original_run_id": None, "issue_id": None, "tour": tour,
                "draw_class": draw_class, "information_cutoff": None,
                "original_locked_at": None,
                "scheduled_start": _iso(version.get("match_start_at")),
                "input_snapshot_sha256": None,
                "first_issue_evidence_ref": None, "clock_evidence_ref": None,
                "schedule_evidence_ref": (
                    f"match_versions:{version['match_version_id']}"
                    if version.get("match_version_id") else None
                ),
                "source_revision_ref": None, "agent3_state": "MISSING",
                "agent3_evidence_ref": None,
            })
        else:
            run = issue["run"]
            predictions = {row["agent_code"]: row for row in issue["predictions"]}
            if len(predictions) != len(issue["predictions"]):
                raise ValueError(f"duplicate agent prediction for fixture {fixture_id}")
            manager = issue.get("manager")
            lock_values = [run["prediction_finalized_at"]]
            for row in issue["predictions"]:
                for key in ("prediction_locked_at", "created_at"):
                    if row.get(key) is not None:
                        lock_values.append(row[key])
            if manager and manager.get("created_at") is not None:
                lock_values.append(manager["created_at"])
            lock_values = [value for value in lock_values if value is not None]
            if not lock_values:
                original_locked_at = None
            else:
                original_locked_at = max(lock_values)
            cutoff = run["as_of"]
            if cutoff is None or run.get("prediction_finalized_at") is None:
                raise ValueError(f"fixture {fixture_id} original run clocks missing")
            if original_locked_at is None or original_locked_at < cutoff:
                raise ValueError(f"fixture {fixture_id} original issue clock inconsistent")

            bundle = _build_input_bundle(
                match_id=fixture_id, run=run, match_version=version,
                predictions=issue["predictions"], manager=manager,
                feature_snapshots=issue.get("feature_snapshots", []),
                agent_configs=issue.get("agent_configs", []),
                manager_policy=issue.get("manager_policy"),
            )
            bundle_sha = (_sha256_json(bundle) if issue["predictions"] else None)
            issue_id = f"run:{run['prediction_run_id']}:match:{fixture_id}"
            a3_row = predictions.get(A3)
            if a3_row is None:
                agent3_state, agent3_ref = "MISSING", None
            else:
                a3_status = str(a3_row.get("prediction_status") or "")
                if a3_status == "ABSTAINED":
                    if (a3_row.get("selection_side") is not None
                            or a3_row.get("win_probability") is not None):
                        raise ValueError("Agent 3 abstention carries a value")
                    agent3_state = "ABSTAINED"
                elif a3_status == "PREDICTED":
                    _decimal_string(a3_row.get("win_probability"),
                                    f"fixture {fixture_id} Agent 3 probability")
                    agent3_state = "ACTIVE"
                else:
                    raise ValueError("unrecognized Agent 3 prediction status")
                agent3_ref = (
                    f"predictions:{a3_row['prediction_id']}:"
                    f"status={a3_row['prediction_status']}"
                    + (f":reason={a3_row.get('abstain_reason_code')}"
                       if a3_row.get("abstain_reason_code") else "")
                )
            model_versions = sorted({
                f"{row['agent_code']}={row.get('model_version')}/"
                f"{row.get('feature_version')}/config:{row.get('agent_config_version_id')}"
                for row in issue["predictions"]
            })
            roster_row = {
                "fixture_id": fixture_id,
                "players": players,
                "match_version_id": int(version["match_version_id"]),
                "original_run_id": int(run["prediction_run_id"]),
                "issue_id": issue_id,
                "tour": tour,
                "draw_class": draw_class,
                "information_cutoff": _iso(cutoff),
                "original_locked_at": _iso(original_locked_at),
                "scheduled_start": _iso(version.get("match_start_at")),
                "input_snapshot_sha256": bundle_sha,
                "first_issue_evidence_ref": (
                    f"canonical_first_production_issue:run:{run['prediction_run_id']}:"
                    f"match:{fixture_id}:order=prediction_finalized_at,prediction_run_id"
                ),
                "clock_evidence_ref": (
                    "internal_database_clock_only:"
                    f"prediction_runs:{run['prediction_run_id']}:"
                    f"as_of={_iso(cutoff)}:prediction_finalized_at="
                    f"{_iso(run['prediction_finalized_at'])}:"
                    "independent_external_receipt=false"
                ),
                "schedule_evidence_ref": (
                    f"match_versions:{version['match_version_id']}:"
                    f"as_of={_iso(version.get('as_of'))}:"
                    f"source_observed_at={_iso(version.get('source_observed_at'))}"
                ),
                "source_revision_ref": (
                    f"prediction_runs:{run['prediction_run_id']}:"
                    f"contract={run.get('prediction_contract_version')}:"
                    + ";".join(model_versions)
                ),
                "agent3_state": agent3_state,
                "agent3_evidence_ref": agent3_ref,
            }
            roster_rows.append(roster_row)

            def common_bindings(arm_id: str) -> dict[str, Any]:
                return {
                    "fixture_id": fixture_id,
                    "arm_id": arm_id,
                    "players": players,
                    "match_version_id": int(version["match_version_id"]),
                    "original_run_id": int(run["prediction_run_id"]),
                    "issue_id": issue_id,
                    "information_cutoff": _iso(cutoff),
                    "original_locked_at": _iso(original_locked_at),
                    "input_snapshot_sha256": bundle_sha,
                    "non_a3_inputs_sha256": None,
                }

            def model_forecast(arm_id: str, agent_code: str) -> dict[str, Any] | None:
                prediction = predictions.get(agent_code)
                if prediction is None:
                    return None
                status = str(prediction.get("prediction_status") or "")
                recorded = prediction.get("created_at") or prediction.get("prediction_locked_at")
                evidence = f"predictions:{prediction['prediction_id']}:status={status}"
                if status == "PREDICTED":
                    side = prediction.get("selection_side")
                    if side not in (1, 2):
                        raise ValueError("predicted record lacks selected side")
                    p1 = oriented_p1(side, prediction.get("win_probability"),
                                     label=f"{agent_code} probability")
                    if p1 is None:
                        raise ValueError("predicted record lacks probability")
                    return {
                        **common_bindings(arm_id),
                        "status": "SELECTED",
                        "p1": p1,
                        "selected_side": side,
                        "reason": "PREDICTED",
                        "recorded_at": _iso(recorded),
                        "record_evidence_ref": evidence,
                    }
                if status == "ABSTAINED":
                    if (prediction.get("selection_side") is not None
                            or prediction.get("win_probability") is not None):
                        raise ValueError("abstention carries a value")
                    return {
                        **common_bindings(arm_id),
                        "status": "ABSTAINED",
                        "p1": None,
                        "selected_side": None,
                        "reason": str(prediction.get("abstain_reason_code") or "ABSTAINED"),
                        "recorded_at": _iso(recorded),
                        "record_evidence_ref": evidence,
                    }
                raise ValueError(f"unrecognized prediction status for {agent_code}")

            for arm_id, agent_code in ((ARM_A1, A1), (ARM_A2, A2)):
                row = model_forecast(arm_id, agent_code)
                if row is not None:
                    forecast_rows.append(row)

            if manager is not None:
                manager_status = str(manager.get("manager_status") or "")
                manager_recorded = manager.get("created_at")
                manager_evidence = (
                    f"manager_consensus_results:{manager['manager_consensus_result_id']}:"
                    f"status={manager_status}:reason={manager.get('reason_code')}"
                )
                if manager_status == "CONSENSUS":
                    side = manager.get("selected_side")
                    if side not in (1, 2):
                        raise ValueError("Manager consensus lacks selected side")
                    p1 = oriented_p1(side, manager.get("consensus_probability"),
                                     label="Manager consensus probability")
                    if p1 is None:
                        raise ValueError("Manager consensus lacks probability")
                    forecast_rows.append({
                        **common_bindings(ARM_MANAGER),
                        "status": "SELECTED", "p1": p1, "selected_side": side,
                        "reason": str(manager.get("reason_code") or "CONSENSUS"),
                        "recorded_at": _iso(manager_recorded),
                        "record_evidence_ref": manager_evidence,
                    })
                elif manager_status == "NO_BET":
                    if (manager.get("selected_side") is not None
                            or manager.get("consensus_probability") is not None):
                        raise ValueError("Manager NO_BET carries a value")
                    forecast_rows.append({
                        **common_bindings(ARM_MANAGER),
                        "status": "ABSTAINED", "p1": None, "selected_side": None,
                        "reason": str(manager.get("reason_code") or "NO_BET"),
                        "recorded_at": _iso(manager_recorded),
                        "record_evidence_ref": manager_evidence,
                    })
                elif manager_status in ("ABSTAINED", "NOT_ELIGIBLE", "MISSING"):
                    forecast_rows.append({
                        **common_bindings(ARM_MANAGER),
                        "status": "ABSTAINED", "p1": None, "selected_side": None,
                        "reason": str(manager.get("reason_code") or manager_status),
                        "recorded_at": _iso(manager_recorded),
                        "record_evidence_ref": manager_evidence,
                    })
                else:
                    raise ValueError("unrecognized Manager status")

        observation = record.get("result_observation")
        if observation is not None:
            status = str(observation.get("outcome_status") or "UNRESOLVED")
            if status not in ALLOWED_RESULT_STATUSES:
                status = "UNRESOLVED"
            winner = observation.get("winner_side")
            if status == "COMPLETED" and winner in (1, 2):
                winner_value = int(winner)
            else:
                if status == "COMPLETED":
                    status = "UNRESOLVED"
                winner_value = None
            known_at = observation.get("known_at")
            if known_at is None:
                known_at = max(
                    value for value in (
                        observation.get("as_of"),
                        observation.get("source_observed_at"),
                        observation.get("ingested_at"),
                    ) if value is not None
                )
            if known_at <= grade_at:
                grade_rows.append({
                    "fixture_id": fixture_id,
                    "players": players,
                    "match_version_id": int(version["match_version_id"]),
                    "known_at": _iso(known_at),
                    "status": status,
                    "winner_side": winner_value,
                    "evidence_ref": (
                        f"match_result_observations:"
                        f"{observation['match_result_observation_id']}"
                    ),
                })

    roster = {
        "schema_version": NEUTRAL_SCHEMA_VERSION,
        "evidence_type": "PRIVATE_EXPORT",
        "roster_id": f"fixed-roster-{ordered_fixtures[0]}-{ordered_fixtures[-1]}-"
                     f"{len(ordered_fixtures)}",
        "population_evidence_ref": population_evidence_ref,
        "required_lead_seconds": 1800,
        "rows": [{key: row[key] for key in ROSTER_ROW_FIELDS} for row in roster_rows],
    }
    roster_bytes = json.dumps(roster, sort_keys=True, indent=2, allow_nan=False).encode("utf-8") + b"\n"
    roster_sha = hashlib.sha256(roster_bytes).hexdigest()
    forecasts = {
        "schema_version": NEUTRAL_SCHEMA_VERSION,
        "roster_sha256": roster_sha,
        "arms": arm_definitions,
        "comparisons": [
            {"name": "A1_vs_A2", "left": ARM_A1, "right": ARM_A2,
             "kind": "MODEL_COMPARISON"},
            {"name": "A1_vs_actual_Manager", "left": ARM_A1,
             "right": ARM_MANAGER, "kind": "MODEL_COMPARISON"},
            {"name": "A2_vs_actual_Manager", "left": ARM_A2,
             "right": ARM_MANAGER, "kind": "MODEL_COMPARISON"},
        ],
        "rows": [{key: row[key] for key in FORECAST_ROW_FIELDS}
                 for row in sorted(forecast_rows,
                                   key=lambda row: (row["fixture_id"], row["arm_id"]))],
    }
    grades = {
        "schema_version": NEUTRAL_SCHEMA_VERSION,
        "roster_sha256": roster_sha,
        "rows": [{key: row[key] for key in GRADE_ROW_FIELDS}
                 for row in sorted(grade_rows, key=lambda row: row["fixture_id"])],
    }
    return roster, forecasts, grades


def _load_fixture_records(
    conn: psycopg.Connection,
    fixture_ids: list[int],
    as_of: datetime,
) -> dict[int, dict[str, Any]]:
    if not conn.autocommit:
        raise ValueError("dedicated autocommit connection required")
    fixture_ids = sorted(set(int(value) for value in fixture_ids))
    as_of = _utc(as_of)
    version_columns = (
        "match_version_id", "player_1_id", "player_2_id", "match_start_at",
        "tour_scope", "competition_tier", "surface", "round_code",
        "qualifying_flag", "as_of", "source_observed_at", "ingested_at",
        "created_at",
    )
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
    snapshot_columns = (
        "prediction_feature_snapshot_id", "prediction_id",
        "prediction_run_id", "match_id", "match_version_id",
        "agent_config_version_id", "agent_code",
        "player_1_id", "player_2_id", "surface",
        "player_1_overall_rating", "player_2_overall_rating",
        "player_1_overall_match_count", "player_2_overall_match_count",
        "player_1_surface_rating", "player_2_surface_rating",
        "player_1_surface_match_count", "player_2_surface_match_count",
        "rating_uncertainty", "rating_uncertainty_source",
        "identity_complete", "surface_known", "main_draw_verified",
        "model_version", "feature_version", "as_of",
        "prediction_locked_at", "created_at",
    )
    config_columns = (
        "agent_config_version_id", "agent_code", "config_version",
        "model_version", "feature_version", "calibration_version",
        "parameter_schema_version", "config_payload", "created_at",
    )
    policy_columns = (
        "manager_policy_version_id", "policy_key", "policy_version",
        "consensus_mode", "allow_agent3_abstention",
        "three_agent_max_probability_spread",
        "agent3_abstention_max_probability_spread",
        "min_active_agent_probability", "created_at",
    )
    records: dict[int, dict[str, Any]] = {}
    with research_snapshot(conn, timeout_seconds=60):

        def version_query(rows) -> dict[int, dict[str, Any]]:
            return {int(row[0]): dict(zip(version_columns, row)) for row in rows}

        visible_versions = {
            int(row[0]): dict(zip(version_columns, row[1:]))
            for row in conn.execute("""
                SELECT DISTINCT ON (mv.match_id)
                       mv.match_id, mv.match_version_id, mv.player_1_id,
                       mv.player_2_id, mv.match_start_at,
                       mv.tour_scope::text, mv.competition_tier::text,
                       mv.surface::text, mv.round_code, mv.qualifying_flag,
                       mv.as_of, mv.source_observed_at, mv.ingested_at,
                       mv.created_at
                FROM match_versions mv
                WHERE mv.match_id = ANY (%s)
                  AND mv.as_of <= %s AND mv.source_observed_at <= %s
                  AND mv.ingested_at <= %s
                ORDER BY mv.match_id, mv.as_of DESC,
                         mv.source_observed_at DESC, mv.match_version_id DESC
            """, (fixture_ids, as_of, as_of, as_of)).fetchall()
        }
        missing_versions = sorted(set(fixture_ids) - set(visible_versions))
        if missing_versions:
            raise ValueError(
                f"fixture {missing_versions[0]} lacks visible point-in-time version")

        first_runs = {
            int(row[0]): dict(zip((
                "prediction_run_id", "as_of", "prediction_finalized_at",
                "run_status", "experiment_id",
                "prediction_contract_version"), row[1:]))
            for row in conn.execute("""
                SELECT DISTINCT ON (t.match_id)
                       t.match_id, pr.prediction_run_id, pr.as_of,
                       pr.prediction_finalized_at, pr.run_status::text,
                       pr.experiment_id, pr.prediction_contract_version
                FROM prediction_run_targets t
                JOIN prediction_runs pr USING (prediction_run_id)
                WHERE t.match_id = ANY (%s)
                  AND pr.run_status = 'COMPLETED'
                  AND pr.prediction_finalized_at IS NOT NULL
                  AND pr.prediction_finalized_at <= %s
                  AND pr.experiment_id IS NULL
                  AND pr.prediction_contract_version = 'predictive_agent_result_v1'
                ORDER BY t.match_id, pr.prediction_finalized_at,
                         pr.prediction_run_id
            """, (fixture_ids, as_of)).fetchall()
        }
        issue_versions: dict[int, dict[str, Any]] = {}
        if first_runs:
            issue_ids = sorted(first_runs)
            issue_cutoffs = [first_runs[mid]["as_of"]
                             for mid in issue_ids]
            issue_versions = {
                int(row[0]): dict(zip(version_columns, row[1:]))
                for row in conn.execute("""
                    WITH first_cutoffs(match_id, cutoff) AS (
                        SELECT * FROM unnest(%s::bigint[], %s::timestamptz[])
                    )
                    SELECT DISTINCT ON (mv.match_id)
                           mv.match_id, mv.match_version_id, mv.player_1_id,
                           mv.player_2_id, mv.match_start_at,
                           mv.tour_scope::text, mv.competition_tier::text,
                           mv.surface::text, mv.round_code, mv.qualifying_flag,
                           mv.as_of, mv.source_observed_at, mv.ingested_at,
                           mv.created_at
                    FROM first_cutoffs fc
                    JOIN match_versions mv ON mv.match_id = fc.match_id
                     AND mv.as_of <= fc.cutoff
                     AND mv.source_observed_at <= fc.cutoff
                     AND mv.ingested_at <= fc.cutoff
                    ORDER BY mv.match_id, mv.as_of DESC,
                             mv.source_observed_at DESC,
                             mv.match_version_id DESC
                """, (issue_ids, issue_cutoffs)).fetchall()
            }
            missing_issue_versions = sorted(set(issue_ids) - set(issue_versions))
            if missing_issue_versions:
                raise ValueError(
                    f"fixture {missing_issue_versions[0]} lacks issue-time match version")

        pair_ids = sorted(first_runs)
        pair_run_ids = [int(first_runs[mid]["prediction_run_id"]) for mid in pair_ids]
        predictions_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        manager_by_pair: dict[tuple[int, int], dict[str, Any]] = {}
        snapshots_by_pair: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        if pair_ids:
            for row in conn.execute("""
                SELECT match_id, prediction_id, agent_code::text,
                       prediction_status::text, selection_side, win_probability,
                       model_version, feature_version, experiment_id, as_of,
                       prediction_locked_at, created_at, prediction_run_id,
                       agent_config_version_id, abstain_reason_code,
                       probability_representation
                FROM predictions
                WHERE (prediction_run_id, match_id) IN (
                    SELECT * FROM unnest(%s::bigint[], %s::bigint[]))
                  AND experiment_id IS NULL AND created_at <= %s
                ORDER BY match_id, agent_code, prediction_id
            """, (pair_run_ids, pair_ids, as_of)).fetchall():
                key = (int(row[0]), int(row[12]))
                predictions_by_pair[key].append(dict(zip((
                    "match_id", *prediction_columns), row)))
            for row in conn.execute("""
                SELECT match_id, manager_consensus_result_id,
                       manager_status::text, selected_side,
                       consensus_probability, reason_code,
                       active_agent_count, abstaining_agent_count,
                       probability_spread, manager_policy_version_id,
                       as_of, created_at, prediction_run_id
                FROM manager_consensus_results
                WHERE (prediction_run_id, match_id) IN (
                    SELECT * FROM unnest(%s::bigint[], %s::bigint[]))
                  AND created_at <= %s
            """, (pair_run_ids, pair_ids, as_of)).fetchall():
                key = (int(row[0]), int(row[12]))
                if key in manager_by_pair:
                    raise ValueError("duplicate Manager result")
                manager_by_pair[key] = dict(zip((
                    "match_id", *manager_columns), row))
            for row in conn.execute("""
                SELECT match_id, prediction_feature_snapshot_id, prediction_id,
                       prediction_run_id, match_version_id,
                       agent_config_version_id, agent_code::text,
                       player_1_id, player_2_id, surface::text,
                       player_1_overall_rating, player_2_overall_rating,
                       player_1_overall_match_count,
                       player_2_overall_match_count,
                       player_1_surface_rating, player_2_surface_rating,
                       player_1_surface_match_count,
                       player_2_surface_match_count, rating_uncertainty,
                       rating_uncertainty_source, identity_complete,
                       surface_known, main_draw_verified, model_version,
                       feature_version, as_of, prediction_locked_at, created_at
                FROM prediction_feature_snapshots
                WHERE (prediction_run_id, match_id) IN (
                    SELECT * FROM unnest(%s::bigint[], %s::bigint[]))
                  AND created_at <= %s
                ORDER BY match_id, prediction_feature_snapshot_id
            """, (pair_run_ids, pair_ids, as_of)).fetchall():
                key = (int(row[0]), int(row[3]))
                snapshots_by_pair[key].append(dict(zip((
                    "match_id", *snapshot_columns), row)))

        config_ids = sorted({
            int(row["agent_config_version_id"])
            for rows in predictions_by_pair.values()
            for row in rows
            if row.get("agent_config_version_id") is not None
        })
        configs_by_id: dict[int, dict[str, Any]] = {}
        if config_ids:
            for row in conn.execute("""
                SELECT agent_config_version_id, agent_code::text,
                       config_version, model_version, feature_version,
                       calibration_version, parameter_schema_version,
                       config_payload, created_at
                FROM agent_config_versions
                WHERE agent_config_version_id = ANY (%s)
            """, (config_ids,)).fetchall():
                configs_by_id[int(row[0])] = dict(zip(config_columns, row))
        policy_ids = sorted({
            int(row["manager_policy_version_id"])
            for row in manager_by_pair.values()
            if row.get("manager_policy_version_id") is not None
        })
        policies_by_id: dict[int, dict[str, Any]] = {}
        if policy_ids:
            for row in conn.execute("""
                SELECT manager_policy_version_id, policy_key, policy_version,
                       consensus_mode, allow_agent3_abstention,
                       three_agent_max_probability_spread,
                       agent3_abstention_max_probability_spread,
                       min_active_agent_probability, created_at
                FROM manager_policy_versions
                WHERE manager_policy_version_id = ANY (%s)
            """, (policy_ids,)).fetchall():
                policies_by_id[int(row[0])] = dict(zip(policy_columns, row))
        results_by_fixture = {
            int(row[0]): dict(zip((
                "match_result_observation_id", "outcome_status",
                "winner_side", "as_of", "source_observed_at",
                "ingested_at", "known_at"), row[1:]))
            for row in conn.execute("""
                SELECT DISTINCT ON (match_id)
                       match_id, match_result_observation_id,
                       outcome_status::text, winner_side, as_of,
                       source_observed_at, ingested_at,
                       GREATEST(as_of, source_observed_at, ingested_at) AS known_at
                FROM match_result_observations
                WHERE match_id = ANY (%s)
                  AND as_of <= %s AND source_observed_at <= %s
                  AND ingested_at <= %s
                ORDER BY match_id, as_of DESC, source_observed_at DESC,
                         ingested_at DESC, match_result_observation_id DESC
            """, (fixture_ids, as_of, as_of, as_of)).fetchall()
        }

        for match_id in fixture_ids:
            version = visible_versions[match_id]
            first_issue = None
            run = first_runs.get(match_id)
            if run is not None:
                issue_version = issue_versions[match_id]
                if not issue_version["as_of"] <= run["as_of"]:
                    raise ValueError("issue version after cutoff")
                if not (issue_version["source_observed_at"] <= run["as_of"]
                        and issue_version["ingested_at"] <= run["as_of"]):
                    raise ValueError("issue version not visible at cutoff")
                key = (match_id, int(run["prediction_run_id"]))
                predictions = predictions_by_pair.get(key, [])
                manager = manager_by_pair.get(key)
                configs = [
                    configs_by_id[int(row["agent_config_version_id"])]
                    for row in predictions
                    if row.get("agent_config_version_id") is not None
                    and int(row["agent_config_version_id"]) in configs_by_id
                ]
                manager_policy = (
                    policies_by_id.get(int(manager["manager_policy_version_id"]))
                    if manager and manager.get("manager_policy_version_id") is not None
                    else None
                )
                if manager and manager.get("manager_policy_version_id") is not None and manager_policy is None:
                    raise ValueError("Manager policy version missing")
                first_issue = {
                    "run": run, "predictions": predictions,
                    "manager": manager,
                    "feature_snapshots": snapshots_by_pair.get(key, []),
                    "agent_configs": configs,
                    "manager_policy": manager_policy,
                }
                version = issue_version
            records[match_id] = {
                "match_version": version,
                "first_issue": first_issue,
                "result_observation": results_by_fixture.get(match_id),
            }
    return records

def _fixtures_for_runs(
    conn: psycopg.Connection, run_ids: list[int], *, as_of: datetime,
) -> list[int]:
    """Resolve every requested run at the declared export cutoff.

    A missing or ineligible named run is an incomplete cohort declaration,
    not permission to silently narrow the supplied population.
    """
    requested = sorted(set(int(value) for value in run_ids))
    as_of = _utc(as_of)
    eligible = {
        int(row[0]) for row in conn.execute("""
            SELECT prediction_run_id
            FROM prediction_runs
            WHERE prediction_run_id = ANY (%s)
              AND run_status = 'COMPLETED'
              AND experiment_id IS NULL
              AND prediction_contract_version = 'predictive_agent_result_v1'
              AND prediction_finalized_at IS NOT NULL
              AND prediction_finalized_at <= %s
              AND as_of <= %s AND created_at <= %s
        """, (requested, as_of, as_of, as_of)).fetchall()
    }
    unavailable = sorted(set(requested) - eligible)
    if unavailable:
        raise ValueError(f"requested run missing or not eligible at cutoff: {unavailable}")
    rows = conn.execute("""
        SELECT prediction_run_id, match_id
        FROM prediction_run_targets
        WHERE prediction_run_id = ANY (%s) AND created_at <= %s
        ORDER BY prediction_run_id, match_id
    """, (requested, as_of)).fetchall()
    # A verified zero-target run contributes zero fixtures; its ID remains in
    # the declared population reference. Only an entirely empty roster fails.
    return sorted({int(row[1]) for row in rows})


def run(
    conn: psycopg.Connection,
    *,
    fixture_ids: list[int] | None = None,
    run_ids: list[int] | None = None,
    as_of: datetime,
    grade_at: datetime,
    arms: Mapping[str, Any],
    population_evidence_ref: str | None = None,
) -> dict[str, Any]:
    # Resolve the declared roster and read its original records in one snapshot.
    # The native helper also safely reuses an existing read-only snapshot.
    with research_snapshot(conn, timeout_seconds=60):
        if fixture_ids is None:
            if not run_ids:
                raise ValueError("fixture_ids or run_ids required")
            fixture_ids = _fixtures_for_runs(conn, run_ids, as_of=as_of)
            if population_evidence_ref is None:
                population_evidence_ref = (
                    "production_prediction_run_targets:run_ids="
                    + ",".join(str(value) for value in sorted(set(map(int, run_ids))))
                    + f":as_of={_iso(_utc(as_of))}:completed_non_experiment_runs"
                )
        if not fixture_ids:
            raise ValueError("no fixtures in export roster")
        if not population_evidence_ref or not str(population_evidence_ref).strip():
            raise ValueError("population_evidence_ref required")
        records = _load_fixture_records(conn, fixture_ids, as_of)
    roster, forecasts, grades = build_neutral_export(
        fixtures=fixture_ids, as_of=as_of, grade_at=grade_at, arms=arms,
        population_evidence_ref=population_evidence_ref, records=records,
    )
    return {"roster": roster, "forecasts": forecasts, "grades": grades,
            "records": records}


def write_export(
    output_dir: Path,
    *,
    roster: Mapping[str, Any],
    forecasts: Mapping[str, Any],
    grades: Mapping[str, Any],
    bundles: list[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {name: output_dir / f"{name}.json"
             for name in ("roster", "forecasts", "grades")}
    if any(path.exists() for path in paths.values()):
        raise FileExistsError("refusing to overwrite existing neutral export")
    roster_bytes = (json.dumps(roster, sort_keys=True, indent=2, allow_nan=False)
                    .encode("utf-8") + b"\n")
    paths["roster"].write_bytes(roster_bytes)
    roster_sha = hashlib.sha256(roster_bytes).hexdigest()
    forecasts_doc = dict(forecasts)
    grades_doc = dict(grades)
    forecasts_doc["roster_sha256"] = roster_sha
    grades_doc["roster_sha256"] = roster_sha
    paths["forecasts"].write_bytes(
        json.dumps(forecasts_doc, sort_keys=True, indent=2, allow_nan=False)
        .encode("utf-8") + b"\n")
    paths["grades"].write_bytes(
        json.dumps(grades_doc, sort_keys=True, indent=2, allow_nan=False)
        .encode("utf-8") + b"\n")
    manifest = {
        "version": VERSION,
        "schema_version": NEUTRAL_SCHEMA_VERSION,
        "roster_sha256": roster_sha,
        "files": {name: {
            "path": paths[name].name,
            "sha256": hashlib.sha256(paths[name].read_bytes()).hexdigest(),
            "bytes": paths[name].stat().st_size,
        } for name in ("roster", "forecasts", "grades")},
        "roster_rows": len(roster["rows"]),
        "forecast_rows": len(forecasts_doc["rows"]),
        "grade_rows": len(grades_doc["rows"]),
        "source_lineage": {
            "arm_basis": "ORIGINAL",
            "first_issued_only": True,
            "later_evaluation_rows_not_promoted": True,
            "locked_input_replay_arms": 0,
            "later_reconstruction_arms": 0,
        },
        "independent_receipt_timestamps_fabricated": False,
        "clock_basis": "internal_database_clock_only",
        "study_activated": False,
        "prospective_validation_established": False,
    }
    if bundles is not None:
        bundle_path = output_dir / "input_bundles.jsonl"
        if bundle_path.exists():
            raise FileExistsError("refusing to overwrite existing input bundles")
        with bundle_path.open("wb") as handle:
            for bundle in bundles:
                handle.write(_canonical_bytes(bundle) + b"\n")
        manifest["files"]["input_bundles"] = {
            "path": bundle_path.name,
            "sha256": hashlib.sha256(bundle_path.read_bytes()).hexdigest(),
            "bytes": bundle_path.stat().st_size,
        }
    manifest_path = output_dir / "export_manifest.json"
    if manifest_path.exists():
        raise FileExistsError("refusing to overwrite existing export manifest")
    manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n",
                             encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", action="append", type=int)
    parser.add_argument("--fixture-id", action="append", type=int)
    parser.add_argument("--as-of-utc", required=True)
    parser.add_argument("--grade-at-utc", required=True)
    parser.add_argument("--arm-metadata", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--population-evidence-ref")
    parser.add_argument("--dsn-env", default="TENNIS_DATABASE_URL")
    args = parser.parse_args(argv)
    if not args.run_id and not args.fixture_id:
        parser.error("--run-id or --fixture-id required")
    dsn = os.environ.get(args.dsn_env)
    if not dsn:
        parser.error(f"{args.dsn_env} required in environment")
    arms = json.loads(args.arm_metadata.read_text(encoding="utf-8"))
    if isinstance(arms, dict) and "arms" in arms and isinstance(arms["arms"], list):
        arms = {item["arm_id"]: item for item in arms["arms"]}
    as_of = _utc(datetime.fromisoformat(args.as_of_utc.replace("Z", "+00:00")))
    grade_at = _utc(datetime.fromisoformat(args.grade_at_utc.replace("Z", "+00:00")))
    with psycopg.connect(dsn, autocommit=True, connect_timeout=10,
                         options="-c default_transaction_read_only=on") as conn:
        output = run(
            conn, fixture_ids=args.fixture_id, run_ids=args.run_id,
            as_of=as_of, grade_at=grade_at, arms=arms,
            population_evidence_ref=args.population_evidence_ref,
        )
    bundles = []
    for fixture_id in sorted(output["records"]):
        record = output["records"][fixture_id]
        issue = record.get("first_issue")
        if issue is None:
            continue
        bundles.append(_build_input_bundle(
            match_id=fixture_id, run=issue["run"],
            match_version=record["match_version"],
            predictions=issue["predictions"], manager=issue["manager"],
            feature_snapshots=issue["feature_snapshots"],
            agent_configs=issue["agent_configs"],
            manager_policy=issue["manager_policy"],
        ))
    manifest = write_export(
        args.out_dir, roster=output["roster"],
        forecasts=output["forecasts"], grades=output["grades"],
        bundles=bundles,
    )
    print(json.dumps({
        "version": VERSION,
        "roster_rows": manifest["roster_rows"],
        "forecast_rows": manifest["forecast_rows"],
        "grade_rows": manifest["grade_rows"],
        "roster_sha256": manifest["roster_sha256"],
        "study_activated": False,
        "independent_receipt_timestamps_fabricated": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
