"""Identity consistency regressions for the isolated verification helper.

Every row is invented in the disposable test database. No provider, production
runner, publication, credential operation, or customer endpoint is invoked.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from sports_edge_tennis.live.genuine_bookmaker_verification import (
    _seed_fixture,
    persist_resolved_provider_identity,
    resolve_fixture_provider_identity,
)
from test_genuine_bookmaker_verification_postgres import _fixture_manifest, _provider_row


def _case(db, *, existing_ids=True, names_match=False):
    manifest, _, _ = _fixture_manifest(existing_ids=existing_ids)
    base = datetime.now(UTC) - timedelta(minutes=2)
    start = datetime.now(UTC) + timedelta(hours=3)
    manifest['fixture']['scheduled_start_utc'] = start.isoformat()
    seeded = _seed_fixture(db, manifest, seed_time=base)
    receipt = datetime.now(UTC) + timedelta(seconds=5)
    names = ({'p1_name': 'Canonical One', 'p2_name': 'Canonical Two'}
             if names_match else {})
    row = _provider_row(start=start, **names)
    return manifest, seeded, receipt, row


def _resolve(db, manifest, seeded, receipt, row):
    return resolve_fixture_provider_identity(
        db, [row], manifest_fixture=manifest['fixture'], seeded=seeded,
        discovery_receipt=receipt)[0]


def _persist(db, manifest, seeded, receipt, resolved):
    return persist_resolved_provider_identity(
        db, envelope=resolved['envelope'], resolution=resolved['resolution'],
        seeded=seeded, manifest_fixture=manifest['fixture'],
        discovery_receipt=receipt)


def _other_match(db, seeded):
    return int(db.execute(
        'INSERT INTO matches(tournament_edition_id) VALUES (%s) RETURNING match_id',
        (seeded['edition_id'],)).fetchone()[0])


def _bind_event(db, match, event, version=None, source='ODDSPAPI'):
    db.execute(
        'INSERT INTO match_source_ids(match_id,match_version_id,source_system,source_match_id) '
        'VALUES (%s,%s,%s,%s)', (match, version, source, event))


def _assert_no_target_identity(db, seeded):
    assert db.execute(
        "SELECT count(*) FROM match_source_ids WHERE match_id=%s AND source_system='ODDSPAPI'",
        (seeded['match_id'],)).fetchone()[0] == 0
    assert db.execute(
        'SELECT count(*) FROM oddspapi_event_identity_cache WHERE canonical_match_id=%s',
        (seeded['match_id'],)).fetchone()[0] == 0
    assert db.execute(
        'SELECT count(*) FROM oddspapi_event_identity_history WHERE canonical_match_id=%s',
        (seeded['match_id'],)).fetchone()[0] == 0


def test_existing_name_time_identity_resolves_without_manifest_fallback_ids(db):
    manifest, seeded, receipt, row = _case(db, existing_ids=False, names_match=True)
    first = _resolve(db, manifest, seeded, receipt, row)
    assert first is not None
    _persist(db, manifest, seeded, receipt, first)
    second = _resolve(db, manifest, seeded, receipt, row)
    assert second is not None
    assert second['resolution'].status == 'EXISTING'
    assert second['method'] == 'NAME_TIME_RECONCILIATION'


def test_provider_event_owned_by_other_match_cannot_be_a_player_id_fallback(db):
    manifest, seeded, receipt, row = _case(db)
    other = _other_match(db, seeded)
    _bind_event(db, other, row['fixtureId'])
    resolved = _resolve(db, manifest, seeded, receipt, row)
    assert resolved is None
    _assert_no_target_identity(db, seeded)


def test_canonical_match_with_other_provider_event_cannot_get_second_event(db):
    manifest, seeded, receipt, row = _case(db)
    _bind_event(db, seeded['match_id'], 'already-known-provider-event', seeded['match_version_id'])
    assert _resolve(db, manifest, seeded, receipt, row) is None


def test_conflicting_betradar_mapping_cannot_be_a_player_id_fallback(db):
    manifest, seeded, receipt, row = _case(db)
    other = _other_match(db, seeded)
    _bind_event(db, other, 'sr:sport_event:1234567', source='SPORTRADAR')
    row['externalProviders'] = {'betradarId': '1234567'}
    assert _resolve(db, manifest, seeded, receipt, row) is None
    _assert_no_target_identity(db, seeded)


def test_existing_abbreviated_names_with_consistent_ids_remain_usable(db):
    manifest, seeded, receipt, row = _case(db)
    first = _resolve(db, manifest, seeded, receipt, row)
    assert first is not None
    _persist(db, manifest, seeded, receipt, first)
    second = _resolve(db, manifest, seeded, receipt, row)
    assert second is not None
    assert second['method'] == 'EXISTING_ODDSPAPI_PLAYER_ID_MAPPING'
    _persist(db, manifest, seeded, receipt, second)
    assert db.execute(
        "SELECT count(*) FROM match_source_ids WHERE match_id=%s AND source_system='ODDSPAPI'",
        (seeded['match_id'],)).fetchone()[0] == 1


def test_fallback_persistence_rechecks_event_assignment(db):
    manifest, seeded, receipt, row = _case(db)
    resolved = _resolve(db, manifest, seeded, receipt, row)
    assert resolved is not None
    _bind_event(db, _other_match(db, seeded), row['fixtureId'])
    with pytest.raises(RuntimeError):
        _persist(db, manifest, seeded, receipt, resolved)
    _assert_no_target_identity(db, seeded)


def test_fallback_persistence_rechecks_canonical_event_assignment(db):
    manifest, seeded, receipt, row = _case(db)
    resolved = _resolve(db, manifest, seeded, receipt, row)
    assert resolved is not None
    _bind_event(db, seeded['match_id'], 'newly-assigned-other-event', seeded['match_version_id'])
    with pytest.raises(RuntimeError):
        _persist(db, manifest, seeded, receipt, resolved)
    assert db.execute(
        "SELECT source_match_id FROM match_source_ids WHERE match_id=%s AND source_system='ODDSPAPI'",
        (seeded['match_id'],)).fetchall() == [('newly-assigned-other-event',)]
    assert db.execute(
        'SELECT count(*) FROM oddspapi_event_identity_cache WHERE canonical_match_id=%s',
        (seeded['match_id'],)).fetchone()[0] == 0


@pytest.mark.parametrize('names_match', [False, True])
def test_failed_player_binding_persistence_leaves_no_partial_event_or_cache(db, names_match):
    manifest, seeded, receipt, row = _case(db, names_match=names_match)
    resolved = _resolve(db, manifest, seeded, receipt, row)
    assert resolved is not None
    other_player = int(db.execute(
        "INSERT INTO players(canonical_name) VALUES ('Unrelated Player') RETURNING player_id"
    ).fetchone()[0])
    db.execute(
        "INSERT INTO player_source_ids(player_id,source_system,source_player_id) VALUES (%s,'ODDSPAPI',%s)",
        (other_player, row['participant1Id']))
    with pytest.raises(RuntimeError):
        _persist(db, manifest, seeded, receipt, resolved)
    _assert_no_target_identity(db, seeded)


def test_existing_player_binding_conflict_stops_fallback_before_persistence(db):
    manifest, seeded, receipt, row = _case(db)
    db.execute(
        "INSERT INTO player_source_ids(player_id,source_system,source_player_id) VALUES (%s,'ODDSPAPI',%s)",
        (seeded['player_2_id'], row['participant1Id']))
    assert _resolve(db, manifest, seeded, receipt, row) is None
    _assert_no_target_identity(db, seeded)


def test_consistent_betradar_mapping_preserves_abbreviated_name_fallback(db):
    manifest, seeded, receipt, row = _case(db)
    _bind_event(db, seeded['match_id'], 'sr:sport_event:1234567',
                seeded['match_version_id'], source='SPORTRADAR')
    row['externalProviders'] = {'betradarId': '1234567'}
    resolved = _resolve(db, manifest, seeded, receipt, row)
    assert resolved is not None
    assert resolved['method'] == 'EXISTING_ODDSPAPI_PLAYER_ID_MAPPING'
    _persist(db, manifest, seeded, receipt, resolved)


def test_two_betradar_candidates_cannot_be_a_player_id_fallback(db):
    manifest, seeded, receipt, row = _case(db)
    _bind_event(db, seeded['match_id'], 'sr:sport_event:1234567',
                seeded['match_version_id'], source='SPORTRADAR')
    _bind_event(db, _other_match(db, seeded), '1234567', source='SPORTRADAR')
    row['externalProviders'] = {'betradarId': '1234567'}
    assert _resolve(db, manifest, seeded, receipt, row) is None
    _assert_no_target_identity(db, seeded)


def test_conflicting_tournament_mapping_rolls_back_whole_identity(db):
    manifest, seeded, receipt, row = _case(db)
    resolved = _resolve(db, manifest, seeded, receipt, row)
    other_tournament = int(db.execute(
        "INSERT INTO tournaments(canonical_name,tour_scope,competition_tier) "
        "VALUES ('Other Challenger','CHALLENGER','CHALLENGER') RETURNING tournament_id"
    ).fetchone()[0])
    db.execute(
        "INSERT INTO tournament_source_ids(tournament_id,source_system,source_tournament_id) "
        "VALUES (%s,'ODDSPAPI',%s)", (other_tournament, str(row['tournamentId'])))
    with pytest.raises(RuntimeError):
        _persist(db, manifest, seeded, receipt, resolved)
    _assert_no_target_identity(db, seeded)
    assert db.execute(
        "SELECT count(*) FROM player_source_ids WHERE source_system='ODDSPAPI'"
    ).fetchone()[0] == 0
    assert db.execute(
        "SELECT tournament_id FROM tournament_source_ids WHERE source_system='ODDSPAPI' "
        "AND source_tournament_id=%s", (str(row['tournamentId']),)
    ).fetchone()[0] == other_tournament


def test_failure_at_final_cache_write_rolls_back_related_identity_rows(db, monkeypatch):
    from sports_edge_tennis.live import genuine_bookmaker_verification as verification
    manifest, seeded, receipt, row = _case(db)
    resolved = _resolve(db, manifest, seeded, receipt, row)

    def failed_cache_write(*args, **kwargs):
        raise RuntimeError('invented cache persistence failure')

    monkeypatch.setattr(verification, 'upsert_cached_identity', failed_cache_write)
    with pytest.raises(RuntimeError, match='invented cache persistence failure'):
        _persist(db, manifest, seeded, receipt, resolved)
    _assert_no_target_identity(db, seeded)
    assert db.execute(
        "SELECT count(*) FROM player_source_ids WHERE source_system='ODDSPAPI'"
    ).fetchone()[0] == 0
    assert db.execute(
        "SELECT count(*) FROM tournament_source_ids WHERE source_system='ODDSPAPI'"
    ).fetchone()[0] == 0


def test_existing_named_event_with_conflicting_betradar_owner_is_unavailable(db):
    manifest, seeded, receipt, row = _case(db, names_match=True)
    first = _resolve(db, manifest, seeded, receipt, row)
    _persist(db, manifest, seeded, receipt, first)
    _bind_event(db, _other_match(db, seeded), 'sr:sport_event:1234567', source='SPORTRADAR')
    row['externalProviders'] = {'betradarId': '1234567'}
    assert _resolve(db, manifest, seeded, receipt, row) is None
    assert db.execute(
        'SELECT count(*) FROM oddspapi_event_identity_history WHERE canonical_match_id=%s',
        (seeded['match_id'],)).fetchone()[0] == 1


def test_existing_named_event_rechecks_betradar_before_persistence(db):
    manifest, seeded, receipt, row = _case(db, names_match=True)
    row['externalProviders'] = {'betradarId': '1234567'}
    first = _resolve(db, manifest, seeded, receipt, row)
    _persist(db, manifest, seeded, receipt, first)
    second = _resolve(db, manifest, seeded, receipt, row)
    assert second is not None
    _bind_event(db, _other_match(db, seeded), 'sr:sport_event:1234567', source='SPORTRADAR')
    with pytest.raises(RuntimeError):
        _persist(db, manifest, seeded, receipt, second)
    assert db.execute(
        'SELECT count(*) FROM oddspapi_event_identity_history WHERE canonical_match_id=%s',
        (seeded['match_id'],)).fetchone()[0] == 1
    assert db.execute(
        "SELECT count(*) FROM match_source_ids WHERE match_id=%s AND source_system='ODDSPAPI'",
        (seeded['match_id'],)).fetchone()[0] == 1


def test_existing_named_event_with_consistent_betradar_owner_remains_usable(db):
    manifest, seeded, receipt, row = _case(db, names_match=True)
    _bind_event(db, seeded['match_id'], 'sr:sport_event:1234567',
                seeded['match_version_id'], source='SPORTRADAR')
    row['externalProviders'] = {'betradarId': '1234567'}
    first = _resolve(db, manifest, seeded, receipt, row)
    _persist(db, manifest, seeded, receipt, first)
    second = _resolve(db, manifest, seeded, receipt, row)
    assert second is not None
    assert _persist(db, manifest, seeded, receipt, second).status == 'EXISTING'
