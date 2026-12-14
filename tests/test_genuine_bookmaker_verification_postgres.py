"""Native PostgreSQL tests for the isolated genuine verification command.

These tests cover the existing player-source-ID identity fallback, exact
name/time reconciliation, failure-closed ambiguity, persistence of provider
links and the fresh-window manifest rules. They never call a provider.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from sports_edge_tennis.live.genuine_bookmaker_verification import (
    _seed_fixture,
    load_manifest,
    persist_resolved_provider_identity,
    resolve_fixture_provider_identity,
    select_original_forecast,
)


def _fixture_manifest(*, existing_ids=True):
    base = datetime.now(UTC) - timedelta(hours=2)
    start = base + timedelta(hours=2)
    fixture = {
        "canonical_match_id": 4242,
        "canonical_match_version_id": 9001,
        "tournament_name": "Test Challenger",
        "tour_scope": "CHALLENGER",
        "competition_tier": "CHALLENGER",
        "surface": "HARD",
        "round_code": "R32",
        "best_of_sets": 3,
        "scheduled_start_utc": start.isoformat().replace("+00:00", "Z"),
        "player_1_name": "Canonical One",
        "player_2_name": "Canonical Two",
        "player_1_canonical_id": 1,
        "player_2_canonical_id": 2,
        "api_tennis_match_id": "api-test-4242",
        "api_tennis_tournament_id": "api-tour-4242",
        "api_tennis_player_1_id": "api-p1-4242",
        "api_tennis_player_2_id": "api-p2-4242",
    }
    if existing_ids:
        fixture["existing_oddspapi_player_ids"] = {
            "player_1": "test-provider-1", "player_2": "test-provider-2",
        }
    return {"fixture": fixture}, base, start


def _provider_row(*, fixture_id="id-test-provider-1", tournament_id=303,
                  p1_id="test-provider-1", p2_id="test-provider-2",
                  p1_name="Provider Alpha", p2_name="Provider Beta",
                  start=None):
    return {
        "fixtureId": fixture_id, "sportId": 12, "tournamentId": tournament_id,
        "participant1Id": p1_id, "participant1Name": p1_name,
        "participant2Id": p2_id, "participant2Name": p2_name,
        "startTime": start.isoformat(),
    }


def test_player_id_fallback_resolves_and_persists_direct_mapping(db):
    manifest, base, start = _fixture_manifest()
    seeded = _seed_fixture(db, manifest, seed_time=base)
    receipt = base + timedelta(minutes=5)
    row = _provider_row(start=start)
    resolved, diagnostics = resolve_fixture_provider_identity(
        db, [row], manifest_fixture=manifest["fixture"], seeded=seeded,
        discovery_receipt=receipt)
    assert resolved is not None
    assert resolved["method"] == "EXISTING_ODDSPAPI_PLAYER_ID_MAPPING"
    assert resolved["resolution"].candidate.provider_orientation == "DIRECT"
    assert diagnostics["resolved"] == 1
    assert diagnostics["player_id_fallback_matches"] == 1
    persist_resolved_provider_identity(
        db, envelope=resolved["envelope"], resolution=resolved["resolution"],
        seeded=seeded, manifest_fixture=manifest["fixture"],
        discovery_receipt=receipt)
    assert db.execute(
        "SELECT source_match_id FROM match_source_ids WHERE match_id=%s AND source_system='ODDSPAPI'",
        (seeded["match_id"],)).fetchone() == ("id-test-provider-1",)
    assert set(db.execute(
        "SELECT player_id, source_player_id FROM player_source_ids "
        "WHERE source_system='ODDSPAPI' ORDER BY source_player_id").fetchall()) == {
        (seeded["player_1_id"], "test-provider-1"),
        (seeded["player_2_id"], "test-provider-2")}
    cache = db.execute(
        "SELECT oddspapi_event_id, oddspapi_tournament_id, player_orientation, resolution_status "
        "FROM oddspapi_event_identity_cache WHERE canonical_match_id=%s",
        (seeded["match_id"],)).fetchone()
    assert cache == ("id-test-provider-1", 303, "DIRECT", "EXACT")
    assert db.execute(
        "SELECT source_tournament_id FROM tournament_source_ids "
        "WHERE tournament_id=%s AND source_system='ODDSPAPI'",
        (seeded["tournament_id"],)).fetchone() == ("303",)


@pytest.mark.parametrize("p1_id,p2_id,orientation", [
    ("test-provider-2", "test-provider-1", "REVERSED"),
])
def test_player_id_fallback_resolves_reversed_orientation(db, p1_id, p2_id, orientation):
    manifest, base, start = _fixture_manifest()
    seeded = _seed_fixture(db, manifest, seed_time=base)
    receipt = base + timedelta(minutes=5)
    row = _provider_row(p1_id=p1_id, p2_id=p2_id, start=start)
    resolved, diagnostics = resolve_fixture_provider_identity(
        db, [row], manifest_fixture=manifest["fixture"], seeded=seeded,
        discovery_receipt=receipt)
    assert resolved is not None
    assert diagnostics["player_id_fallback_matches"] == 1
    assert resolved["resolution"].candidate.provider_orientation == orientation
    persist_resolved_provider_identity(
        db, envelope=resolved["envelope"], resolution=resolved["resolution"],
        seeded=seeded, manifest_fixture=manifest["fixture"],
        discovery_receipt=receipt)
    cache = db.execute(
        "SELECT player_orientation FROM oddspapi_event_identity_cache "
        "WHERE canonical_match_id=%s", (seeded["match_id"],)).fetchone()
    assert cache == (orientation,)


def test_name_time_reconciliation_is_preferred_when_names_match(db):
    manifest, base, start = _fixture_manifest(existing_ids=False)
    seeded = _seed_fixture(db, manifest, seed_time=base)
    receipt = base + timedelta(minutes=5)
    row = _provider_row(
        p1_id="different-1", p2_id="different-2",
        p1_name="Canonical One", p2_name="Canonical Two", start=start)
    resolved, diagnostics = resolve_fixture_provider_identity(
        db, [row], manifest_fixture=manifest["fixture"], seeded=seeded,
        discovery_receipt=receipt)
    assert resolved is not None
    assert resolved["method"] == "NAME_TIME_RECONCILIATION"
    assert diagnostics["name_time_matches"] == 1
    assert diagnostics["player_id_fallback_matches"] == 0


def test_duplicate_provider_rows_fail_closed(db):
    manifest, base, start = _fixture_manifest()
    seeded = _seed_fixture(db, manifest, seed_time=base)
    receipt = base + timedelta(minutes=5)
    row = _provider_row(start=start)
    resolved, diagnostics = resolve_fixture_provider_identity(
        db, [row, dict(row)], manifest_fixture=manifest["fixture"], seeded=seeded,
        discovery_receipt=receipt)
    assert resolved is None
    assert diagnostics["resolved"] == 2
    assert db.execute(
        "SELECT count(*) FROM match_source_ids WHERE match_id=%s AND source_system='ODDSPAPI'",
        (seeded["match_id"],)).fetchone()[0] == 0


def test_name_mismatch_without_known_player_ids_does_not_substitute(db):
    manifest, base, start = _fixture_manifest(existing_ids=False)
    seeded = _seed_fixture(db, manifest, seed_time=base)
    receipt = base + timedelta(minutes=5)
    row = _provider_row(start=start)
    resolved, diagnostics = resolve_fixture_provider_identity(
        db, [row], manifest_fixture=manifest["fixture"], seeded=seeded,
        discovery_receipt=receipt)
    assert resolved is None
    assert diagnostics == {
        "provider_rows": 1, "parseable_rows": 1,
        "within_time_window_rows": 1, "name_time_matches": 0,
        "player_id_fallback_matches": 0, "resolved": 0,
    }


def test_original_forecast_attribution_uses_earliest_run_not_later_rerun():
    rows = [
        {"prediction_run_id": 3413, "as_of_utc": "2026-12-14T16:06:38.619885Z",
         "manager_status": "NO_BET", "reason_code": "AGENT3_ABSTENTION_SPREAD_EXCEEDED"},
        {"prediction_run_id": 3407, "as_of_utc": "2026-12-14T12:05:19.418105Z",
         "manager_status": "NO_BET", "reason_code": "AGENT3_ABSTENTION_SPREAD_EXCEEDED"},
        {"prediction_run_id": 3409, "as_of_utc": "2026-12-14T13:06:21.903398Z",
         "manager_status": "NO_BET", "reason_code": "AGENT3_ABSTENTION_SPREAD_EXCEEDED"},
    ]
    selected = select_original_forecast(rows)
    assert selected["prediction_run_id"] == 3407
    assert select_original_forecast([]) is None


def test_manifest_accepts_fresh_fixture_and_enforces_window_rules(tmp_path):
    manifest, base, start = _fixture_manifest()
    now = base + timedelta(minutes=10)
    payload = {
        "version": "FORWARD_BOOKMAKER_VERIFICATION_MANIFEST_V1",
        "authorization_reference": "AUTH-TEST",
        "retention_reference": "RETENTION-TEST",
        "allowance_reference": "ALLOWANCE-TEST",
        "allowance_observed_at": (now - timedelta(minutes=1)).isoformat(),
        "expires_at": (now + timedelta(minutes=40)).isoformat(),
        "authorized_ceiling": 4,
        "configured_cycle_limit": 5,
        "max_attempts": 4,
        "planned_requests": {"discovery": 1, "odds_by_bookmaker": 3, "total": 4},
        "selection_rule": "earliest eligible fixture",
        "frozen_at_utc": (start - timedelta(minutes=90)).isoformat(),
        "fixture": manifest["fixture"],
        "bookmakers": ["pinnacle+30", "1xbet", "bet365"],
        "expected_isolated_database": "tennis_db",
        "forecast_evidence_path": "ops/verification/forecast.json",
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    loaded, digest = load_manifest(path, now=now)
    assert loaded["fixture"]["canonical_match_id"] == 4242
    assert len(digest) == 64

    payload["frozen_at_utc"] = (start - timedelta(minutes=89)).isoformat()
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="90-minute"):
        load_manifest(path, now=now)

    payload["frozen_at_utc"] = (start - timedelta(minutes=90)).isoformat()
    payload["fixture"]["tournament_name"] = "Test Challenger Qualification"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="qualification"):
        load_manifest(path, now=now)
