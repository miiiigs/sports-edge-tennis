from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import psycopg
import pytest

from sports_edge_tennis.agents.contracts import AGENT_PROBABILITY_REPRESENTATIONS
from sports_edge_tennis.manager import (
    ensure_manager_policy_version_v1,
    evaluate_and_persist_manager_consensus,
)
from sports_edge_tennis.market import MarketDecisionV1, ensure_market_policy_version_v1
from sports_edge_tennis.market.evaluator import _persist_decision
from sports_edge_tennis.market.pricing import snapshot_lineage_hash
from sports_edge_tennis.settlement import (
    SettlementEvidenceConflict,
    classify_match_winner_settlement,
    settle_type_a_match_winner_decisions,
)

A1 = "AGENT_1_SURFACE_ELO"
A2 = "AGENT_2_HIERARCHICAL_MARKOV"
A3 = "AGENT_3_INTRANSITIVITY"
AGENTS = (A1, A2, A3)


def _dt(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 9, 1, hour, minute, tzinfo=timezone.utc)


def _fetchval(conn: psycopg.Connection, sql: str, params=()):
    return conn.execute(sql, params).fetchone()[0]


def _seed_match(conn: psycopg.Connection) -> int:
    p1 = _fetchval(
        conn,
        "INSERT INTO players (canonical_name) VALUES ('Settlement Player One') RETURNING player_id",
    )
    p2 = _fetchval(
        conn,
        "INSERT INTO players (canonical_name) VALUES ('Settlement Player Two') RETURNING player_id",
    )
    tournament_id = _fetchval(
        conn,
        """
        INSERT INTO tournaments (canonical_name, tour_scope, competition_tier)
        VALUES ('Settlement ATP', 'ATP_MAIN', 'ATP_250')
        RETURNING tournament_id
        """,
    )
    edition_id = _fetchval(
        conn,
        """
        INSERT INTO tournament_editions (tournament_id, season_year, edition_name)
        VALUES (%s, 2026, 'Settlement ATP 2026')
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
            tour_scope, competition_tier, surface, round_code,
            best_of_sets, qualifying_flag, match_status,
            source_observed_at, as_of, ingested_at
        )
        VALUES (
            %s, %s, %s, %s,
            'ATP_MAIN', 'ATP_250', 'HARD', 'R32',
            3, FALSE, 'SCHEDULED', %s, %s, %s
        )
        """,
        (match_id, p1, p2, _dt(12), _dt(8), _dt(8), _dt(8)),
    )
    return int(match_id)


def _seed_prediction_lineage(conn: psycopg.Connection, *, match_id: int) -> tuple[int, int, int]:
    run_as_of = _dt(8)
    finalized_at = _dt(8, 10)

    with conn.transaction():
        conn.execute("SET CONSTRAINTS fk_predictions_prediction_run_finalization DEFERRED")
        run_id = _fetchval(
            conn,
            """
            INSERT INTO prediction_runs (
                run_status, as_of, started_at, prediction_finalized_at,
                ended_at, prediction_contract_version
            )
            VALUES ('RUNNING', %s, %s, NULL, NULL, 'predictive_agent_result_v1')
            RETURNING prediction_run_id
            """,
            (run_as_of, run_as_of),
        )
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
                VALUES (%s, %s, 'settlement-test-model', 'settlement-test-feature',
                        'params-v1', '{"settlement_test": true}'::jsonb)
                RETURNING agent_config_version_id
                """,
                (agent, f"{agent.lower()}-settlement-test-v1"),
            )
            conn.execute(
                """
                INSERT INTO predictions (
                    match_id, prediction_run_id, agent_config_version_id, agent_code,
                    prediction_status, selection_side, win_probability,
                    model_version, feature_version, as_of, prediction_locked_at,
                    probability_representation
                )
                VALUES (
                    %s, %s, %s, %s, 'PREDICTED', 1, 0.60,
                    'settlement-test-model', 'settlement-test-feature', %s, %s, %s
                )
                """,
                (
                    match_id,
                    run_id,
                    config_id,
                    agent,
                    run_as_of,
                    finalized_at,
                    AGENT_PROBABILITY_REPRESENTATIONS[agent],
                ),
            )
        conn.execute(
            """
            UPDATE prediction_runs
            SET run_status = 'COMPLETED', prediction_finalized_at = %s, ended_at = %s
            WHERE prediction_run_id = %s
            """,
            (finalized_at, _dt(8, 11), run_id),
        )

    manager_policy = ensure_manager_policy_version_v1(conn)
    manager_outcome = evaluate_and_persist_manager_consensus(
        conn,
        prediction_run_id=run_id,
        manager_policy_version_id=manager_policy.manager_policy_version_id,
    )
    assert manager_outcome.status == "PERSISTED"
    manager_id = _fetchval(
        conn,
        """
        SELECT manager_consensus_result_id
        FROM manager_consensus_results
        WHERE prediction_run_id = %s AND match_id = %s
        """,
        (run_id, match_id),
    )
    market_policy = ensure_market_policy_version_v1(conn)
    return int(run_id), int(manager_id), int(market_policy.market_policy_version_id)


def _seed_bet(conn: psycopg.Connection, *, match_id: int) -> int:
    run_id, manager_id, market_policy_id = _seed_prediction_lineage(conn, match_id=match_id)
    decision = MarketDecisionV1(
        manager_consensus_result_id=manager_id,
        prediction_run_id=run_id,
        match_id=match_id,
        market_policy_version_id=market_policy_id,
        decision_as_of=_dt(9),
        decision_status="BET",
        reason_code="NONE",
        selected_side=1,
        consensus_probability=Decimal("0.60000000"),
        edge_pct=Decimal("0.20000000"),
        min_acceptable_odds=Decimal("1.800000"),
        staking_rule_version="QUARTER_KELLY_CAP_2_V1",
        staking_probability=Decimal("0.600000"),
        staking_decimal_price=Decimal("2.000000"),
        full_kelly_fraction=Decimal("0.200000"),
        quarter_kelly_fraction=Decimal("0.050000"),
        suggested_stake_fraction=Decimal("0.020000"),
        market_decimal_price=Decimal("2.000000"),
        sharp_reference_price=Decimal("1.900000"),
        price_source_system="OFFERED",
        price_bookmaker_code="TEST_BOOK",
        devig_method="POWER",
        devig_fair_odds=Decimal("1.900000"),
        active_agent_count=3,
        abstaining_agent_count=0,
        probability_spread=Decimal("0.00000000"),
        lineage=(),
        snapshot_lineage_hash=snapshot_lineage_hash(()),
    )
    return int(_persist_decision(conn, decision, _dt(9, 1)))


def _seed_result(
    conn: psycopg.Connection,
    *,
    match_id: int,
    outcome_status: str,
    winner_side: int | None,
    observed_at: datetime,
) -> int:
    ingest_id = _fetchval(
        conn,
        """
        INSERT INTO ingest_runs (
            source_system, source_dataset, started_at, status,
            source_version, source_file_name
        )
        VALUES ('SETTLEMENT_TEST', 'RESULTS', %s, 'RUNNING', 'v1', %s)
        RETURNING ingest_run_id
        """,
        (observed_at, f"result-{observed_at.isoformat()}.json"),
    )
    return int(
        _fetchval(
            conn,
            """
            INSERT INTO match_result_observations (
                match_id, outcome_status, winner_side, retired_side,
                sets_won_player_1, sets_won_player_2,
                games_won_player_1, games_won_player_2,
                scoreline_text, source_observed_at, as_of, ingest_run_id
            )
            VALUES (%s, %s, %s, NULL, NULL, NULL, NULL, NULL, NULL, %s, %s, %s)
            RETURNING match_result_observation_id
            """,
            (match_id, outcome_status, winner_side, observed_at, observed_at, ingest_id),
        )
    )


def test_classification_is_provider_neutral_and_conservative():
    assert classify_match_winner_settlement(
        outcome_status="COMPLETED", winner_side=1, selection_side=1
    ) == "WON"
    assert classify_match_winner_settlement(
        outcome_status="COMPLETED", winner_side=2, selection_side=1
    ) == "LOST"
    assert classify_match_winner_settlement(
        outcome_status="RETIRED", winner_side=1, selection_side=1
    ) == "VOID"
    assert classify_match_winner_settlement(
        outcome_status="WALKOVER", winner_side=1, selection_side=1
    ) == "VOID"
    assert classify_match_winner_settlement(
        outcome_status="CANCELLED", winner_side=None, selection_side=1
    ) == "CANCELLED"


def test_settlement_waits_for_result_then_is_idempotent(db):
    match_id = _seed_match(db)
    decision_id = _seed_bet(db, match_id=match_id)

    pending = settle_type_a_match_winner_decisions(db, settled_at=_dt(13))
    assert pending.eligible_decisions == 1
    assert pending.pending_results == 1
    assert pending.inserted == 0

    result_id = _seed_result(
        db,
        match_id=match_id,
        outcome_status="COMPLETED",
        winner_side=1,
        observed_at=_dt(14),
    )
    first = settle_type_a_match_winner_decisions(db, settled_at=_dt(14, 1))
    assert first.inserted == 1
    assert first.won == 1
    assert first.lost == 0

    persisted = db.execute(
        """
        SELECT match_result_observation_id, settlement_status::text, settlement_notes
        FROM decision_settlements
        WHERE decision_id = %s
        """,
        (decision_id,),
    ).fetchone()
    assert int(persisted[0]) == result_id
    assert persisted[1] == "WON"
    assert "tennis_match_winner_settlement_v2" in persisted[2]

    second = settle_type_a_match_winner_decisions(db, settled_at=_dt(15))
    assert second.inserted == 0
    assert second.existing == 1
    assert second.won == 1


def test_later_conflicting_result_truth_fails_closed(db):
    match_id = _seed_match(db)
    _seed_bet(db, match_id=match_id)
    _seed_result(
        db,
        match_id=match_id,
        outcome_status="COMPLETED",
        winner_side=1,
        observed_at=_dt(14),
    )
    settle_type_a_match_winner_decisions(db, settled_at=_dt(14, 1))

    _seed_result(
        db,
        match_id=match_id,
        outcome_status="COMPLETED",
        winner_side=2,
        observed_at=_dt(15),
    )
    with pytest.raises(SettlementEvidenceConflict):
        settle_type_a_match_winner_decisions(db, settled_at=_dt(15, 1))


def _persisted_settlement(db: psycopg.Connection, decision_id: int):
    return db.execute(
        """
        SELECT match_result_observation_id, settlement_status::text
        FROM decision_settlements
        WHERE decision_id = %s
        """,
        (decision_id,),
    ).fetchone()


def test_same_outcome_new_result_row_reconciles_without_rewrite(db):
    """decision_id=90 style: same sporting outcome re-observed as a new row.

    The committed settlement must be preserved and the tail must not abort.
    """
    match_id = _seed_match(db)
    decision_id = _seed_bet(db, match_id=match_id)

    original_result = _seed_result(
        db,
        match_id=match_id,
        outcome_status="COMPLETED",
        winner_side=1,
        observed_at=_dt(14),
    )
    first = settle_type_a_match_winner_decisions(db, settled_at=_dt(14, 1))
    assert first.inserted == 1
    assert first.won == 1

    latest_result = _seed_result(
        db,
        match_id=match_id,
        outcome_status="COMPLETED",
        winner_side=1,
        observed_at=_dt(15),
    )
    assert latest_result != original_result

    second = settle_type_a_match_winner_decisions(db, settled_at=_dt(15, 1))
    assert second.reconciled == 1
    assert second.inserted == 0
    assert second.existing == 0
    assert second.won == 1

    persisted = _persisted_settlement(db, decision_id)
    assert int(persisted[0]) == original_result
    assert persisted[1] == "WON"

    third = settle_type_a_match_winner_decisions(db, settled_at=_dt(16))
    assert third.reconciled == 1
    assert third.won == 1


def test_duplicate_same_outcome_result_evidence_is_idempotent(db):
    match_id = _seed_match(db)
    decision_id = _seed_bet(db, match_id=match_id)

    _seed_result(
        db,
        match_id=match_id,
        outcome_status="COMPLETED",
        winner_side=1,
        observed_at=_dt(14),
    )
    latest_result = _seed_result(
        db,
        match_id=match_id,
        outcome_status="COMPLETED",
        winner_side=1,
        observed_at=_dt(15),
    )

    first = settle_type_a_match_winner_decisions(db, settled_at=_dt(15, 1))
    assert first.inserted == 1
    assert first.reconciled == 0
    persisted = _persisted_settlement(db, decision_id)
    assert int(persisted[0]) == latest_result

    repeat = settle_type_a_match_winner_decisions(db, settled_at=_dt(15, 2))
    assert repeat.existing == 1
    assert repeat.inserted == 0


def test_equivalent_void_result_does_not_abort(db):
    match_id = _seed_match(db)
    decision_id = _seed_bet(db, match_id=match_id)
    _seed_result(
        db,
        match_id=match_id,
        outcome_status="RETIRED",
        winner_side=1,
        observed_at=_dt(14),
    )
    settle_type_a_match_winner_decisions(db, settled_at=_dt(14, 1))

    _seed_result(
        db,
        match_id=match_id,
        outcome_status="WALKOVER",
        winner_side=1,
        observed_at=_dt(15),
    )
    reconciled = settle_type_a_match_winner_decisions(db, settled_at=_dt(15, 1))
    assert reconciled.reconciled == 1
    assert reconciled.void == 1
    assert _persisted_settlement(db, decision_id)[1] == "VOID"

def test_defaulted_match_is_provider_neutral_void_not_win_or_loss():
    assert classify_match_winner_settlement(
        outcome_status="DEFAULTED", winner_side=1, selection_side=1
    ) == "VOID"
    assert classify_match_winner_settlement(
        outcome_status="DEFAULTED", winner_side=1, selection_side=2
    ) == "VOID"


@pytest.mark.parametrize("conflict_first", [True, False])
def test_brian_dec10_settlement_conflict_isolates_unrelated_decision(
    db, migrated_postgres, monkeypatch, conflict_first, capsys,
):
    """Brian Settlement/test_cycle.py port: actual caller, both orders, two retries."""
    from sports_edge_tennis.live.production_batch import _settlement_cycle

    original_fetchval = _fetchval
    ids = []

    def seed_fetchval(conn, sql, params=()):
        if "INSERT INTO agent_config_versions" in sql:
            params = (params[0], params[1] + "-" + str(len(ids)))
        return original_fetchval(conn, sql, params)

    monkeypatch.setitem(globals(), "_fetchval", seed_fetchval)
    for _ in range(2):
        match = _seed_match(db)
        ids.append((match, _seed_bet(db, match_id=match)))
    (match, decision), (other, unrelated) = ids[::1 if conflict_first else -1]

    def fact(mid, side, hour):
        return _seed_result(db, match_id=mid, outcome_status="COMPLETED",
                            winner_side=side, observed_at=_dt(hour))

    def grade(did):
        return db.execute(
            "SELECT match_result_observation_id, settlement_status::text "
            "FROM decision_settlements WHERE decision_id = %s", (did,),
        ).fetchone()

    old = fact(match, 1, 14)
    assert _settlement_cycle(migrated_postgres, settled_at=_dt(14,1))
    assert grade(decision) == (old, "WON")
    corrected = fact(match, 2, 15)
    fresh = fact(other, 1, 15)
    assert corrected != old
    for hour in (15,16,17):
        assert not _settlement_cycle(migrated_postgres, settled_at=_dt(hour,1))
        assert grade(decision) == (old, "WON")
        assert grade(unrelated) == (fresh, "WON")
        assert _fetchval(db, "SELECT count(*) FROM decision_settlements") == 2
    assert capsys.readouterr().out.count("SETTLEMENT_CONFLICT") == 3


def test_private_settlement_review_retains_conflict_after_matching_replay(db):
    from sports_edge_tennis.settlement.private_review import (
        load_settlement_review, summarize_settlement_review,
    )

    match_id = _seed_match(db)
    decision = _seed_bet(db, match_id=match_id)
    first = _seed_result(db, match_id=match_id, outcome_status="COMPLETED",
                         winner_side=1, observed_at=_dt(14))
    settle_type_a_match_winner_decisions(db, settled_at=_dt(14,1))
    baseline = load_settlement_review(db)
    assert baseline[0].decision_id == decision
    assert summarize_settlement_review(baseline)["consistent_won"] == 1
    conflict = _seed_result(db, match_id=match_id, outcome_status="COMPLETED",
                            winner_side=2, observed_at=_dt(15))
    later = _seed_result(db, match_id=match_id, outcome_status="COMPLETED",
                         winner_side=1, observed_at=_dt(16))
    assert later != conflict
    reviewed = load_settlement_review(db)
    assert reviewed[0].original_result_id == first
    assert reviewed[0].stored_status == "WON"
    assert reviewed[0].conflicting_result_ids == (conflict,)
    assert reviewed[0].review_status == "DISPUTED"
    counts = summarize_settlement_review(reviewed)
    assert counts["issued"] == counts["disputed"] == 1
    assert counts["consistent_won"] == counts["consistent_lost"] == 0
    assert load_settlement_review(db) == reviewed


def test_private_settlement_review_pending_and_equivalent_control(db):
    from sports_edge_tennis.settlement.private_review import (
        load_settlement_review, summarize_settlement_review,
    )

    match_id = _seed_match(db)
    _seed_bet(db, match_id=match_id)
    assert summarize_settlement_review(load_settlement_review(db))["pending"] == 1
    _seed_result(db, match_id=match_id, outcome_status="COMPLETED",
                 winner_side=1, observed_at=_dt(14))
    settle_type_a_match_winner_decisions(db, settled_at=_dt(14,1))
    _seed_result(db, match_id=match_id, outcome_status="COMPLETED",
                 winner_side=1, observed_at=_dt(15))
    rows = load_settlement_review(db)
    assert rows[0].conflicting_result_ids == ()
    assert summarize_settlement_review(rows)["consistent_won"] == 1
    with pytest.raises(ValueError, match="duplicate"):
        summarize_settlement_review(rows + rows)


@pytest.mark.parametrize("conflict_first", [True, False])
@pytest.mark.parametrize("journal_default", [True, False])
def test_private_settlement_cycle_journals_dispute_and_retries(db,migrated_postgres,monkeypatch,conflict_first,journal_default):
    from sports_edge_tennis.live.production_batch import _settlement_cycle
    from sports_edge_tennis.settlement.private_review import load_settlement_review,summarize_settlement_review

    # The dispute ledger is created by migration 0028; the private proposal is
    # retained as historical documentation only.
    try:
        original_fetchval=_fetchval
        ids=[]
        def seed_fetchval(conn,sql,params=()):
            if "INSERT INTO agent_config_versions" in sql:
                params=(params[0],params[1]+"-"+str(len(ids)))
            return original_fetchval(conn,sql,params)
        monkeypatch.setitem(globals(),"_fetchval",seed_fetchval)
        for _ in range(2):
            match=_seed_match(db)
            ids.append((match,_seed_bet(db,match_id=match)))
        (match,decision),(other,unrelated)=ids[::1 if conflict_first else -1]
        def fact(mid,side,hour):
            return _seed_result(db,match_id=mid,outcome_status="COMPLETED",winner_side=side,observed_at=_dt(hour))
        def cycle(hour):
            if journal_default:
                return _settlement_cycle(migrated_postgres,settled_at=_dt(hour,1))
            return _settlement_cycle(migrated_postgres,settled_at=_dt(hour,1),private_dispute_journal=True)
        old=fact(match,1,14)
        assert cycle(14)
        corrected=fact(match,2,15)
        fresh=fact(other,1,15)
        assert not cycle(15)
        # Later matching outcome must not clear the persisted hold.
        fact(match,1,16)
        for hour in (16,17):
            assert not cycle(hour)
            assert db.execute("SELECT decision_id,original_result_id,conflicting_result_id,stored_status FROM private_settlement_dispute_events").fetchall()==[(decision,old,corrected,"WON")]
            assert db.execute("SELECT decision_id,match_result_observation_id,settlement_status::text FROM decision_settlements ORDER BY decision_id").fetchall()==sorted([(decision,old,"WON"),(unrelated,fresh,"WON")])
            counts=summarize_settlement_review(load_settlement_review(db))
            assert counts["issued"]==2 and counts["disputed"]==1 and counts["consistent_won"]==1
        with pytest.raises(psycopg.Error,match="append-only"):
            db.execute("DELETE FROM private_settlement_dispute_events")
    finally:
        # TRUNCATE is used because the table is append-only by design.
        db.execute("TRUNCATE TABLE private_settlement_dispute_events")
