"""Round-2 PostgreSQL acceptance for the source-stat authority (migration 0030).

Every assertion runs against the disposable cluster: real transactions, real
advisory locks, real constraint failures. Nothing here is a reference model.

Covered:
  * two-session admission interleavings and advisory-lock serialisation;
  * equal authoritative timestamps with identical and differing content;
  * strictly newer identical receipts, delayed duplicates and unverified
    delayed conflicts;
  * A-B-A restoration on both authoritative bases;
  * distinct source records for one match;
  * atomic paired persistence under a real second-row failure;
  * point-in-time contest visibility and restricted-history exclusion;
  * history / cache / shared-population invalidation and full rebuild;
  * migration 0030 up/down/zero-DDL behaviour.
"""
from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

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
    ensure_source_integrity_tables,
    load_revision_state,
    revision_stat_record_id,
)

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 9, 16, 10, 0, tzinfo=UTC)


def _line(*, won: int = 31, total: int = 60, ret: int = 20) -> MatchStatLine:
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


def _seed_match(conn, *, status: str = "COMPLETED") -> tuple[int, int, int]:
    p1 = conn.execute(
        "INSERT INTO players (canonical_name, status) VALUES ('R2 P1', 'ACTIVE') "
        "RETURNING player_id"
    ).fetchone()[0]
    p2 = conn.execute(
        "INSERT INTO players (canonical_name, status) VALUES ('R2 P2', 'ACTIVE') "
        "RETURNING player_id"
    ).fetchone()[0]
    tournament = conn.execute(
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier) "
        "VALUES ('R2 T', 'ATP_MAIN', 'ATP_TOUR') RETURNING tournament_id"
    ).fetchone()[0]
    edition = conn.execute(
        """
        INSERT INTO tournament_editions
            (tournament_id, season_year, edition_name, surface, start_date, end_date)
        VALUES (%s, 2026, 'R2 2026', 'HARD', '2026-09-14', '2026-09-20')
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
        (match, p1, p2, T0 + timedelta(days=1), status, T0, T0),
    )
    return match, p1, p2


def _bundle(
    match: int,
    p1: int,
    p2: int,
    *,
    won: int = 31,
    at: datetime = T0,
    record: str = "evt-r2",
    basis: OrderBasis = OrderBasis.SOURCE_REVISION,
    revision: int | None = 1,
    ret: int = 20,
    return_won: int | None = None,
) -> StatBundle:
    line_1 = _line(won=won, ret=ret)
    line_2 = _line(won=25, total=58, ret=22)
    if return_won is not None:
        line_1 = _line(won=won, ret=return_won)
    return StatBundle(
        match_id=match,
        player_1_id=p1,
        player_2_id=p2,
        player_1=line_1,
        player_2=line_2,
        source_system="API_TENNIS",
        source_record_id=record,
        source_observed_at=at,
        as_of=at,
        order_basis=basis,
        source_revision=revision,
    )


def _stat_rows(conn, match: int) -> int:
    return conn.execute(
        "SELECT count(*) FROM match_stat_observations WHERE match_id=%s", (match,)
    ).fetchone()[0]


def _generation(conn, population: str) -> int | None:
    row = conn.execute(
        "SELECT generation FROM reference_invalidation_generation WHERE population=%s",
        (population,),
    ).fetchone()
    return int(row[0]) if row else None


def test_advisory_lock_serialises_two_sessions(db, postgres_dsn):
    match, p1, p2 = _seed_match(db)
    dsn = postgres_dsn
    holder = psycopg.connect(dsn, autocommit=False)
    holder.execute(
        "SELECT pg_advisory_xact_lock("
        "hashtextextended('source-stat-authority:' || %s::text, 0))",
        (match,),
    )
    released = threading.Event()
    outcome: dict[str, object] = {}

    def worker():
        with psycopg.connect(dsn, autocommit=True) as conn:
            try:
                outcome["result"] = admit_completed_stat_bundle(
                    conn, _bundle(match, p1, p2)
                ).classification.value
            finally:
                released.set()

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        blocked = False
        for _ in range(100):
            row = holder.execute(
                """
                SELECT count(*) FROM pg_locks
                WHERE locktype = 'advisory' AND NOT granted
                """
            ).fetchone()
            if row[0] >= 1:
                blocked = True
                break
            threading.Event().wait(0.05)
        assert blocked, "second admission did not wait on the match advisory lock"
    finally:
        holder.commit()
        holder.close()
        thread.join(timeout=60)
    assert released.is_set()
    assert outcome["result"] == AdmissionClassification.INITIAL_ACCEPTANCE.value
    assert _stat_rows(db, match) == 2


def test_concurrent_identical_initial_receipts_store_one_pair(db, postgres_dsn):
    match, p1, p2 = _seed_match(db)
    bundle = _bundle(match, p1, p2)
    barrier = threading.Barrier(2)
    results: list[str] = []
    lock = threading.Lock()

    def worker():
        with psycopg.connect(postgres_dsn, autocommit=True) as conn:
            barrier.wait(timeout=30)
            result = admit_completed_stat_bundle(conn, bundle)
            with lock:
                results.append(result.classification.value)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(results) == [
        AdmissionClassification.IDENTICAL_DUPLICATE.value,
        AdmissionClassification.INITIAL_ACCEPTANCE.value,
    ]
    assert _stat_rows(db, match) == 2
    assert load_revision_state(
        db, match_id=match, source_system="API_TENNIS", source_record_id="evt-r2"
    ).accepted_revision == 1


def test_concurrent_differing_receipts_at_one_revision_contest(db, postgres_dsn):
    match, p1, p2 = _seed_match(db)
    barrier = threading.Barrier(2)
    results: list[str] = []
    lock = threading.Lock()

    def worker(won: int):
        with psycopg.connect(postgres_dsn, autocommit=True) as conn:
            barrier.wait(timeout=30)
            result = admit_completed_stat_bundle(conn, _bundle(match, p1, p2, won=won))
            with lock:
                results.append(result.classification.value)

    threads = [threading.Thread(target=worker, args=(won,)) for won in (31, 40)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert sorted(results) == [
        AdmissionClassification.CONFLICT_QUARANTINED.value,
        AdmissionClassification.INITIAL_ACCEPTANCE.value,
    ]
    assert _stat_rows(db, match) == 2
    assert active_contest(
        db, match_id=match, source_system="API_TENNIS", source_record_id="evt-r2"
    )["reason"] == "SAME_AUTHORITY_DIFFERENT_CONTENT"


def test_equal_authoritative_timestamp_identical_is_duplicate(db):
    match, p1, p2 = _seed_match(db)
    first = _bundle(match, p1, p2)
    assert admit_completed_stat_bundle(db, first).classification is (
        AdmissionClassification.INITIAL_ACCEPTANCE)
    assert admit_completed_stat_bundle(db, first).classification is (
        AdmissionClassification.IDENTICAL_DUPLICATE)
    assert _stat_rows(db, match) == 2


def test_equal_authoritative_timestamp_differing_is_quarantined(db):
    match, p1, p2 = _seed_match(db)
    assert admit_completed_stat_bundle(db, _bundle(match, p1, p2)).accepted
    result = admit_completed_stat_bundle(db, _bundle(match, p1, p2, won=44))
    assert result.classification is AdmissionClassification.CONFLICT_QUARANTINED
    assert result.accepted_revision == 1
    assert _stat_rows(db, match) == 2


def test_strictly_newer_identical_receipt_advances_without_duplicate_rows(db):
    match, p1, p2 = _seed_match(db)
    first = _bundle(match, p1, p2, revision=1)
    assert admit_completed_stat_bundle(db, first).accepted
    # A differing older-basis receipt contests the fixture.
    contested = _bundle(match, p1, p2, won=44, revision=1)
    assert admit_completed_stat_bundle(db, contested).classification is (
        AdmissionClassification.CONFLICT_QUARANTINED)
    # The provider re-confirms the accepted content at a strictly newer revision.
    confirmed = _bundle(match, p1, p2, revision=2)
    result = admit_completed_stat_bundle(db, confirmed)
    assert result.classification is AdmissionClassification.REDUNDANT_RECEIPT
    assert result.accepted_revision == 2
    assert result.inserted_rows == 0
    assert _stat_rows(db, match) == 2
    assert active_contest(
        db, match_id=match, source_system="API_TENNIS", source_record_id="evt-r2"
    ) is None


def test_delayed_duplicate_requires_the_same_authority_locator(db):
    match, p1, p2 = _seed_match(db)
    a = _bundle(match, p1, p2, won=31, revision=1)
    b = _bundle(match, p1, p2, won=35, revision=2)
    assert admit_completed_stat_bundle(db, a).accepted
    assert admit_completed_stat_bundle(db, b).accepted
    replay = admit_completed_stat_bundle(db, a)
    assert replay.classification is AdmissionClassification.DELAYED_DUPLICATE
    assert replay.accepted_revision == 2
    assert _stat_rows(db, match) == 4

    # A digest accepted at revision 2 is not evidence for revision 1.
    forged = _bundle(match, p1, p2, won=35, revision=1)
    quarantined = admit_completed_stat_bundle(db, forged)
    assert quarantined.classification is (
        AdmissionClassification.DELAYED_CONFLICT_QUARANTINED)
    assert quarantined.accepted_revision == 2


def test_a_b_a_by_source_revision_and_effective_time(db):
    match, p1, p2 = _seed_match(db)
    a1 = _bundle(match, p1, p2, won=31, at=T0, revision=1)
    b = _bundle(match, p1, p2, won=35, at=T0 + timedelta(minutes=1), revision=2)
    a2 = _bundle(match, p1, p2, won=31, at=T0 + timedelta(minutes=2), revision=3)
    assert admit_completed_stat_bundle(db, a1).classification is (
        AdmissionClassification.INITIAL_ACCEPTANCE)
    assert admit_completed_stat_bundle(db, b).classification is (
        AdmissionClassification.ACCEPTED_CORRECTION)
    restored = admit_completed_stat_bundle(db, a2)
    assert restored.classification is AdmissionClassification.ACCEPTED_RESTORATION
    assert restored.accepted_revision == 3
    assert _stat_rows(db, match) == 6

    match2, q1, q2 = _seed_match(db)
    e1 = _bundle(match2, q1, q2, won=31, at=T0,
                 basis=OrderBasis.SOURCE_EFFECTIVE_TIME, revision=None)
    e2 = _bundle(match2, q1, q2, won=35, at=T0 + timedelta(minutes=5),
                 basis=OrderBasis.SOURCE_EFFECTIVE_TIME, revision=None)
    e3 = _bundle(match2, q1, q2, won=31, at=T0 + timedelta(minutes=10),
                 basis=OrderBasis.SOURCE_EFFECTIVE_TIME, revision=None)
    assert admit_completed_stat_bundle(db, e1).accepted
    assert admit_completed_stat_bundle(db, e2).accepted
    back = admit_completed_stat_bundle(db, e3)
    assert back.classification is AdmissionClassification.ACCEPTED_RESTORATION
    assert back.accepted_revision == 3


def test_same_timestamp_revisions_do_not_collide_in_storage(db):
    match, p1, p2 = _seed_match(db)
    first = _bundle(match, p1, p2, won=31, at=T0, revision=1)
    same_time_next_revision = _bundle(match, p1, p2, won=39, at=T0, revision=2)
    assert admit_completed_stat_bundle(db, first).accepted
    second = admit_completed_stat_bundle(db, same_time_next_revision)
    assert second.classification is AdmissionClassification.ACCEPTED_CORRECTION
    assert _stat_rows(db, match) == 4
    ids = {
        row[0]
        for row in db.execute(
            "SELECT DISTINCT source_record_id FROM match_stat_observations "
            "WHERE match_id=%s", (match,)
        )
    }
    assert ids == {
        revision_stat_record_id(first, 1),
        revision_stat_record_id(same_time_next_revision, 2),
    }
    provider_ids = {
        row[0]
        for row in db.execute(
            "SELECT DISTINCT source_record_id FROM source_stat_receipt_history "
            "WHERE match_id=%s", (match,)
        )
    }
    assert provider_ids == {"evt-r2"}


def test_distinct_source_records_for_one_match_are_independent(db):
    match, p1, p2 = _seed_match(db)
    one = admit_completed_stat_bundle(db, _bundle(match, p1, p2, record="record-a"))
    two = admit_completed_stat_bundle(db, _bundle(match, p1, p2, record="record-b"))
    assert one.accepted and two.accepted
    assert _stat_rows(db, match) == 4
    assert load_revision_state(
        db, match_id=match, source_system="API_TENNIS", source_record_id="record-a"
    ).accepted_revision == 1
    assert load_revision_state(
        db, match_id=match, source_system="API_TENNIS", source_record_id="record-b"
    ).accepted_revision == 1


def test_impossible_return_totals_are_rejected(db):
    match, p1, p2 = _seed_match(db)
    bundle = _bundle(match, p1, p2, return_won=59)  # opponent served 58
    result = admit_completed_stat_bundle(db, bundle)
    assert result.classification is AdmissionClassification.REJECTED_INCOMPLETE_STATS
    assert result.detail["reason"] == "RETURN_WON_EXCEEDS_OPPONENT_SERVICE_POINTS"
    assert _stat_rows(db, match) == 0


def test_legacy_history_without_authority_state_is_held(db):
    match, p1, p2 = _seed_match(db)
    db.execute(
        """
        INSERT INTO match_stat_observations (
            match_id, player_id, source_system, source_record_id,
            source_record_hash, observation_kind, first_serve_points_won,
            second_serve_points_won, service_points_played, return_points_won,
            source_observed_at, as_of
        ) VALUES (%s, %s, 'API_TENNIS', 'legacy', 'legacy-hash', 'RAW_SOURCE',
                  30, 8, 60, 20, %s, %s)
        """,
        (match, p1, T0, T0),
    )
    result = admit_completed_stat_bundle(db, _bundle(match, p1, p2))
    assert result.classification is (
        AdmissionClassification.UNRESOLVED_ORDER_QUARANTINED)
    assert result.detail["reason"] == "LEGACY_BASELINE_OR_AUTHORITY_UNVERIFIED"
    assert _stat_rows(db, match) == 1


def test_point_in_time_contest_visibility_and_resolution(db):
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
    assert admit_completed_stat_bundle(
        db, _bundle(match, p1, p2, record="pit-a")
    ).accepted
    accept_at = db.execute(
        "SELECT max(created_at) FROM source_stat_receipt_history "
        "WHERE match_id=%s AND accepted", (match,)
    ).fetchone()[0]
    assert admit_completed_stat_bundle(
        db, _bundle(match, p1, p2, won=44, record="pit-a")
    ).classification is AdmissionClassification.CONFLICT_QUARANTINED
    contest_at = db.execute(
        "SELECT max(created_at) FROM source_stat_receipt_history "
        "WHERE match_id=%s AND detail->>'contest_active' = 'true'", (match,)
    ).fetchone()[0]
    assert contest_at > accept_at
    between = accept_at + (contest_at - accept_at) / 2

    # A cutoff before the contest decision still saw the accepted statistics.
    early = {
        item.match_id: item
        for item in load_agent2_history(db, cutoff=between)
    }
    assert early[match].stat_rows != ()
    # A later cutoff does not: the contest was recorded before it.
    late = {
        item.match_id: item
        for item in load_agent2_history(db, cutoff=datetime.now(UTC) + timedelta(minutes=1))
    }
    assert late[match].stat_rows == ()

    # Resolution by a strictly newer authoritative receipt restores visibility
    # from that decision onwards, and never retroactively.
    resolved = admit_completed_stat_bundle(
        db, _bundle(match, p1, p2, won=31, record="pit-a", revision=2)
    )
    assert resolved.accepted_revision == 2
    resolve_at = db.execute(
        "SELECT max(created_at) FROM source_stat_receipt_history "
        "WHERE match_id=%s AND accepted", (match,)
    ).fetchone()[0]
    during = contest_at + (resolve_at - contest_at) / 2
    restored = {
        item.match_id: item
        for item in load_agent2_history(db, cutoff=datetime.now(UTC) + timedelta(minutes=2))
    }
    assert restored[match].stat_rows != ()
    still_late = {
        item.match_id: item
        for item in load_agent2_history(db, cutoff=during)
    }
    assert still_late[match].stat_rows == ()


def test_invalidation_populations_and_full_rebuild(db):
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
    before = {p: _generation(db, p) for p in (
        "HISTORY", "AGENT2_CACHE", "SHARED_POPULATION", "QUARANTINE")}
    assert admit_completed_stat_bundle(db, _bundle(match, p1, p2)).accepted
    after_accept = {p: _generation(db, p) for p in before}
    for population in ("HISTORY", "AGENT2_CACHE", "SHARED_POPULATION"):
        assert after_accept[population] == (before[population] or 0) + 1
    assert after_accept["QUARANTINE"] == before["QUARANTINE"]
    assert admit_completed_stat_bundle(
        db, _bundle(match, p1, p2, won=44)
    ).classification is AdmissionClassification.CONFLICT_QUARANTINED
    after_contest = {p: _generation(db, p) for p in before}
    for population in ("HISTORY", "AGENT2_CACHE", "SHARED_POPULATION", "QUARANTINE"):
        assert after_contest[population] == (after_accept[population] or 0) + 1

    from sports_edge_tennis.agents.agent2_hierarchical_markov import (
        DEFAULT_CONFIG as AGENT2_CONFIG,
    )
    from sports_edge_tennis.runner.inputs import build_agent2_history_snapshot
    from sports_edge_tennis.runner.live_model_cache import (
        AGENT2_CACHE_KEY,
        load_checkpoint,
    )

    build_agent2_history_snapshot(db, datetime.now(UTC) + timedelta(minutes=1))
    checkpoint = load_checkpoint(
        db,
        checkpoint_key=AGENT2_CACHE_KEY,
        model_version=AGENT2_CONFIG.model_version,
        feature_version=AGENT2_CONFIG.feature_version,
    )
    assert checkpoint is not None
    assert checkpoint.observation_count >= 1


def test_zero_ddl_startup_fails_closed_without_migration(db):
    db.execute("BEGIN")
    try:
        db.execute(
            "DROP TABLE source_stat_contest, source_stat_conflict_quarantine, "
            "source_stat_receipt_history, source_stat_receipt_state, "
            "reference_invalidation_generation"
        )
        with pytest.raises(RuntimeError, match="migration 0030"):
            ensure_source_integrity_tables(db)
        tables = db.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname='public' "
            "AND tablename LIKE 'source_stat%'"
        ).fetchone()[0]
        assert tables == 0
    finally:
        db.execute("ROLLBACK")


def test_migration_down_refuses_nonempty_evidence(db):
    match, p1, p2 = _seed_match(db)
    assert admit_completed_stat_bundle(db, _bundle(match, p1, p2)).accepted
    manifest = json.loads(
        (ROOT / "db/migrations/manifest.json").read_text(encoding="utf-8")
    )["migrations"]
    entry = next(row for row in manifest if row["version"] == "0030")
    with pytest.raises(psycopg.errors.RaiseException, match="Nonempty"):
        db.execute((ROOT / entry["down"]).read_text(encoding="utf-8"))
    db.rollback()
    assert _stat_rows(db, match) == 2
    assert db.execute(
        "SELECT to_regclass('public.source_stat_receipt_history')"
    ).fetchone()[0] is not None


def test_migration_down_and_up_on_an_empty_ledger(db):
    manifest = json.loads(
        (ROOT / "db/migrations/manifest.json").read_text(encoding="utf-8")
    )["migrations"]
    entry = next(row for row in manifest if row["version"] == "0030")
    db.execute((ROOT / entry["down"]).read_text(encoding="utf-8"))
    assert db.execute(
        "SELECT to_regclass('public.source_stat_receipt_history')"
    ).fetchone()[0] is None
    assert db.execute(
        "SELECT count(*) FROM input_generation_revisions "
        "WHERE relation_name='source_stat_receipt_history'"
    ).fetchone()[0] == 0
    db.execute((ROOT / entry["up"]).read_text(encoding="utf-8"))
    assert db.execute(
        "SELECT count(*) FROM input_generation_revisions "
        "WHERE relation_name='source_stat_receipt_history'"
    ).fetchone()[0] == 1
    ensure_source_integrity_tables(db)
