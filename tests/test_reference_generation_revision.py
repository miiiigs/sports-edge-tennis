"""Acceptance for the revision-counter input generation guard (migration 0029).

The full-relation guard in ``reference_generation_guard`` is the correctness
oracle. Every test that can be expressed for both guards asserts that they reach
the same admit/reject decision, and the remaining tests assert the properties the
oracle cannot provide cheaply: row-level locking, no rebuild, and bounded cost.
"""
from __future__ import annotations

from datetime import timedelta
from statistics import mean
from time import perf_counter

import psycopg
import pytest

from sports_edge_tennis.validation import reference_generation_guard as oracle
from sports_edge_tennis.validation import reference_generation_revision as revision
from tests.abstention_helpers import insert_match, insert_player, utc

EPOCH = "synthetic-epoch-1"


def _capture_both(db):
    return (
        oracle.capture_reference_generation(db, recovery_epoch=EPOCH),
        revision.capture_reference_generation(db, recovery_epoch=EPOCH),
    )


MODULES = (oracle, revision)


def _assert_both_accept(db, tokens):
    for module, token in zip(MODULES, tokens):
        with module.guarded_reference_write(db, token, recovery_epoch=EPOCH):
            pass


def _assert_both_reject(db, tokens):
    for module, token in zip(MODULES, tokens):
        with pytest.raises(oracle.InputGenerationChanged):
            with module.guarded_reference_write(db, token, recovery_epoch=EPOCH):
                pass


def test_registered_relations_match_the_guard_expectation(db):
    registered = {
        row[0]
        for row in db.execute(
            "SELECT relation_name FROM input_generation_revisions"
        )
    }
    assert registered == set(oracle.REFERENCE_RELATIONS)


def test_every_registered_relation_has_a_statement_trigger(db):
    rows = db.execute(
        """
        SELECT c.relname, t.tgname
        FROM pg_trigger t
        JOIN pg_class c ON c.oid = t.tgrelid
        WHERE NOT t.tgisinternal
          AND t.tgname LIKE 'trg\\_%\\_input\\_generation'
        """
    ).fetchall()
    triggered = {name for name, _ in rows}
    assert triggered == set(oracle.REFERENCE_RELATIONS)


def test_capture_without_mutation_is_accepted_by_both_guards(db):
    insert_match(db)
    tokens = _capture_both(db)
    _assert_both_accept(db, tokens)


def test_capture_is_deterministic_and_read_only(db):
    insert_match(db)
    first = revision.capture_reference_generation(db, recovery_epoch=EPOCH)
    second = revision.capture_reference_generation(db, recovery_epoch=EPOCH)
    assert first == second
    assert first.digest == second.digest
    assert first.recovery_epoch == EPOCH


def _mutation_insert_player(conn):
    insert_player(conn, "Late Entry")


def _mutation_rename_player(conn):
    player_id = insert_player(conn, "Before Rename")
    conn.execute(
        "UPDATE players SET canonical_name = 'After Rename' WHERE player_id = %s",
        (player_id,),
    )


def _mutation_insert_match(conn):
    insert_match(conn)


def _mutation_truncate_stat_observations(conn):
    conn.execute("TRUNCATE TABLE match_stat_observations CASCADE")


def _seed_statistics(conn) -> None:
    match_id = insert_match(conn)
    player_id = conn.execute("SELECT player_id FROM players LIMIT 1").fetchone()[0]
    conn.execute(
        """
        INSERT INTO match_stat_observations (
            match_id, player_id, source_system, source_record_id,
            observation_kind, source_observed_at, as_of)
        VALUES (%s, %s, 'SYNTHETIC', 'seed-stat', 'RAW_SOURCE', %s, %s)
        """,
        (match_id, player_id, utc(hour=8), utc(hour=9)),
    )


def _mutation_insert_ingest_run(conn):
    conn.execute(
        """
        INSERT INTO ingest_runs (source_system, source_dataset, started_at, status)
        VALUES ('SYNTHETIC', 'synthetic-dataset', %s, 'RUNNING')
        """,
        (utc(hour=8),),
    )


@pytest.mark.parametrize(
    "mutate",
    [
        _mutation_insert_player,
        _mutation_rename_player,
        _mutation_insert_match,
        _mutation_insert_ingest_run,
    ],
    ids=[
        "insert-player",
        "update-player",
        "insert-match",
        "insert-ingest-run",
    ],
)
def test_any_guarded_mutation_invalidates_both_guards(db, mutate):
    insert_match(db)
    tokens = _capture_both(db)
    mutate(db)
    _assert_both_reject(db, tokens)

    # A fresh capture is admitted again: rejection is per-generation, not sticky.
    _assert_both_accept(db, _capture_both(db))


def test_truncate_of_a_populated_relation_invalidates_both_guards(db):
    _seed_statistics(db)
    tokens = _capture_both(db)
    db.execute("TRUNCATE TABLE match_stat_observations CASCADE")
    _assert_both_reject(db, tokens)


def test_bulk_mutation_between_capture_and_write_is_rejected(db):
    match_id = insert_match(db)
    player_id = db.execute("SELECT player_id FROM players LIMIT 1").fetchone()[0]
    tokens = _capture_both(db)
    db.execute(
        """
        INSERT INTO match_stat_observations (
            match_id, player_id, source_system, source_record_id,
            observation_kind, source_observed_at, as_of)
        SELECT %s, %s, 'SYNTHETIC', 'bulk-' || g, 'RAW_SOURCE', %s, %s
        FROM generate_series(1, 500) AS g
        """,
        (match_id, player_id, utc(hour=8), utc(hour=8)),
    )
    _assert_both_reject(db, tokens)


def test_concurrent_worker_cannot_commit_between_verify_and_write(
    db, postgres_dsn
):
    player_id = insert_player(db, "Contended Player")
    tokens = _capture_both(db)
    with revision.guarded_reference_write(
        db, tokens[1], recovery_epoch=EPOCH
    ):
        with psycopg.connect(postgres_dsn, autocommit=True) as worker:
            worker.execute("SET lock_timeout = '200ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                worker.execute(
                    "UPDATE players SET canonical_name = 'Concurrent Writer' "
                    "WHERE player_id = %s",
                    (player_id,),
                )
    # Nothing was committed, so the token is still valid.
    _assert_both_accept(db, tokens)

    # Once the blocked mutation actually commits, the stale token is refused.
    with psycopg.connect(postgres_dsn, autocommit=True) as worker:
        worker.execute(
            "UPDATE players SET canonical_name = 'Concurrent Writer' "
            "WHERE player_id = %s",
            (player_id,),
        )
    _assert_both_reject(db, tokens)


def test_guard_holds_no_lock_on_the_data_relations(db, postgres_dsn):
    insert_match(db)
    tokens = _capture_both(db)
    with revision.guarded_reference_write(db, tokens[1], recovery_epoch=EPOCH):
        backend_pid = db.execute("SELECT pg_backend_pid()").fetchone()[0]
        with psycopg.connect(postgres_dsn, autocommit=True) as observer:
            locked = {
                row[0]
                for row in observer.execute(
                    """
                    SELECT c.relname
                    FROM pg_locks l
                    JOIN pg_class c ON c.oid = l.relation
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE l.pid = %s AND l.locktype = 'relation'
                      AND n.nspname = 'public'
                      AND l.mode IN ('RowShareLock', 'ShareLock',
                                     'ShareRowExclusiveLock', 'ExclusiveLock',
                                     'AccessExclusiveLock')
                    """,
                    (backend_pid,),
                )
            }
    assert "input_generation_revisions" in locked
    assert locked.isdisjoint(set(oracle.REFERENCE_RELATIONS))


def test_recovery_epoch_must_match(db):
    tokens = _capture_both(db)
    with pytest.raises(oracle.InputGenerationChanged, match="recovery epoch changed"):
        with revision.guarded_reference_write(
            db, tokens[1], recovery_epoch="a-different-epoch"
        ):
            pass
    with pytest.raises(oracle.InputGenerationChanged, match="external recovery epoch"):
        revision.capture_reference_generation(db, recovery_epoch="   ")


def test_capture_requires_an_idle_autocommit_connection(db, postgres_dsn):
    with psycopg.connect(postgres_dsn) as manual:
        manual.execute("SELECT 1")
        with pytest.raises(oracle.InputGenerationChanged, match="idle autocommit"):
            revision.capture_reference_generation(manual, recovery_epoch=EPOCH)


def test_unregistered_relation_fails_closed(db):
    db.execute(
        "DELETE FROM input_generation_revisions WHERE relation_name = 'players'"
    )
    with pytest.raises(oracle.InputGenerationChanged, match="differ from the guard"):
        revision.capture_reference_generation(db, recovery_epoch=EPOCH)
    db.execute(
        "INSERT INTO input_generation_revisions (relation_name) VALUES ('players')"
    )


def test_undeclared_mutation_relation_raises_instead_of_passing(db):
    # A registered relation that is removed from the table must not accept
    # writes either: the trigger raises instead of bumping nothing.
    db.execute(
        "DELETE FROM input_generation_revisions WHERE relation_name = 'players'"
    )
    with pytest.raises(psycopg.errors.RaiseException, match="not registered"):
        insert_player(db, "Unregistered Relation")
    db.execute(
        "INSERT INTO input_generation_revisions (relation_name) VALUES ('players')"
    )


def test_revision_guard_is_cheaper_than_the_full_relation_oracle(db):
    """Measured cost, not a microbenchmark of the harness.

    A 20k-row statistic relation is the realistic worst case for the oracle: it
    hashes every row at capture and again at write. The revision guard reads 21
    narrow counter rows. The bound is deliberately loose so the test measures a
    mechanism, not a machine.
    """
    match_id = insert_match(db)
    player_id = db.execute("SELECT player_id FROM players LIMIT 1").fetchone()[0]
    db.execute(
        """
        INSERT INTO match_stat_observations (
            match_id, player_id, source_system, source_record_id,
            observation_kind, source_observed_at, as_of)
        SELECT %s, %s, 'SYNTHETIC', 'bench-' || g, 'RAW_SOURCE', %s, %s
        FROM generate_series(1, 20000) AS g
        """,
        (match_id, player_id, utc(hour=8), utc(hour=8)),
    )

    def measure(module, repeats=5):
        capture_ms = []
        guard_ms = []
        for _ in range(repeats):
            started = perf_counter()
            token = module.capture_reference_generation(db, recovery_epoch=EPOCH)
            capture_ms.append((perf_counter() - started) * 1000)
            started = perf_counter()
            with module.guarded_reference_write(db, token, recovery_epoch=EPOCH):
                pass
            guard_ms.append((perf_counter() - started) * 1000)
        return mean(capture_ms), mean(guard_ms)

    oracle_capture, oracle_guard = measure(oracle, repeats=3)
    revision_capture, revision_guard = measure(revision, repeats=5)

    print(
        "GUARD_COST "
        f"oracle_capture_ms={oracle_capture:.2f} "
        f"oracle_guard_ms={oracle_guard:.2f} "
        f"revision_capture_ms={revision_capture:.2f} "
        f"revision_guard_ms={revision_guard:.2f}"
    )
    assert revision_capture < oracle_capture
    assert revision_guard < oracle_guard
    # Absolute bounds guard against unbounded growth on a shared, busy machine
    # rather than asserting a specific laptop's timing.
    assert revision_capture < 250
    assert revision_guard < 250


def test_complete_cycle_latency_stays_bounded_under_repeated_writes(db):
    """Six guarded writes in one cycle: no rebuild, no growing cost."""
    insert_match(db)
    token = revision.capture_reference_generation(db, recovery_epoch=EPOCH)
    started = perf_counter()
    for _ in range(6):
        with revision.guarded_reference_write(db, token, recovery_epoch=EPOCH):
            pass
    elapsed_ms = (perf_counter() - started) * 1000
    print(f"GUARD_CYCLE writes=6 elapsed_ms={elapsed_ms:.2f}")
    # No growing cost per write. The bound is generous because this runs on a
    # shared, IO-contended machine; the mechanism has no per-write scan.
    assert elapsed_ms < 2000


def test_idempotent_rewrite_within_the_same_generation_is_detected(db):
    """An update that restores the same value still changes xmin, so both guards
    must reject it: the content is identical but the row was rewritten."""
    player_id = insert_player(db, "Same Value Player")
    tokens = _capture_both(db)
    db.execute(
        "UPDATE players SET canonical_name = canonical_name WHERE player_id = %s",
        (player_id,),
    )
    _assert_both_reject(db, tokens)


def test_restricted_select_only_role_uses_definer_lock(db):
    """The real runtime role shape can lock counters without UPDATE privilege."""
    from uuid import uuid4
    from psycopg import sql

    name = sql.Identifier("revision_reader_" + uuid4().hex)
    db.execute(sql.SQL(
        "CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE"
    ).format(name))
    try:
        db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(name))
        db.execute(sql.SQL(
            "GRANT SELECT ON public.input_generation_revisions TO {}"
        ).format(name))
        db.execute(sql.SQL(
            "GRANT EXECUTE ON FUNCTION public.lock_input_generation_revisions() TO {}"
        ).format(name))
        db.execute(sql.SQL("SET ROLE {}").format(name))
        try:
            assert db.execute(
                "SELECT has_table_privilege(current_user, "
                "'input_generation_revisions', 'UPDATE')"
            ).fetchone()[0] is False
            token = revision.capture_reference_generation(db, recovery_epoch=EPOCH)
            with revision.guarded_reference_write(db, token, recovery_epoch=EPOCH):
                pass
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(
                    "UPDATE input_generation_revisions SET revision=revision+1 "
                    "WHERE relation_name='players'"
                )
        finally:
            db.execute("RESET ROLE")
    finally:
        db.execute(sql.SQL("DROP OWNED BY {}").format(name))
        db.execute(sql.SQL("DROP ROLE {}").format(name))


def test_disabled_generation_trigger_fails_closed(db):
    db.execute("ALTER TABLE players DISABLE TRIGGER trg_players_input_generation")
    try:
        with pytest.raises(revision.InputGenerationChanged, match="triggers are not active"):
            revision.capture_reference_generation(db, recovery_epoch=EPOCH)
    finally:
        db.execute("ALTER TABLE players ENABLE TRIGGER trg_players_input_generation")
    revision.capture_reference_generation(db, recovery_epoch=EPOCH)


def test_missing_generation_trigger_fails_closed(db):
    db.execute("DROP TRIGGER trg_players_input_generation ON players")
    try:
        with pytest.raises(revision.InputGenerationChanged, match="triggers are not active"):
            revision.capture_reference_generation(db, recovery_epoch=EPOCH)
    finally:
        db.execute(
            "CREATE TRIGGER trg_players_input_generation "
            "AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON players "
            "FOR EACH STATEMENT EXECUTE FUNCTION bump_input_generation_revision()"
        )
    revision.capture_reference_generation(db, recovery_epoch=EPOCH)
