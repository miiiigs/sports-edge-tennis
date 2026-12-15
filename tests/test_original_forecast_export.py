import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from sports_edge_tennis.validation.original_forecast_export import (
    ARM_A1, ARM_A2, ARM_MANAGER, FORECAST_ROW_FIELDS, GRADE_ROW_FIELDS,
    ROSTER_ROW_FIELDS, build_neutral_export, validate_arm_metadata,
    write_export,
)

AS_OF = datetime(2026, 12, 15, 15, 5, 46, tzinfo=UTC)
GRADE_AT = datetime(2026, 12, 15, 15, 5, 46, tzinfo=UTC)
START = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 12, 12, 16, 5, 40, tzinfo=UTC)
FINAL = datetime(2026, 12, 12, 16, 8, 14, tzinfo=UTC)


def _arms():
    return {
        ARM_A1: {
            "role": "MODEL", "basis": "ORIGINAL",
            "implementation_ref": "src/agents/agent1_surface_elo.py",
            "implementation_sha256": "a" * 64,
            "configuration_sha256": "b" * 64,
            "selection_rule_ref": "frozen-a1", "frozen_at": "2026-09-08T01:00:57Z",
        },
        ARM_A2: {
            "role": "MODEL", "basis": "ORIGINAL",
            "implementation_ref": "src/agents/agent2_hierarchical_markov.py",
            "implementation_sha256": "c" * 64,
            "configuration_sha256": "d" * 64,
            "selection_rule_ref": "frozen-a2", "frozen_at": "2026-09-08T01:00:57Z",
        },
        ARM_MANAGER: {
            "role": "ACTUAL_MANAGER", "basis": "ORIGINAL",
            "implementation_ref": "src/manager/consensus.py",
            "implementation_sha256": "e" * 64,
            "configuration_sha256": "f" * 64,
            "selection_rule_ref": "manager-policy-v2", "frozen_at": "2026-09-19T16:02:54Z",
        },
    }


def _record(observation=None):
    return {
        "match_version": {
            "match_version_id": 9001, "player_1_id": 11, "player_2_id": 12,
            "match_start_at": START, "tour_scope": "CHALLENGER",
            "qualifying_flag": False, "round_code": "R32",
            "as_of": CUTOFF, "source_observed_at": CUTOFF,
            "ingested_at": CUTOFF, "created_at": CUTOFF,
        },
        "first_issue": {
            "run": {
                "prediction_run_id": 3407, "as_of": CUTOFF,
                "prediction_finalized_at": FINAL, "run_status": "COMPLETED",
                "experiment_id": None,
                "prediction_contract_version": "predictive_agent_result_v1",
            },
            "predictions": [
                {"prediction_id": 1, "agent_code": "AGENT_1_SURFACE_ELO",
                 "prediction_status": "PREDICTED", "selection_side": 2,
                 "win_probability": Decimal("0.573924"),
                 "model_version": "agent1_surface_elo_v1",
                 "feature_version": "agent1_surface_elo_inputs_v1",
                 "agent_config_version_id": 1, "experiment_id": None,
                 "as_of": CUTOFF, "prediction_locked_at": FINAL,
                 "created_at": FINAL, "prediction_run_id": 3407,
                 "abstain_reason_code": None,
                 "probability_representation": "agent1_raw_probability_v1"},
                {"prediction_id": 2, "agent_code": "AGENT_2_HIERARCHICAL_MARKOV",
                 "prediction_status": "PREDICTED", "selection_side": 1,
                 "win_probability": Decimal("0.610000"),
                 "model_version": "agent2_hierarchical_markov_v1",
                 "feature_version": "agent2_serve_return_inputs_v1",
                 "agent_config_version_id": 2, "experiment_id": None,
                 "as_of": CUTOFF, "prediction_locked_at": FINAL,
                 "created_at": FINAL, "prediction_run_id": 3407,
                 "abstain_reason_code": None,
                 "probability_representation": "agent2_raw_probability_v1"},
                {"prediction_id": 3, "agent_code": "AGENT_3_INTRANSITIVITY",
                 "prediction_status": "ABSTAINED", "selection_side": None,
                 "win_probability": None,
                 "model_version": "agent3_intransitivity_v1",
                 "feature_version": "agent3_matchup_network_inputs_v1",
                 "agent_config_version_id": 3, "experiment_id": None,
                 "as_of": CUTOFF, "prediction_locked_at": FINAL,
                 "created_at": FINAL, "prediction_run_id": 3407,
                 "abstain_reason_code": "INSUFFICIENT_MATCHUP_SUPPORT",
                 "probability_representation": None},
            ],
            "manager": {
                "manager_consensus_result_id": 77, "manager_status": "CONSENSUS",
                "selected_side": 2, "consensus_probability": Decimal("0.571245"),
                "reason_code": "NONE", "agent_config_version_id": None,
                "manager_policy_version_id": 362, "created_at": FINAL,
                "as_of": CUTOFF,
            },
            "feature_snapshots": [{
                "prediction_feature_snapshot_id": 5,
                "prediction_id": 1, "prediction_run_id": 3407,
                "match_id": 100, "match_version_id": 9001,
                "agent_config_version_id": 1, "agent_code": "AGENT_1_SURFACE_ELO",
                "player_1_id": 11, "player_2_id": 12, "surface": "HARD",
                "player_1_overall_rating": Decimal("1581.5"),
                "player_2_overall_rating": Decimal("1640.5"),
                "as_of": CUTOFF, "prediction_locked_at": FINAL,
                "created_at": FINAL,
            }],
            "agent_configs": [{
                "agent_config_version_id": 1,
                "agent_code": "AGENT_1_SURFACE_ELO",
                "config_version": "agent1_surface_elo_config_v1",
                "model_version": "agent1_surface_elo_v1",
                "feature_version": "agent1_surface_elo_inputs_v1",
                "calibration_version": None,
                "parameter_schema_version": "agent1_surface_elo_params_v1",
                "config_payload": {"k_scale": "250"},
                "created_at": "2026-09-08T01:00:57Z",
            }],
            "manager_policy": {
                "manager_policy_version_id": 362, "policy_key": "tennis_manager_consensus",
                "policy_version": "v2", "consensus_mode": "WEIGHTED_MEAN",
                "allow_agent3_abstention": True,
                "three_agent_max_probability_spread": Decimal("0.20"),
                "agent3_abstention_max_probability_spread": Decimal("0.20"),
                "min_active_agent_probability": Decimal("0.50"),
                "created_at": "2026-09-19T16:02:54Z",
            },
        },
        "result_observation": observation,
    }


def test_export_binds_exact_fields_and_orients_native_decimal():
    roster, forecasts, grades = build_neutral_export(
        fixtures=[100], as_of=AS_OF, grade_at=GRADE_AT, arms=_arms(),
        population_evidence_ref="test:runs-3435-3436",
        records={100: _record()},
    )
    assert len(roster["rows"]) == 1 and set(roster["rows"][0]) == set(ROSTER_ROW_FIELDS)
    row = roster["rows"][0]
    assert row["players"] == ["11", "12"]
    assert row["match_version_id"] == 9001
    assert row["original_run_id"] == 3407
    assert row["issue_id"] == "run:3407:match:100"
    assert row["tour"] == "CHALLENGER" and row["draw_class"] == "MAIN"
    assert row["agent3_state"] == "ABSTAINED"
    assert len(row["input_snapshot_sha256"]) == 64
    assert "internal_database_clock_only" in row["clock_evidence_ref"]
    assert "independent_external_receipt=false" in row["clock_evidence_ref"]
    assert forecasts["roster_sha256"] == hashlib.sha256(
        json.dumps(roster, sort_keys=True, indent=2, allow_nan=False).encode() + b"\n"
    ).hexdigest()
    assert len(forecasts["rows"]) == 3
    by_arm = {entry["arm_id"]: entry for entry in forecasts["rows"]}
    assert set(by_arm) == {ARM_A1, ARM_A2, ARM_MANAGER}
    for entry in forecasts["rows"]:
        assert set(entry) == set(FORECAST_ROW_FIELDS)
    assert by_arm[ARM_A1]["p1"] == "0.426076"
    assert by_arm[ARM_A1]["status"] == "SELECTED"
    assert by_arm[ARM_A2]["p1"] == "0.610000"
    assert by_arm[ARM_MANAGER]["p1"] == "0.428755"
    assert by_arm[ARM_MANAGER]["status"] == "SELECTED"
    assert grades["roster_sha256"] == forecasts["roster_sha256"]
    assert grades["rows"] == []


def test_missing_first_issue_retains_roster_slot_and_no_scores_are_invented():
    record = _record()
    record["first_issue"] = None
    roster, forecasts, grades = build_neutral_export(
        fixtures=[100], as_of=AS_OF, grade_at=GRADE_AT, arms=_arms(),
        population_evidence_ref="test:missing",
        records={100: record},
    )
    row = roster["rows"][0]
    assert row["fixture_id"] == 100
    assert row["original_run_id"] is None
    assert row["first_issue_evidence_ref"] is None
    assert row["agent3_state"] == "MISSING"
    assert forecasts["rows"] == []
    assert grades["rows"] == []


def test_completed_grade_requires_winner_and_known_cutoff():
    record = _record({
        "match_result_observation_id": 12, "outcome_status": "COMPLETED",
        "winner_side": 2, "as_of": AS_OF, "source_observed_at": AS_OF,
        "ingested_at": AS_OF, "known_at": AS_OF,
    })
    _roster, _forecasts, grades = build_neutral_export(
        fixtures=[100], as_of=AS_OF, grade_at=GRADE_AT, arms=_arms(),
        population_evidence_ref="test:grade", records={100: record},
    )
    assert len(grades["rows"]) == 1
    assert set(grades["rows"][0]) == set(GRADE_ROW_FIELDS)
    assert grades["rows"][0]["status"] == "COMPLETED"
    assert grades["rows"][0]["winner_side"] == 2
    assert grades["rows"][0]["evidence_ref"] == "match_result_observations:12"


def test_arm_metadata_requires_real_original_identities():
    bad = _arms()
    bad[ARM_A1]["basis"] = "LATER_RECONSTRUCTION"
    with pytest.raises(ValueError, match="ORIGINAL"):
        validate_arm_metadata(bad)
    bad = _arms()
    del bad[ARM_A2]
    with pytest.raises(ValueError, match="three"):
        validate_arm_metadata(bad)


def test_write_export_is_create_exclusive_and_manifest_bound(tmp_path: Path):
    roster, forecasts, grades = build_neutral_export(
        fixtures=[100], as_of=AS_OF, grade_at=GRADE_AT, arms=_arms(),
        population_evidence_ref="test:write", records={100: _record()},
    )
    manifest = write_export(tmp_path, roster=roster, forecasts=forecasts,
                            grades=grades)
    assert manifest["study_activated"] is False
    assert manifest["independent_receipt_timestamps_fabricated"] is False
    assert manifest["source_lineage"]["first_issued_only"] is True
    for name in ("roster", "forecasts", "grades"):
        entry = manifest["files"][name]
        path = tmp_path / entry["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
    with pytest.raises(FileExistsError):
        write_export(tmp_path, roster=roster, forecasts=forecasts, grades=grades)
