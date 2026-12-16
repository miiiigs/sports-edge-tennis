from datetime import UTC, datetime, timedelta

import pytest

from sports_edge_tennis.validation.prospective_28_day_plan import (
    ORIGINAL_FORECAST_A1_THRESHOLD,
    ORIGINAL_FORECAST_FALLBACK_THRESHOLD,
    SETTLEMENT_GRACE_DAYS,
    WINDOW_DAYS,
    build_spec,
    verify_spec,
)
from sports_edge_tennis.validation.prospective_policy_registry import POLICIES

BOUNDARY = "2026-12-21T00:00:00Z"
CREATED = "2026-12-14T19:00:00Z"
SOURCE = "cf200742ef2fbaf6325b920606a01647597bca68"


def test_spec_is_deterministic_and_reuses_frozen_policies():
    first = build_spec(boundary_utc=BOUNDARY, source_commit=SOURCE, created_at=CREATED)
    second = build_spec(
        boundary_utc=datetime(2026, 12, 21, tzinfo=UTC),
        source_commit=SOURCE,
        created_at=datetime(2026, 12, 14, 19, tzinfo=UTC),
    )
    assert first == second
    assert verify_spec(first) == []
    assert first["activation_eligible"] is False
    assert first["production_or_publication_change"] is False
    assert first["changes_to_manager_or_thresholds"] is False
    assert [(a["arm"], a["experiment_id"], a["selection_policy"], a["threshold"])
            for a in first["arms"]] == [
        (key, POLICIES[key].experiment_id, POLICIES[key].selection_policy,
         POLICIES[key].threshold)
        for key in ("A", "B", "C", "D")
    ]
    archival = first["protocols"]["archival_prospective_policy_registry"]
    original = first["protocols"]["original_forecast_protocol"]
    assert archival["thresholds"] == {"B": "0.668060", "C": "0.7070145", "D": "0.648708"}
    assert original["a1_threshold"] == ORIGINAL_FORECAST_A1_THRESHOLD == "0.692287"
    assert original["fallback_threshold"] == ORIGINAL_FORECAST_FALLBACK_THRESHOLD == "0.6478905"
    assert original["primary_paired_comparison"] == (
        "fallback_vs_exact_snapshot_overall_elo_paired_brier"
    )
    assert original["coverage_requirement"] == "fallback_coverage_at_least_a1_coverage"
    assert original["uses_archival_policy_registry_thresholds"] is False
    assert first["original_forecast_protocol"] == original
    assert first["archival_prospective_policy_registry"] == archival


def test_window_and_settlement_grace_are_exact():
    spec = build_spec(boundary_utc=BOUNDARY, source_commit=SOURCE, created_at=CREATED)
    assert WINDOW_DAYS == 28 and SETTLEMENT_GRACE_DAYS == 7
    assert spec["freeze_boundary_utc"] == BOUNDARY
    assert spec["evaluation_end_utc"] == "2027-01-18T00:00:00Z"
    assert spec["settlement_as_of_utc"] == "2027-01-25T00:00:00Z"
    assert spec["population_definition"]["first_issued_only"] is True
    assert spec["frozen_comparison_rules"][
        "disputed_fixture_original_and_corrected_side_ids_preserved"
    ] is True


def test_past_boundary_and_non_utc_or_invalid_source_are_rejected():
    with pytest.raises(ValueError, match="future"):
        build_spec(boundary_utc=CREATED, source_commit=SOURCE, created_at=CREATED)
    with pytest.raises(ValueError, match="source_commit"):
        build_spec(boundary_utc=BOUNDARY, source_commit="not-a-sha", created_at=CREATED)
    with pytest.raises(ValueError, match="timezone-aware"):
        build_spec(boundary_utc="2026-12-21T00:00:00", source_commit=SOURCE, created_at=CREATED)
    with pytest.raises(ValueError, match="precedes"):
        build_spec(
            boundary_utc=datetime(2026, 11, 1, tzinfo=UTC),
            source_commit=SOURCE,
            created_at=datetime(2026, 10, 1, tzinfo=UTC),
        )


def test_verify_detects_policy_or_hash_drift():
    spec = build_spec(boundary_utc=BOUNDARY, source_commit=SOURCE, created_at=CREATED)
    tampered = {**spec, "spec_sha256": "0" * 64}
    assert "spec_sha256 mismatch" in verify_spec(tampered)
    changed = {**spec, "arms": [dict(a) for a in spec["arms"]]}
    changed["arms"][0]["threshold"] = "0.999"
    body = {k: v for k, v in changed.items() if k != "spec_sha256"}
    import hashlib, json
    changed["spec_sha256"] = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        .encode()).hexdigest()
    assert "arms do not match the frozen prospective policy registry" in verify_spec(changed)

    substituted = {**spec, "protocols": {
        "archival_prospective_policy_registry": spec["protocols"]["archival_prospective_policy_registry"],
        "original_forecast_protocol": {
            **spec["protocols"]["original_forecast_protocol"],
            "a1_threshold": "0.668060",
            "fallback_threshold": "0.648708",
        },
    }}
    substituted["original_forecast_protocol"] = substituted["protocols"]["original_forecast_protocol"]
    body = {k: v for k, v in substituted.items() if k != "spec_sha256"}
    substituted["spec_sha256"] = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        .encode()).hexdigest()
    problems = verify_spec(substituted)
    assert "original-forecast A1 threshold mismatch" in problems
    assert "original-forecast fallback threshold mismatch" in problems
