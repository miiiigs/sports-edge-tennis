from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import psycopg
import pytest

from sports_edge_tennis.agents.contracts import AGENT_PROBABILITY_REPRESENTATIONS
from sports_edge_tennis.manager.persistence import (
    ensure_manager_policy_version_v1,
    evaluate_and_persist_manager_consensus,
)
from sports_edge_tennis.market import (
    SharpReferenceSpec,
    ensure_market_policy_version_v1,
    evaluate_and_persist_market_slate,
)
from sports_edge_tennis.market import evaluator as market_evaluator
from sports_edge_tennis.market.persistence import (
    load_competition_tier,
    load_manager_slate,
    load_market_policy_version,
    load_match_winner_odds,
)
from sports_edge_tennis.publication import PublicationError
from sports_edge_tennis.publication_control import enable_publication, halt_publication
from sports_edge_tennis.settlement.service import settle_type_a_match_winner_decisions


A1 = "AGENT_1_SURFACE_ELO"
A2 = "AGENT_2_HIERARCHICAL_MARKOV"
A3 = "AGENT_3_INTRANSITIVITY"
AGENTS = (A1, A2, A3)
SHARP = SharpReferenceSpec(source_system="SHARP", bookmaker_code="PINNACLE")


@pytest.fixture(autouse=True)
def _publication_enabled_for_isolated_tests(db):
    """Publication is fail-closed; explicitly authorise these isolated tests.

    The production default is now "no control history -> blocked". These tests
    exercise price/lineage/publication behaviour, not the enable ceremony, so
    they record one explicit operator ENABLE before the test body runs.
    """
    enable_publication(
        db,
        actor="test-harness",
        reason="isolated publication acceptance",
        created_at=datetime(2000, 1, 1, tzinfo=timezone.utc),
    )


def _utc(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 9, 15, hour, minute, tzinfo=timezone.utc)


def _fetchval(conn: psycopg.Connection, sql: str, params: tuple = ()) -> int:
    return conn.execute(sql, params).fetchone()[0]


def _insert_player(conn: psycopg.Connection, name: str) -> int:
    return _fetchval(
        conn,
        "INSERT INTO players (canonical_name) VALUES (%s) RETURNING player_id",
        (name,),
    )


def _setup_consensus(conn: psycopg.Connection) -> tuple[int, int]:
    p1 = _insert_player(conn, "Publication Player One")
    p2 = _insert_player(conn, "Publication Player Two")
    tournament_id = _fetchval(
        conn,
        """
        INSERT INTO tournaments (canonical_name, tour_scope, competition_tier)
        VALUES ('Publication Open', 'ATP_MAIN', 'ATP_250')
        RETURNING tournament_id
        """,
    )
    edition_id = _fetchval(
        conn,
        """
        INSERT INTO tournament_editions (tournament_id, season_year, edition_name)
        VALUES (%s, 2026, 'Publication Open 2026')
        RETURNING tournament_edition_id
        """,
        (tournament_id,),
    )
    match_id = _fetchval(
        conn,
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition_id,),
    )
    conn.execute(
        """
        INSERT INTO match_versions (
            match_id, player_1_id, player_2_id, match_start_at,
            tour_scope, competition_tier, surface, round_code, best_of_sets,
            qualifying_flag, match_status, source_observed_at, as_of
        )
        VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_250', 'HARD', 'R32', 3,
                FALSE, 'SCHEDULED', %s, %s)
        """,
        (match_id, p1, p2, _utc(18), _utc(10), _utc(10)),
    )

    run_id = _fetchval(
        conn,
        """
        INSERT INTO prediction_runs (
            run_status, as_of, started_at, prediction_contract_version
        )
        VALUES ('RUNNING', %s, %s, 'predictive_agent_result_v1')
        RETURNING prediction_run_id
        """,
        (_utc(10), _utc(10)),
    )

    locked_at = _utc(10, 30)
    with conn.transaction():
        conn.execute("SET CONSTRAINTS fk_predictions_prediction_run_finalization DEFERRED")
        conn.execute(
            "INSERT INTO prediction_run_targets (prediction_run_id, match_id) VALUES (%s, %s)",
            (run_id, match_id),
        )

        for agent in AGENTS:
            config_id = _fetchval(
                conn,
                """
                INSERT INTO agent_config_versions (
                    agent_code, config_version, model_version, feature_version,
                    parameter_schema_version, config_payload
                )
                VALUES (%s, %s, 'm1', 'f1', 'params-v1', '{"publication": true}'::jsonb)
                RETURNING agent_config_version_id
                """,
                (agent, f"publication-{agent.lower()}"),
            )
            conn.execute(
                """
                INSERT INTO predictions (
                    match_id, prediction_run_id, agent_config_version_id, agent_code,
                    prediction_status, selection_side, win_probability,
                    model_version, feature_version, as_of, prediction_locked_at,
                    probability_representation
                )
                VALUES (%s, %s, %s, %s, 'PREDICTED', 1, 0.600000,
                        'm1', 'f1', %s, %s, %s)
                """,
                (
                    match_id,
                    run_id,
                    config_id,
                    agent,
                    _utc(10),
                    locked_at,
                    AGENT_PROBABILITY_REPRESENTATIONS[agent],
                ),
            )

        conn.execute(
            """
            UPDATE prediction_runs
            SET run_status = 'COMPLETED', prediction_finalized_at = %s, ended_at = %s
            WHERE prediction_run_id = %s
            """,
            (locked_at, _utc(10, 35), run_id),
        )

    manager_policy_id = ensure_manager_policy_version_v1(conn).manager_policy_version_id
    evaluate_and_persist_manager_consensus(
        conn,
        prediction_run_id=run_id,
        manager_policy_version_id=manager_policy_id,
    )
    return run_id, match_id


def _insert_odds(
    conn: psycopg.Connection,
    *,
    match_id: int,
    source_system: str,
    bookmaker: str,
    selection: str,
    price: str,
    snapshot_id: str,
) -> int:
    return _fetchval(
        conn,
        """
        INSERT INTO odds_snapshots (
            match_id, source_system, bookmaker_code, market_type, selection_type,
            decimal_price, market_status, source_snapshot_id, source_record_hash,
            source_observed_at, as_of, ingested_at
        )
        VALUES (%s, %s, %s, 'MATCH_WINNER', %s, %s, 'OPEN', %s, %s, %s, %s, %s)
        RETURNING odds_snapshot_id
        """,
        (
            match_id,
            source_system,
            bookmaker,
            selection,
            Decimal(price),
            snapshot_id,
            f"publication-{snapshot_id}-{selection}",
            _utc(10, 40),
            _utc(10, 40),
            _utc(10, 40),
        ),
    )


def _seed_value_market(conn: psycopg.Connection, match_id: int) -> None:
    _insert_odds(
        conn,
        match_id=match_id,
        source_system="SHARP",
        bookmaker="PINNACLE",
        selection="PLAYER_1",
        price="2.00",
        snapshot_id="sharp-1",
    )
    _insert_odds(
        conn,
        match_id=match_id,
        source_system="SHARP",
        bookmaker="PINNACLE",
        selection="PLAYER_2",
        price="2.00",
        snapshot_id="sharp-1",
    )
    _insert_odds(
        conn,
        match_id=match_id,
        source_system="SOFT",
        bookmaker="BOOK_A",
        selection="PLAYER_1",
        price="2.20",
        snapshot_id="offer-1",
    )


def _market_policy_id(conn: psycopg.Connection) -> int:
    return ensure_market_policy_version_v1(conn).market_policy_version_id


def _run_market(
    conn: psycopg.Connection,
    run_id: int,
    *,
    execution_at: datetime = _utc(10, 46),
):
    return evaluate_and_persist_market_slate(
        conn,
        prediction_run_id=run_id,
        market_policy_version_id=_market_policy_id(conn),
        decision_as_of=_utc(10, 45),
        market_execution_now=execution_at,
        sharp_reference=SHARP,
    )


def test_new_final_bet_is_published_at_transaction_boundary(db: psycopg.Connection):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)

    result = _run_market(db, run_id, execution_at=_utc(10, 46))

    assert result.qualified_bet_count == 1
    row = db.execute(
        "SELECT decision_status::text, published_at FROM decisions WHERE prediction_run_id = %s",
        (run_id,),
    ).fetchone()
    assert row == ("BET", _utc(10, 46))

def test_database_publication_clock_stamps_actual_db_time(db: psycopg.Connection):
    run_id, match_id = _setup_consensus(db)
    decision_as_of = db.execute("SELECT clock_timestamp()").fetchone()[0]
    quote_time = decision_as_of - timedelta(seconds=20)
    fixture_start = decision_as_of + timedelta(hours=2)
    db.execute(
        """
        INSERT INTO match_versions (
            match_id, player_1_id, player_2_id, match_start_at,
            tour_scope, competition_tier, surface, round_code, best_of_sets,
            qualifying_flag, match_status, source_observed_at, as_of,
            ingested_at, created_at
        )
        SELECT match_id, player_1_id, player_2_id, %s, tour_scope,
               competition_tier, surface, round_code, best_of_sets,
               qualifying_flag, 'SCHEDULED', %s, %s, %s, %s
        FROM match_versions WHERE match_id=%s
        ORDER BY as_of DESC, match_version_id DESC LIMIT 1
        """,
        (fixture_start, quote_time, quote_time, quote_time, quote_time, match_id),
    )
    for source, book, selection, price, snapshot_id in (
        ("SHARP", "PINNACLE", "PLAYER_1", "2.00", "sharp-db-clock"),
        ("SHARP", "PINNACLE", "PLAYER_2", "2.00", "sharp-db-clock"),
        ("SOFT", "BOOK_A", "PLAYER_1", "2.20", "offer-db-clock"),
    ):
        db.execute(
            """
            INSERT INTO odds_snapshots (
                match_id, source_system, bookmaker_code, market_type,
                selection_type, decimal_price, market_status,
                source_snapshot_id, source_record_hash,
                source_observed_at, as_of, ingested_at, created_at
            )
            VALUES (%s, %s, %s, 'MATCH_WINNER', %s, %s, 'OPEN', %s, %s,
                    %s, %s, %s, %s)
            """,
            (match_id, source, book, selection, Decimal(price), snapshot_id,
             f"db-clock-{snapshot_id}-{selection}", quote_time, quote_time,
             quote_time, quote_time),
        )
    result = evaluate_and_persist_market_slate(
        db, prediction_run_id=run_id,
        market_policy_version_id=_market_policy_id(db),
        decision_as_of=decision_as_of,
        market_execution_now=decision_as_of,
        sharp_reference=SHARP,
        use_database_clock=True,
    )
    assert result.qualified_bet_count == 1
    published_at = db.execute(
        "SELECT published_at FROM decisions WHERE prediction_run_id=%s", (run_id,)
    ).fetchone()[0]
    database_clock = db.execute("SELECT clock_timestamp()").fetchone()[0]
    # The supplied market clock was the earlier Python/parameter value; the
    # publication boundary took the actual database clock at issue.
    assert published_at > decision_as_of
    assert abs((database_clock - published_at).total_seconds()) < 10


def test_unresolved_settlement_dispute_blocks_market_and_publication(db, monkeypatch):
    from sports_edge_tennis.market.contracts import MarketExecutionError
    from sports_edge_tennis.settlement import SettlementEvidenceConflict
    from sports_edge_tennis.settlement.private_review import settle_and_record_private_disputes
    from sports_edge_tennis.veto import integration as veto_integration

    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    monkeypatch.setattr(veto_integration, "validation_mode_enabled", lambda: True)
    first = _run_market(db, run_id)
    assert first.qualified_bet_count == 1
    decision_id, published_at = db.execute(
        "SELECT decision_id, published_at FROM decisions WHERE prediction_run_id=%s",
        (run_id,),
    ).fetchone()
    assert published_at is None
    first_result = db.execute(
        "INSERT INTO match_result_observations "
        "(match_id,outcome_status,winner_side,source_observed_at,as_of) "
        "VALUES (%s,'COMPLETED',1,%s,%s) RETURNING match_result_observation_id",
        (match_id, _utc(20), _utc(20)),
    ).fetchone()[0]
    settle_type_a_match_winner_decisions(db, settled_at=_utc(21))
    db.execute(
        "INSERT INTO match_result_observations "
        "(match_id,outcome_status,winner_side,source_observed_at,as_of) "
        "VALUES (%s,'COMPLETED',2,%s,%s)",
        (match_id, _utc(22), _utc(22)),
    )
    assert first_result
    with pytest.raises(SettlementEvidenceConflict):
        settle_and_record_private_disputes(db, settled_at=_utc(23))
    assert db.execute(
        "SELECT count(*) FROM private_settlement_dispute_events").fetchone()[0] == 1

    with pytest.raises(MarketExecutionError, match="unresolved settlement dispute"):
        _run_market(db, run_id, execution_at=_utc(23, 10))
    assert db.execute(
        "SELECT count(*) FROM decisions WHERE prediction_run_id=%s", (run_id,)
    ).fetchone()[0] == 1
    with pytest.raises(PublicationError, match="unresolved settlement dispute"):
        from sports_edge_tennis.publication import publish_new_bet_decision
        publish_new_bet_decision(
            db, decision_id=decision_id, published_at=_utc(23, 20)
        )
    assert db.execute(
        "SELECT published_at FROM decisions WHERE decision_id=%s", (decision_id,)
    ).fetchone()[0] is None


def test_publication_requires_timestamp_or_database_clock_option(db: psycopg.Connection):
    from sports_edge_tennis.publication import publish_new_bet_decision
    with pytest.raises(PublicationError, match="published_at must be provided"):
        publish_new_bet_decision(db, decision_id=1)




def test_no_bet_evidence_is_not_marked_published(db: psycopg.Connection):
    run_id, _match_id = _setup_consensus(db)

    result = _run_market(db, run_id)

    assert result.qualified_bet_count == 0
    status, published_at = db.execute(
        "SELECT decision_status::text, published_at FROM decisions WHERE prediction_run_id = %s",
        (run_id,),
    ).fetchone()
    assert status == "NO_BET"
    assert published_at is None


def test_idempotent_retry_preserves_original_publication_timestamp(db: psycopg.Connection):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)

    first = _run_market(db, run_id, execution_at=_utc(10, 46))
    second = _run_market(db, run_id, execution_at=_utc(10, 55))

    assert first.status == "PERSISTED"
    assert second.status == "IDEMPOTENT_SUCCESS"
    published_at = db.execute(
        "SELECT published_at FROM decisions WHERE prediction_run_id = %s",
        (run_id,),
    ).fetchone()[0]
    assert published_at == _utc(10, 46)


def test_existing_legacy_unpublished_bet_is_not_backfilled_on_retry(
    db: psycopg.Connection,
):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    policy_id = _market_policy_id(db)

    manager_row = load_manager_slate(db, prediction_run_id=run_id)[0]
    policy = load_market_policy_version(db, market_policy_version_id=policy_id)
    decision = market_evaluator.evaluate_market_match(
        manager_row=manager_row,
        policy=policy,
        competition_tier=load_competition_tier(
            db,
            match_id=match_id,
            decision_as_of=_utc(10, 45),
        ),
        sharp_reference=SHARP,
        odds_snapshots=load_match_winner_odds(
            db,
            match_id=match_id,
            decision_as_of=_utc(10, 45),
        ),
        decision_as_of=_utc(10, 45),
    )
    assert decision.decision_status == "BET"

    with db.transaction():
        decision_id = market_evaluator._persist_decision(db, decision, _utc(10, 46))
        market_evaluator._persist_lineage(db, decision_id, decision.lineage)

    assert db.execute(
        "SELECT published_at FROM decisions WHERE decision_id = %s",
        (decision_id,),
    ).fetchone()[0] is None

    result = _run_market(db, run_id, execution_at=_utc(10, 55))

    assert result.status == "IDEMPOTENT_SUCCESS"
    assert result.new_decision_count == 0
    assert db.execute(
        "SELECT published_at FROM decisions WHERE decision_id = %s",
        (decision_id,),
    ).fetchone()[0] is None


def test_publication_failure_rolls_back_new_decision(
    db: psycopg.Connection,
    monkeypatch: pytest.MonkeyPatch,
):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)

    def fail_publication(*_args, **_kwargs):
        raise PublicationError("injected publication failure")

    monkeypatch.setattr(
        "sports_edge_tennis.veto.integration.publish_new_bet_decision",
        fail_publication,
    )

    with pytest.raises(PublicationError, match="injected publication failure"):
        _run_market(db, run_id)

    assert db.execute(
        "SELECT count(*) FROM decisions WHERE prediction_run_id = %s",
        (run_id,),
    ).fetchone()[0] == 0


def test_price_drop_below_minimum_before_publication_fails_closed(
    db: psycopg.Connection,
):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)

    moved_at = _utc(10, 45) + timedelta(seconds=30)
    db.execute(
        """
        INSERT INTO odds_snapshots (
            match_id, source_system, bookmaker_code, market_type, selection_type,
            decimal_price, market_status, source_snapshot_id, source_record_hash,
            source_observed_at, as_of, ingested_at
        )
        VALUES (%s, 'SOFT', 'BOOK_A', 'MATCH_WINNER', 'PLAYER_1', 1.50,
                'OPEN', 'offer-moved', 'publication-offer-moved-player-1',
                %s, %s, %s)
        """,
        (match_id, moved_at, moved_at, moved_at),
    )

    with pytest.raises(
        PublicationError,
        match="below min_acceptable_odds at publication",
    ):
        _run_market(db, run_id, execution_at=_utc(10, 46))

    assert db.execute(
        "SELECT count(*) FROM decisions WHERE prediction_run_id = %s",
        (run_id,),
    ).fetchone()[0] == 0



def test_publication_halt_blocks_new_bet_until_manual_enable(
    db: psycopg.Connection,
):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)

    halt_publication(
        db,
        source="SYSTEM",
        reason="controlled stop drill",
        created_at=_utc(10, 44),
    )

    with pytest.raises(PublicationError, match="publication halted by control state"):
        _run_market(db, run_id, execution_at=_utc(10, 46))

    assert db.execute(
        "SELECT count(*) FROM decisions WHERE prediction_run_id = %s",
        (run_id,),
    ).fetchone()[0] == 0

    enable_publication(
        db,
        actor="qa-operator",
        reason="controlled stop drill complete",
        created_at=_utc(10, 47),
    )

    result = _run_market(db, run_id, execution_at=_utc(10, 48))

    assert result.qualified_bet_count == 1
    assert db.execute(
        "SELECT published_at FROM decisions WHERE prediction_run_id = %s",
        (run_id,),
    ).fetchone()[0] == _utc(10, 48)



def test_later_publication_halt_does_not_rewrite_already_published_bet(
    db: psycopg.Connection,
):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)

    first = _run_market(db, run_id, execution_at=_utc(10, 46))
    assert first.qualified_bet_count == 1

    halt_publication(
        db,
        source="SYSTEM",
        reason="later operational stop",
        created_at=_utc(10, 50),
    )

    retry = _run_market(db, run_id, execution_at=_utc(10, 55))

    assert retry.status == "IDEMPOTENT_SUCCESS"
    assert db.execute(
        "SELECT published_at FROM decisions WHERE prediction_run_id = %s",
        (run_id,),
    ).fetchone()[0] == _utc(10, 46)


@pytest.mark.parametrize("new_price", ["2.15", "2.25"])
def test_changed_price_above_minimum_requires_new_decision(db, new_price):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    moved_at = _utc(10, 45) + timedelta(seconds=30)
    db.execute(
        """INSERT INTO odds_snapshots (
            match_id, source_system, bookmaker_code, market_type, selection_type,
            decimal_price, market_status, source_snapshot_id, source_record_hash,
            source_observed_at, as_of, ingested_at)
        VALUES (%s, 'SOFT', 'BOOK_A', 'MATCH_WINNER', 'PLAYER_1', %s,
                'OPEN', 'offer-moved', 'publication-price-changed', %s, %s, %s)""",
        (match_id, Decimal(new_price), moved_at, moved_at, moved_at),
    )
    with pytest.raises(PublicationError, match="price changed before publication"):
        _run_market(db, run_id)
    assert db.execute("SELECT count(*) FROM decisions WHERE prediction_run_id=%s",
                      (run_id,)).fetchone()[0] == 0


def test_raw_only_suspension_detected_at_final_boundary(db, monkeypatch):
    from dataclasses import replace
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)

    def guarded_at_publication(conn, *, match_id, decision_as_of):
        rows = load_match_winner_odds(conn, match_id=match_id, decision_as_of=decision_as_of)
        assert decision_as_of == _utc(10, 46)
        return [replace(r, market_status="SUSPENDED") if r.bookmaker_code == "BOOK_A"
                else r for r in rows]

    # Simulate the raw-lineage guard's output after generation, before the
    # final irreversible publication stamp. Raw parsing is separately tested.
    monkeypatch.setattr("sports_edge_tennis.market.persistence.load_match_winner_odds",
                        guarded_at_publication)
    with pytest.raises(PublicationError, match="market unavailable at publication"):
        _run_market(db, run_id)
    assert db.execute("SELECT count(*) FROM decisions WHERE prediction_run_id=%s",
                      (run_id,)).fetchone()[0] == 0


@pytest.mark.parametrize("price", ["2.00", "1.90"])
def test_reference_new_leg_before_publication_requires_fresh_decision(db, price):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    moved_at = _utc(10,45) + timedelta(seconds=30)
    db.execute(
        """INSERT INTO odds_snapshots
           (match_id,source_system,bookmaker_code,market_type,selection_type,
            decimal_price,market_status,source_snapshot_id,source_record_hash,
            source_observed_at,as_of,ingested_at)
           VALUES (%s,'SHARP','PINNACLE','MATCH_WINNER','PLAYER_1',%s,
                   'OPEN','reference-new-leg','reference-new-leg-p1',%s,%s,%s)""",
        (match_id,Decimal(price),moved_at,moved_at,moved_at))
    with pytest.raises(PublicationError, match="reference observation changed"):
        _run_market(db,run_id)
    assert db.execute("SELECT count(*) FROM decisions WHERE prediction_run_id=%s",(run_id,)).fetchone()[0]==0


@pytest.mark.parametrize("pending_book", ["BOOK_A", "PINNACLE", None])
def test_review_pair_fence_on_real_publication_transaction(db, postgres_dsn, monkeypatch, pending_book):
    """Synthetic isolated PostgreSQL only; no normal runtime activation."""
    from pathlib import Path
    from sports_edge_tennis.live.pending_acquisition_review import (
        begin_broad_many, lock_verified_pair,
    )
    from sports_edge_tennis.publication import publish_new_bet_decision
    from sports_edge_tennis.veto import integration

    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    sql = Path(__file__).resolve().parents[1] / "ops/validation/proposals/pending_market_gate.sql"
    db.execute(sql.read_text(encoding="utf-8"))
    try:
        for book in ("BOOK_A", "PINNACLE"):
            db.execute("""INSERT INTO pending_book_scope_prototype
                (bookmaker,generation,state) VALUES (%s,1,'IDLE')""", (book,))
            db.execute("""INSERT INTO pending_market_gate_prototype
                (match_id,bookmaker,generation,state,evidence_ref)
                VALUES (%s,%s,1,'VERIFIED','synthetic-control')""", (match_id,book))
        with psycopg.connect(postgres_dsn, autocommit=True) as writer:
            writer.execute("SET lock_timeout = '200ms'")
            if pending_book:
                begin_broad_many(writer,[pending_book])
            calls = []
            def fence(conn, *, decision_id, cutoff, match_id, offered_identity, reference_identity):
                assert decision_id > 0 and cutoff == _utc(10,46)
                assert offered_identity == ("SOFT","BOOK_A")
                assert reference_identity == ("SHARP","PINNACLE")
                calls.append(match_id)
                ok = lock_verified_pair(conn,match_id=match_id,
                    offered_book=offered_identity[1],reference_book=reference_identity[1])
                if ok:
                    # A concurrent pending transition cannot commit while the
                    # actual publication transaction holds both scope locks.
                    for book in ("BOOK_A","PINNACLE"):
                        with pytest.raises(psycopg.errors.LockNotAvailable):
                            begin_broad_many(writer,[book])
                return ok
            def guarded(conn, **kwargs):
                return publish_new_bet_decision(conn, pending_review_fence=fence, **kwargs)
            monkeypatch.setattr(integration,"publish_new_bet_decision",guarded)
            if pending_book:
                with pytest.raises(PublicationError,match="pending review market pair unavailable"):
                    _run_market(db,run_id)
                assert _fetchval(db,"SELECT count(*) FROM decisions WHERE prediction_run_id=%s",(run_id,)) == 0
            else:
                assert _run_market(db,run_id).qualified_bet_count == 1
                assert db.execute("SELECT published_at FROM decisions WHERE prediction_run_id=%s",(run_id,)).fetchone()[0] == _utc(10,46)
                begin_broad_many(writer,["PINNACLE"])
                # A prior publication is historical, not a renewed permission.
                assert db.execute("SELECT published_at FROM decisions WHERE prediction_run_id=%s",(run_id,)).fetchone()[0] == _utc(10,46)
            assert calls == [match_id]
            assert _fetchval(db,"SELECT count(*) FROM predictions WHERE prediction_run_id=%s",(run_id,)) == 3
    finally:
        db.execute("DROP TABLE pending_market_gate_prototype")
        db.execute("DROP TABLE pending_book_scope_prototype")


def test_halt_committed_during_final_reference_validation_blocks_publication(db, postgres_dsn, monkeypatch):
    """Real independent control transaction, not a mocked control result."""
    from sports_edge_tennis import publication
    from sports_edge_tennis.publication import PublicationHalted
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    original = publication.validate_reference_at_publication
    observed = []
    def validate_then_halt(rows, quotes):
        original(rows, quotes)
        with psycopg.connect(postgres_dsn, autocommit=True) as controller:
            state = halt_publication(controller, source="SYSTEM",
                reason="isolated final verification stop drill",
                created_at=_utc(10, 45) + timedelta(seconds=30))
            assert not state.enabled
        observed.append(True)
    monkeypatch.setattr(publication, "validate_reference_at_publication", validate_then_halt)
    with pytest.raises(PublicationHalted, match="publication halted by control state during final verification"):
        _run_market(db, run_id, execution_at=_utc(10, 46))
    assert observed == [True]
    assert db.execute("SELECT count(*) FROM decisions WHERE prediction_run_id=%s",(run_id,)).fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM predictions WHERE prediction_run_id=%s",(run_id,)).fetchone()[0] > 0


@pytest.mark.parametrize("execution_at", [_utc(10, 55), _utc(10, 56)])
def test_new_publication_rejects_quote_expiry_without_new_observation(db, execution_at):
    """An eligible decision at 10:45 cannot first publish at/after 10:55."""
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    with pytest.raises(PublicationError, match="offered quote expired before publication"):
        _run_market(db, run_id, execution_at=execution_at)
    assert _fetchval(db, "SELECT count(*) FROM decisions WHERE prediction_run_id=%s", (run_id,)) == 0
    assert _fetchval(db, "SELECT count(*) FROM predictions WHERE prediction_run_id=%s", (run_id,)) == 3


def test_new_publication_before_quote_expiry_preserves_first_issue_on_late_retry(db):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    issued_at = _utc(10, 55) - timedelta(seconds=1)
    assert _run_market(db, run_id, execution_at=issued_at).qualified_bet_count == 1
    assert _run_market(db, run_id, execution_at=_utc(10, 56)).status == "IDEMPOTENT_SUCCESS"
    assert db.execute("SELECT published_at, market_decimal_price FROM decisions WHERE prediction_run_id=%s", (run_id,)).fetchone() == (issued_at, Decimal("2.20"))


def test_new_publication_rejects_expired_reference_even_when_offered_quote_is_fresh(db):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    refreshed_at = _utc(10, 44)
    db.execute("""INSERT INTO odds_snapshots
        (match_id, source_system, bookmaker_code, market_type, selection_type,
         decimal_price, market_status, source_snapshot_id, source_record_hash,
         source_observed_at, as_of, ingested_at)
        VALUES (%s, 'SOFT', 'BOOK_A', 'MATCH_WINNER', 'PLAYER_1', 2.20,
                'OPEN', 'offer-fresh', 'publication-offer-fresh-p1', %s, %s, %s)""",
        (match_id, refreshed_at, refreshed_at, refreshed_at))
    with pytest.raises(PublicationError, match="reference quote expired before publication"):
        _run_market(db, run_id, execution_at=_utc(10, 56))
    assert _fetchval(db, "SELECT count(*) FROM decisions WHERE prediction_run_id=%s", (run_id,)) == 0


@pytest.mark.parametrize("scenario", ["unchanged", "rescheduled", "restored", "orientation", "cancelled", "after_issue"])
def test_fixture_revision_before_first_publication(db, scenario):
    """Actual decision writer; historical replay clocks, not wall-clock availability."""
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    def append_revision(at, start, *, swap=False, status="SCHEDULED"):
        db.execute("""
            INSERT INTO match_versions (
                match_id,player_1_id,player_2_id,match_start_at,tour_scope,
                competition_tier,surface,round_code,best_of_sets,qualifying_flag,
                match_status,source_observed_at,as_of
            )
            SELECT match_id,
                   CASE WHEN %s THEN player_2_id ELSE player_1_id END,
                   CASE WHEN %s THEN player_1_id ELSE player_2_id END,
                   %s,tour_scope,competition_tier,surface,round_code,best_of_sets,
                   qualifying_flag,%s::match_status,%s,%s
            FROM match_versions WHERE match_id=%s
            ORDER BY as_of DESC,match_version_id DESC LIMIT 1
        """, (swap,swap,start,status,at,at,match_id))
    at=_utc(10,45)+timedelta(seconds=10)
    if scenario=="unchanged":
        append_revision(at,_utc(18))
    elif scenario=="rescheduled":
        append_revision(at,_utc(19))
    elif scenario=="restored":
        append_revision(at,_utc(19))
        append_revision(at+timedelta(seconds=5),_utc(18))
    elif scenario=="orientation":
        append_revision(at,_utc(18),swap=True)
    elif scenario=="cancelled":
        append_revision(at,_utc(18),status="CANCELLED")
    else:
        append_revision(_utc(10,47),_utc(19))
    if scenario in {"unchanged","after_issue"}:
        assert _run_market(db,run_id).qualified_bet_count==1
        assert db.execute("SELECT published_at FROM decisions WHERE prediction_run_id=%s",(run_id,)).fetchone()[0]==_utc(10,46)
    else:
        with pytest.raises(PublicationError,match="material fixture revision"):
            _run_market(db,run_id)
        assert _fetchval(db,"SELECT count(*) FROM decisions WHERE prediction_run_id=%s",(run_id,))==0
        assert _fetchval(db,"SELECT count(*) FROM predictions WHERE prediction_run_id=%s",(run_id,))==3


@pytest.mark.parametrize("start_offset_seconds", [0, -1])
def test_first_publication_at_or_after_fixture_start_is_rejected(db, start_offset_seconds):
    from sports_edge_tennis.publication import validate_fixture_at_publication

    _, match_id = _setup_consensus(db)
    start = _utc(10, 46) + timedelta(seconds=start_offset_seconds)
    observed = _utc(10, 44)
    db.execute("""
        INSERT INTO match_versions (
            match_id,player_1_id,player_2_id,match_start_at,tour_scope,
            competition_tier,surface,round_code,best_of_sets,qualifying_flag,
            match_status,source_observed_at,as_of)
        SELECT match_id,player_1_id,player_2_id,%s,tour_scope,
               competition_tier,surface,round_code,best_of_sets,qualifying_flag,
               match_status,%s,%s
        FROM match_versions WHERE match_id=%s
        ORDER BY as_of DESC,match_version_id DESC LIMIT 1
    """, (start,observed,observed,match_id))
    with pytest.raises(PublicationError,match="fixture not scheduled in the future"):
        validate_fixture_at_publication(db,match_id=match_id,
            decision_as_of=_utc(10,45),published_at=_utc(10,46))


@pytest.mark.parametrize("field,value", [
    ("surface", "CLAY"),
    ("best_of_sets", "5"),
    ("round_code", "R16"),
    ("qualifying_flag", "TRUE"),
])


def test_model_context_revision_blocks_first_publication(db, field, value):
    """A same-player/same-start revision can invalidate the model context."""
    from psycopg import sql
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    columns = ("match_id", "player_1_id", "player_2_id", "match_start_at",
               "tour_scope", "competition_tier", "surface", "round_code",
               "best_of_sets", "qualifying_flag", "match_status")
    # Fixed test-only allowlist; quoted literal is cast by INSERT into its
    # target column. Avoid mutating the immutable original row.
    expressions = [sql.Literal(int(value) if field == "best_of_sets" else
                   True if field == "qualifying_flag" else value)
                   if column == field else sql.Identifier(column) for column in columns]
    at = _utc(10,45) + timedelta(seconds=10)
    db.execute(sql.SQL("""
        INSERT INTO match_versions ({columns},source_observed_at,as_of)
        SELECT {expressions},%s,%s FROM match_versions
        WHERE match_id=%s ORDER BY as_of DESC,match_version_id DESC LIMIT 1
    """).format(columns=sql.SQL(",").join(map(sql.Identifier,columns)),
                expressions=sql.SQL(",").join(expressions)),(at,at,match_id))
    with pytest.raises(PublicationError, match="material fixture revision"):
        _run_market(db,run_id)
    assert _fetchval(db,"SELECT count(*) FROM decisions WHERE prediction_run_id=%s",(run_id,))==0
    assert _fetchval(db,"SELECT count(*) FROM predictions WHERE prediction_run_id=%s",(run_id,))==3


def test_same_price_new_offered_generation_requires_fresh_decision(db):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    moved_at = _utc(10, 45) + timedelta(seconds=30)
    db.execute(
        """INSERT INTO odds_snapshots
           (match_id,source_system,bookmaker_code,market_type,selection_type,
            decimal_price,market_status,source_snapshot_id,source_record_hash,
            source_observed_at,as_of,ingested_at)
           VALUES (%s,'SOFT','BOOK_A','MATCH_WINNER','PLAYER_1',
                   2.20,'OPEN','offer-new-generation','offer-new-generation-p1',
                   %s,%s,%s)""",
        (match_id,moved_at,moved_at,moved_at))
    with pytest.raises(PublicationError, match="offered observation changed"):
        _run_market(db,run_id)
    assert db.execute("SELECT count(*) FROM decisions WHERE prediction_run_id=%s",
                      (run_id,)).fetchone()[0] == 0


def test_same_price_observation_after_publication_cutoff_does_not_rewrite_issue(db):
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    later = _utc(10, 47)
    db.execute(
        """INSERT INTO odds_snapshots
           (match_id,source_system,bookmaker_code,market_type,selection_type,
            decimal_price,market_status,source_snapshot_id,source_record_hash,
            source_observed_at,as_of,ingested_at)
           VALUES (%s,'SOFT','BOOK_A','MATCH_WINNER','PLAYER_1',
                   2.20,'OPEN','offer-future-generation','offer-future-generation-p1',
                   %s,%s,%s)""",
        (match_id,later,later,later))
    assert _run_market(db,run_id).qualified_bet_count == 1
    assert db.execute("SELECT published_at FROM decisions WHERE prediction_run_id=%s",
                      (run_id,)).fetchone()[0] == _utc(10, 46)


def test_continuous_fixture_prediction_pricing_publication_settlement_trace(db):
    """One connected trace: fixture -> predictions -> Manager -> market -> publish -> settle."""
    run_id, match_id = _setup_consensus(db)
    _seed_value_market(db, match_id)
    _run_market(db, run_id, execution_at=_utc(10, 46))

    decision_id, selection_side, published_at = db.execute(
        "SELECT decision_id, selection_side, published_at FROM decisions "
        "WHERE prediction_run_id=%s",
        (run_id,),
    ).fetchone()
    assert published_at == _utc(10, 46)
    assert selection_side in (1, 2)

    result_id = db.execute(
        "INSERT INTO match_result_observations "
        "(match_id, outcome_status, winner_side, source_observed_at, as_of) "
        "VALUES (%s, 'COMPLETED', %s, %s, %s) RETURNING match_result_observation_id",
        (match_id, selection_side, _utc(20), _utc(20)),
    ).fetchone()[0]

    first = settle_type_a_match_winner_decisions(db, settled_at=_utc(21))
    assert first.inserted == 1 and first.won == 1

    chain = db.execute(
        """
        SELECT s.settlement_status::text, s.match_result_observation_id,
               d.match_id, d.prediction_run_id, d.published_at,
               count(p.prediction_id)
        FROM decision_settlements s
        JOIN decisions d USING (decision_id)
        JOIN predictions p ON p.prediction_run_id = d.prediction_run_id
                           AND p.match_id = d.match_id
        WHERE s.decision_id=%s
        GROUP BY s.settlement_status, s.match_result_observation_id,
                 d.match_id, d.prediction_run_id, d.published_at
        """,
        (decision_id,),
    ).fetchone()
    assert chain == ("WON", result_id, match_id, run_id, _utc(10, 46), 3)

    second = settle_type_a_match_winner_decisions(db, settled_at=_utc(22))
    assert second.inserted == 0 and second.existing == 1
    assert db.execute(
        "SELECT count(*) FROM decision_settlements WHERE decision_id=%s",
        (decision_id,),
    ).fetchone()[0] == 1
