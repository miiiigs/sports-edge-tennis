"""Customer visibility separation for decision-time BET rows.

Proves that a decision which never crossed the publication boundary cannot reach a
customer-facing selection view, while operator diagnostics can still see it and
label its lifecycle state.
"""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import psycopg

from sports_edge_tennis.dashboard.read_model import get_issued_market_decisions
from tests.test_dashboard_issued_picks_postgres import (
    TEST_DATE,
    _fv,
    _seed_configs,
    _seed_manager,
    _seed_match,
    _seed_run,
)

PUBLISHED_AT = datetime(2026, 9, 25, 9, 30, tzinfo=UTC)


def _decision(conn, *, match_id, run_id, published_at=None) -> int:
    manager_id = _fv(
        conn,
        "SELECT manager_consensus_result_id FROM manager_consensus_results "
        "WHERE prediction_run_id=%s AND match_id=%s",
        (run_id, match_id),
    )
    policy_id = _fv(
        conn,
        "SELECT market_policy_version_id FROM market_policy_versions "
        "ORDER BY market_policy_version_id LIMIT 1",
    )
    return _fv(
        conn,
        """INSERT INTO decisions (match_id, signal_type, decision_status, reason_code,
                  market_type, selection_type, selection_side, consensus_probability,
                  consensus_fair_odds, market_decimal_price, sharp_reference_price,
                  min_acceptable_odds, price_source_system, price_bookmaker_code,
                  devig_method, devig_fair_odds, edge_pct, active_agent_count,
                  abstaining_agent_count, directional_disagreement, model_version,
                  feature_version, as_of, prediction_locked_at, prediction_run_id,
                  manager_consensus_result_id, market_policy_version_id,
                  snapshot_lineage_hash, published_at)
           VALUES (%s,'TYPE_A_MODEL_EDGE','BET','NONE','MATCH_WINNER','PLAYER_1',1,
                   0.60,1.90,2.05,2.00,1.90,'REHEARSAL','BOOK','POWER',1.85,0.05,
                   2,1,FALSE,'V1','F1',%s,%s,%s,%s,%s,'visibility-lineage',%s)
           RETURNING decision_id""",
        (match_id, PUBLISHED_AT, PUBLISHED_AT, run_id, manager_id, policy_id, published_at),
    )


def _seed(db) -> tuple[int, int]:
    configs = _seed_configs(db)
    match_id = _seed_match(db, "Visibility", datetime(2026, 9, 25, 12, 0, tzinfo=UTC))
    run_id = _seed_run(db, PUBLISHED_AT, [(match_id, 1, "0.60", 1, "0.58")], configs)
    _seed_manager(db, run_id, match_id, PUBLISHED_AT, status="CONSENSUS", side=1,
                  prob="0.59")
    return match_id, run_id


def test_unpublished_decision_is_withheld_and_not_customer_visible(db):
    match_id, run_id = _seed(db)
    _decision(db, match_id=match_id, run_id=run_id, published_at=None)

    assert match_id not in get_issued_market_decisions(db, TEST_DATE)

    operator = get_issued_market_decisions(db, TEST_DATE, include_withheld=True)
    assert operator[match_id].visibility == "WITHHELD"
    assert operator[match_id].customer_visible is False
    assert operator[match_id].published_at is None


def test_published_decision_becomes_customer_visible(db):
    match_id, run_id = _seed(db)
    _decision(db, match_id=match_id, run_id=run_id, published_at=PUBLISHED_AT)

    customer = get_issued_market_decisions(db, TEST_DATE)
    assert match_id in customer
    assert customer[match_id].visibility == "PUBLISHED"
    assert customer[match_id].customer_visible is True


def test_settled_decision_reports_settled_visibility(db):
    match_id, run_id = _seed(db)
    decision_id = _decision(db, match_id=match_id, run_id=run_id, published_at=PUBLISHED_AT)
    db.execute(
        """INSERT INTO decision_settlements (decision_id, settlement_status, settled_at)
           VALUES (%s, 'WON', %s)""", (decision_id, PUBLISHED_AT))

    customer = get_issued_market_decisions(db, TEST_DATE)
    assert customer[match_id].visibility == "SETTLED"
    assert customer[match_id].customer_visible is True


def test_operator_view_keeps_both_and_labels_them(db):
    configs = _seed_configs(db)
    withheld_match = _seed_match(db, "Held", datetime(2026, 9, 25, 13, 0, tzinfo=UTC))
    shown_match = _seed_match(db, "Shown", datetime(2026, 9, 25, 14, 0, tzinfo=UTC))
    run_id = _seed_run(
        db, PUBLISHED_AT,
        [(withheld_match, 1, "0.60", 1, "0.58"), (shown_match, 1, "0.61", 1, "0.59")],
        configs)
    for match_id in (withheld_match, shown_match):
        _seed_manager(db, run_id, match_id, PUBLISHED_AT, status="CONSENSUS", side=1,
                      prob="0.60")
    _decision(db, match_id=withheld_match, run_id=run_id, published_at=None)
    _decision(db, match_id=shown_match, run_id=run_id, published_at=PUBLISHED_AT)

    operator = get_issued_market_decisions(db, TEST_DATE, include_withheld=True)
    assert operator[withheld_match].visibility == "WITHHELD"
    assert operator[shown_match].visibility == "PUBLISHED"
    assert set(get_issued_market_decisions(db, TEST_DATE)) == {shown_match}
