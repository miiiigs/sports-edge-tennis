"""Real PostgreSQL regressions for authoritative stat-receipt ordering.

These tests run against the disposable cluster supplied by ``TEST_POSTGRES_DSN``.
They are not synthetic reference-model checks: every assertion reads the rows
the writer actually committed.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from sports_edge_tennis.data.agent2_history import load_agent2_history
from sports_edge_tennis.data.contracts import MatchStatLine
from sports_edge_tennis.data.source_revision_authority import (
    AdmissionClassification,
    OrderBasis,
    StatBundle,
    active_contest,
    admit_completed_stat_bundle,
    bundle_digest,
    ensure_source_integrity_tables,
    load_revision_state,
)
from sports_edge_tennis.live import api_tennis_match_stats as stats_module
from sports_edge_tennis.live.history_refresh import refresh_history_chunk
from tests.test_api_tennis_history_refresh import _fetch_at

T0 = datetime(2026, 9, 16, 10, 0, tzinfo=UTC)


def _line(won: int = 31, total: int = 60, ret: int = 20) -> MatchStatLine:
    return MatchStatLine(
        first_serves_in=None,
        first_serve_points_won=won,
        second_serve_points_won=8,
        service_points_played=total,
        return_points_won=ret,
        aces=5,
        double_faults=2,
        break_points_saved=3,
        break_points_faced=4,
    )


def _seed_match(
    conn: psycopg.Connection,
    *,
    status: str = "COMPLETED",
    p1: int | None = None,
    p2: int | None = None,
) -> tuple[int, int, int]:
    player_1 = p1 or conn.execute(
        "INSERT INTO players (canonical_name, status) VALUES ('P1', 'ACTIVE') "
        "RETURNING player_id"
    ).fetchone()[0]
    player_2 = p2 or conn.execute(
        "INSERT INTO players (canonical_name, status) VALUES ('P2', 'ACTIVE') "
        "RETURNING player_id"
    ).fetchone()[0]
    tournament = conn.execute(
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier) "
        "VALUES ('T', 'ATP_MAIN', 'ATP_TOUR') RETURNING tournament_id"
    ).fetchone()[0]
    edition = conn.execute(
        """
        INSERT INTO tournament_editions
            (tournament_id, season_year, edition_name, surface, start_date, end_date)
        VALUES (%s, 2026, 'T 2026', 'HARD', '2026-09-14', '2026-09-20')
        RETURNING tournament_edition_id
        """,
        (tournament,),
    ).fetchone()[0]
    match = conn.execute(
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition,),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO match_versions (
            match_id, player_1_id, player_2_id, match_start_at, tour_scope,
            competition_tier, surface, round_code, best_of_sets, qualifying_flag,
            match_status, source_observed_at, as_of)
        VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_TOUR', 'HARD', 'R32', 3, FALSE,
                %s, %s, %s)
        """,
        (match, player_1, player_2, T0 + timedelta(days=1), status, T0, T0),
    )
    return match, player_1, player_2


def _bundle(
    match: int,
    p1: int,
    p2: int,
    *,
    won: int = 31,
    at: datetime = T0,
    record: str = "evt-1",
    order_basis: OrderBasis = OrderBasis.SOURCE_EFFECTIVE_TIME,
    source_revision: int | None = None,
) -> StatBundle:
    return StatBundle(
        match_id=match,
        player_1_id=p1,
        player_2_id=p2,
        player_1=_line(won=won, ret=20),
        player_2=_line(won=25, total=58, ret=22),
        source_system="API_TENNIS",
        source_record_id=record,
        source_observed_at=at,
        as_of=at,
        order_basis=order_basis,
        source_revision=source_revision,
    )


def _generation(conn: psycopg.Connection, population: str) -> int | None:
    row = conn.execute(
        "SELECT generation FROM reference_invalidation_generation WHERE population=%s",
        (population,),
    ).fetchone()
    return int(row[0]) if row else None


def _stat_rows(conn: psycopg.Connection, match: int) -> int:
    return conn.execute(
        "SELECT count(*) FROM match_stat_observations WHERE match_id=%s", (match,)
    ).fetchone()[0]


def test_authoritative_ordering_ignores_a_reordered_older_receipt(db):
    match, p1, p2 = _seed_match(db)
    first = _bundle(match, p1, p2, won=31, at=T0)
    correction = _bundle(match, p1, p2, won=33, at=T0 + timedelta(minutes=5))
    assert admit_completed_stat_bundle(db, first).classification is (
        AdmissionClassification.INITIAL_ACCEPTANCE)
    accepted = admit_completed_stat_bundle(db, correction)
    assert accepted.classification is AdmissionClassification.ACCEPTED_CORRECTION
    assert accepted.accepted_revision == 2
    before = _generation(db, "SHARED_POPULATION")

    replay = admit_completed_stat_bundle(db, first)
    assert replay.classification is AdmissionClassification.DELAYED_DUPLICATE
    assert replay.accepted_revision == 2
    assert _generation(db, "SHARED_POPULATION") == before
    state = load_revision_state(
        db, match_id=match, source_system="API_TENNIS", source_record_id="evt-1")
    assert state.bundle_digest == bundle_digest(correction)
    assert _stat_rows(db, match) == 4


def test_a_b_a_restoration_is_a_new_authoritative_revision(db):
    match, p1, p2 = _seed_match(db)
    a = _bundle(match, p1, p2, won=31, at=T0)
    b = _bundle(match, p1, p2, won=35, at=T0 + timedelta(minutes=5))
    restored = _bundle(match, p1, p2, won=31, at=T0 + timedelta(minutes=10))
    assert admit_completed_stat_bundle(db, a).classification is (
        AdmissionClassification.INITIAL_ACCEPTANCE)
    assert admit_completed_stat_bundle(db, b).classification is (
        AdmissionClassification.ACCEPTED_CORRECTION)
    result = admit_completed_stat_bundle(db, restored)
    assert result.classification is AdmissionClassification.ACCEPTED_RESTORATION
    assert result.accepted_revision == 3
    state = load_revision_state(
        db, match_id=match, source_system="API_TENNIS", source_record_id="evt-1")
    assert state.bundle_digest == bundle_digest(a)
    assert _stat_rows(db, match) == 6
    assert _generation(db, "HISTORY") == 3


def test_same_receipt_with_different_content_is_quarantined(db):
    match, p1, p2 = _seed_match(db)
    accepted = _bundle(match, p1, p2, won=31, at=T0)
    conflicting = _bundle(match, p1, p2, won=40, at=T0)
    admit_completed_stat_bundle(db, accepted)
    result = admit_completed_stat_bundle(db, conflicting)
    assert result.classification is AdmissionClassification.CONFLICT_QUARANTINED
    assert result.quarantine_id is not None
    assert _stat_rows(db, match) == 2
    assert db.execute(
        "SELECT count(*) FROM source_stat_conflict_quarantine WHERE match_id=%s",
        (match,),
    ).fetchone()[0] == 1
    state = load_revision_state(
        db, match_id=match, source_system="API_TENNIS", source_record_id="evt-1")
    assert state.bundle_digest == bundle_digest(accepted)


def test_only_completed_matches_with_complete_stats_are_admitted(db):
    match, p1, p2 = _seed_match(db, status="SCHEDULED")
    result = admit_completed_stat_bundle(db, _bundle(match, p1, p2))
    assert result.classification is AdmissionClassification.REJECTED_NOT_COMPLETED
    assert _stat_rows(db, match) == 0

    match2, q1, q2 = _seed_match(db)
    incomplete = StatBundle(
        match_id=match2, player_1_id=q1, player_2_id=q2,
        player_1=_line(ret=None), player_2=_line(won=25, total=58, ret=22),
        source_system="API_TENNIS", source_record_id="evt-2",
        source_observed_at=T0, as_of=T0,
    )
    result = admit_completed_stat_bundle(db, incomplete)
    assert result.classification is AdmissionClassification.REJECTED_INCOMPLETE_STATS
    assert _stat_rows(db, match2) == 0


def test_ordered_player_identity_must_match_the_version(db):
    match, p1, p2 = _seed_match(db)
    swapped = _bundle(match, p2, p1)
    result = admit_completed_stat_bundle(db, swapped)
    assert result.classification is AdmissionClassification.REJECTED_IDENTITY_ORDER
    assert _stat_rows(db, match) == 0


def test_both_players_roll_back_when_the_second_write_fails(db, monkeypatch):
    match, p1, p2 = _seed_match(db)
    original = stats_module.admit_completed_stat_bundle  # keep import exercised
    assert original is not None

    # A real database failure on the second row: the pair, the revision state
    # and the invalidation generations must all roll back together.
    db.execute(
        """
        CREATE FUNCTION test_fail_second_stat() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.player_id = TG_ARGV[0]::bigint THEN
                RAISE EXCEPTION 'synthetic second-write failure';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    db.execute(
        f"""
        CREATE TRIGGER test_fail_second_stat_trigger
        BEFORE INSERT ON match_stat_observations
        FOR EACH ROW EXECUTE FUNCTION test_fail_second_stat('{p2}')
        """
    )
    with pytest.raises(psycopg.errors.RaiseException, match="second-write"):
        admit_completed_stat_bundle(db, _bundle(match, p1, p2))
    assert _stat_rows(db, match) == 0
    assert load_revision_state(
        db, match_id=match, source_system="API_TENNIS", source_record_id="evt-1"
    ) is None
    assert _generation(db, "SHARED_POPULATION") is None
    assert db.execute(
        "SELECT count(*) FROM source_stat_receipt_history"
    ).fetchone()[0] == 0
    db.execute("DROP TRIGGER test_fail_second_stat_trigger ON match_stat_observations")
    db.execute("DROP FUNCTION test_fail_second_stat()")


def test_restart_and_identical_replay_are_consistent(db, postgres_dsn):
    match, p1, p2 = _seed_match(db)
    first = _bundle(match, p1, p2, won=31, at=T0)
    admit_completed_stat_bundle(db, first)

    with psycopg.connect(postgres_dsn, autocommit=True) as restarted:
        ensure_source_integrity_tables(restarted)
        replay = admit_completed_stat_bundle(restarted, first)
        assert replay.classification is AdmissionClassification.IDENTICAL_DUPLICATE
        correction = _bundle(match, p1, p2, won=37, at=T0 + timedelta(minutes=5))
        accepted = admit_completed_stat_bundle(restarted, correction)
        assert accepted.accepted_revision == 2

    with psycopg.connect(postgres_dsn, autocommit=True) as third:
        ensure_source_integrity_tables(third)
        delayed = admit_completed_stat_bundle(third, first)
        assert delayed.classification is AdmissionClassification.DELAYED_DUPLICATE
        assert delayed.accepted_revision == 2
        state = load_revision_state(
            third, match_id=match, source_system="API_TENNIS",
            source_record_id="evt-1")
        assert state.bundle_digest == bundle_digest(correction)


def test_local_receipt_basis_cannot_be_upgraded_implicitly(db):
    match, p1, p2 = _seed_match(db)
    first = _bundle(match, p1, p2, won=31, at=T0,
                    order_basis=OrderBasis.LOCAL_RECEIPT)
    delayed_old = _bundle(match, p1, p2, won=40, at=T0 + timedelta(minutes=5),
                          order_basis=OrderBasis.LOCAL_RECEIPT)
    assert admit_completed_stat_bundle(db, first).classification is (
        AdmissionClassification.INITIAL_ACCEPTANCE)
    result = admit_completed_stat_bundle(db, delayed_old)
    assert result.classification is (
        AdmissionClassification.UNRESOLVED_ORDER_QUARANTINED)
    assert _stat_rows(db, match) == 2
    contest = active_contest(
        db, match_id=match, source_system="API_TENNIS",
        source_record_id="evt-1")
    assert contest["reason"] == "SOURCE_ORDER_UNKNOWN_OR_INCOMPARABLE"

    # A source revision is a different authority basis. It must not silently
    # replace a locally accepted pair: that requires an explicitly approved
    # baseline/bootstrap procedure, which is not implemented here.
    authoritative = _bundle(
        match, p1, p2, won=40, at=T0 + timedelta(minutes=6),
        order_basis=OrderBasis.SOURCE_REVISION, source_revision=2)
    unresolved = admit_completed_stat_bundle(db, authoritative)
    assert unresolved.classification is (
        AdmissionClassification.UNRESOLVED_ORDER_QUARANTINED)
    assert _stat_rows(db, match) == 2
    assert active_contest(
        db, match_id=match, source_system="API_TENNIS",
        source_record_id="evt-1")["reason"] == "SOURCE_ORDER_UNKNOWN_OR_INCOMPARABLE"


def test_source_revision_basis_requires_an_actual_revision(db):
    match, p1, p2 = _seed_match(db)
    first = _bundle(match, p1, p2, won=31, at=T0,
                    order_basis=OrderBasis.SOURCE_REVISION, source_revision=1)
    missing = _bundle(match, p1, p2, won=33, at=T0 + timedelta(minutes=5),
                      order_basis=OrderBasis.SOURCE_REVISION,
                      source_revision=None)
    admit_completed_stat_bundle(db, first)
    result = admit_completed_stat_bundle(db, missing)
    assert result.classification is (
        AdmissionClassification.UNRESOLVED_ORDER_QUARANTINED)


def test_source_revision_a_b_a_is_authoritative(db):
    match, p1, p2 = _seed_match(db)
    a1 = _bundle(match, p1, p2, won=31, at=T0,
                 order_basis=OrderBasis.SOURCE_REVISION, source_revision=1)
    b = _bundle(match, p1, p2, won=35, at=T0 + timedelta(minutes=1),
                order_basis=OrderBasis.SOURCE_REVISION, source_revision=2)
    a2 = _bundle(match, p1, p2, won=31, at=T0 + timedelta(minutes=2),
                 order_basis=OrderBasis.SOURCE_REVISION, source_revision=3)
    assert admit_completed_stat_bundle(db, a1).accepted
    assert admit_completed_stat_bundle(db, b).accepted
    restored = admit_completed_stat_bundle(db, a2)
    assert restored.classification is AdmissionClassification.ACCEPTED_RESTORATION
    assert restored.accepted_revision == 3


def test_contested_statistics_are_excluded_from_agent2_history(db):
    match, p1, p2 = _seed_match(db)
    now = datetime.now(UTC)
    db.execute(
        """
        INSERT INTO match_result_observations (
            match_id, outcome_status, winner_side, source_observed_at, as_of
        ) VALUES (%s, 'COMPLETED', 1, %s, %s)
        """,
        (match, now, now),
    )
    accepted = _bundle(match, p1, p2, won=31, at=T0 + timedelta(hours=2))
    assert admit_completed_stat_bundle(db, accepted).accepted
    contested = _bundle(
        match, p1, p2, won=40, at=T0 + timedelta(hours=3),
        order_basis=OrderBasis.LOCAL_RECEIPT)
    assert admit_completed_stat_bundle(db, contested).classification is (
        AdmissionClassification.UNRESOLVED_ORDER_QUARANTINED)

    # Knowledge time is the actual recording clock: a cutoff after the contest
    # hides the contested fixture's statistics.
    history = load_agent2_history(db, cutoff=datetime.now(UTC) + timedelta(minutes=1))
    observation = next(item for item in history if item.match_id == match)
    assert observation.stat_rows == ()


def test_api_tennis_local_clock_correction_is_contested_not_authorized(db):
    from tests.test_api_tennis_match_stats import _complete_stats, _fixture

    original = _fixture(statistics=_complete_stats())
    revised_stats = _complete_stats()
    revised_stats[2] = {
        **revised_stats[2], "stat_won": 38, "stat_value": "79%",
    }
    revised = _fixture(statistics=revised_stats)

    def run(rows, hour):
        return refresh_history_chunk(
            db,
            api_key="unused",
            start_date=date(2026, 9, 16),
            end_date=date(2026, 9, 16),
            fetch_window=_fetch_at(T0 + timedelta(hours=hour), rows),
        )

    run([original], 3)
    assert db.execute(
        "SELECT count(*) FROM match_stat_observations"
    ).fetchone()[0] == 2
    run([original], 4)
    assert db.execute(
        "SELECT count(*) FROM match_stat_observations"
    ).fetchone()[0] == 2
    run([revised], 5)
    # The API-Tennis receipt carries only the local receive clock. Differing
    # later content is not proof that the source changed, so it must not replace
    # the accepted pair.
    assert db.execute(
        "SELECT count(*) FROM match_stat_observations"
    ).fetchone()[0] == 2
    contest = db.execute(
        """
        SELECT active, reason FROM source_stat_contest
        WHERE match_id = (SELECT min(match_id) FROM matches)
        """
    ).fetchone()
    assert contest == (True, "SOURCE_ORDER_UNKNOWN_OR_INCOMPARABLE")
    latest = db.execute(
        """
        SELECT first_serve_points_won FROM match_stat_observations
        WHERE player_id = (SELECT min(player_id) FROM players)
        ORDER BY as_of DESC, match_stat_observation_id DESC LIMIT 1
        """
    ).fetchone()[0]
    assert latest == 31
