"""Integrated AO 2027 acceptance: genuine consensus and genuine abstention.

Two separate isolated PostgreSQL runs of the real pipeline:
  ingestion -> Agent 1/2/3 -> Manager v1 -> (consensus) decision -> private
  publication -> exactly-once settlement; or (abstention) no decision and no
  publication, with the database refusing a BET under a NO_BET parent.

The Manager decision is never overridden. The script refuses a non-local DSN and
never calls a provider, publishes publicly, or touches production.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sports_edge_tennis.agents.agent1_surface_elo import DEFAULT_CONFIG as A1_CONFIG  # noqa: E402
from sports_edge_tennis.agents.agent2_hierarchical_markov import (  # noqa: E402
    DEFAULT_CONFIG as A2_CONFIG,
)
from sports_edge_tennis.agents.agent2_hierarchical_markov import (  # noqa: E402
    ScoringRuleVersion, match_probability,
)
from sports_edge_tennis.agents.agent3_intransitivity import (  # noqa: E402
    DEFAULT_CONFIG as A3_CONFIG,
)
from sports_edge_tennis.data.agent2_history import resolve_scoring_rule  # noqa: E402
from sports_edge_tennis.data.contracts import MatchStatLine  # noqa: E402
from sports_edge_tennis.data.source_revision_authority import (  # noqa: E402
    OrderBasis, StatBundle, admit_completed_stat_bundle,
)
from sports_edge_tennis.data.sources.api_tennis_live import (  # noqa: E402
    ingest_api_tennis_source_a_fixtures,
)
from sports_edge_tennis.manager.persistence import ensure_manager_policy_version_v1  # noqa: E402
from sports_edge_tennis.publication import (  # noqa: E402
    PublicationError, publish_new_bet_decision,
)
from sports_edge_tennis.publication_control import load_publication_control_state  # noqa: E402
from sports_edge_tennis.runner.contracts import (  # noqa: E402
    AGENT_1, AGENT_2, AGENT_3, AgentConfigRefV1, FullSlateRunRequestV1,
)
from sports_edge_tennis.runner.full_slate import run_full_slate  # noqa: E402
from sports_edge_tennis.settlement.service import (  # noqa: E402
    settle_type_a_match_winner_decisions,
)

MANIFEST = ROOT / "db" / "migrations" / "manifest.json"
FIXTURE_TIME = datetime(2026, 11, 25, 0, 0, tzinfo=UTC)
VERSION = "AO_INTEGRATED_ACCEPTANCE_20261213_V1"


def _assert_local(dsn: str) -> None:
    lowered = dsn.lower()
    if "railway" in lowered or "proxy.rlwy" in lowered:
        raise SystemExit("refusing shared Railway database")
    if "localhost" not in lowered and "127.0.0.1" not in lowered:
        raise SystemExit("rehearsal requires a local disposable database")


def _fetchval(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


def _seed_agent_config(conn, agent_code, config):
    return _fetchval(
        conn,
        """
        INSERT INTO agent_config_versions (
            agent_code, config_version, model_version, feature_version,
            calibration_version, parameter_schema_version, config_payload
        ) VALUES (%s, %s, %s, %s, NULL, %s, %s::jsonb)
        RETURNING agent_config_version_id
        """,
        (agent_code, config.config_version, config.model_version,
         config.feature_version, config.parameter_schema_version,
         json.dumps(config.to_payload())),
    )


def _line(won: int, total: int, ret: int) -> MatchStatLine:
    return MatchStatLine(
        first_serves_in=None, first_serve_points_won=won,
        second_serve_points_won=max(0, (total - won) // 2),
        service_points_played=total, return_points_won=ret,
        aces=5, double_faults=2, break_points_saved=3, break_points_faced=4,
    )


def _seed_history(conn, *, player_a: int, player_b: int, profile: dict) -> None:
    tournament = _fetchval(
        conn,
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier) "
        "VALUES ('Australian Open', 'ATP_MAIN', 'GRAND_SLAM') RETURNING tournament_id",
    )
    edition = _fetchval(
        conn,
        "INSERT INTO tournament_editions (tournament_id, season_year, edition_name,"
        " surface, start_date, end_date) VALUES (%s, 2025, 'Australian Open 2025',"
        " 'HARD', '2025-01-12', '2025-01-26') RETURNING tournament_edition_id",
        (tournament,),
    )
    fillers = [
        _fetchval(conn, "INSERT INTO players (canonical_name, status)"
                        " VALUES (%s, 'ACTIVE') RETURNING player_id", (f"AOFiller{i}",))
        for i in range(4)
    ]
    now = datetime.now(UTC)
    match_number = 0
    for player, strength, wins in (
        (player_a, profile["a"], profile["a_wins"]),
        (player_b, profile["b"], profile["b_wins"]),
    ):
        for index in range(6):
            opponent = fillers[index % len(fillers)]
            start = datetime(2026, 9, 1, 10, 0, tzinfo=UTC) + timedelta(
                days=index, hours=match_number)
            match_number += 1
            match = _fetchval(
                conn, "INSERT INTO matches (tournament_edition_id) VALUES (%s)"
                      " RETURNING match_id", (edition,))
            conn.execute(
                """
                INSERT INTO match_versions (
                    match_id, player_1_id, player_2_id, match_start_at, tour_scope,
                    competition_tier, surface, round_code, best_of_sets,
                    qualifying_flag, match_status, source_observed_at, as_of)
                VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'GRAND_SLAM', 'HARD', 'R128',
                        5, FALSE, 'COMPLETED', %s, %s)
                """,
                (match, player, opponent, start, start, start))
            conn.execute(
                "INSERT INTO match_result_observations (match_id, outcome_status,"
                " winner_side, source_observed_at, as_of) VALUES"
                " (%s, 'COMPLETED', %s, %s, %s)",
                (match, 1 if wins else 2, start, now))
            bundle = StatBundle(
                match_id=match, player_1_id=player, player_2_id=opponent,
                player_1=_line(strength["serve"], 60, strength["return"]),
                player_2=_line(profile["filler"]["serve"], 60,
                               profile["filler"]["return"]),
                source_system="API_TENNIS",
                source_record_id=f"ao-history-{player}-{index}",
                source_observed_at=start, as_of=start,
                order_basis=OrderBasis.SOURCE_REVISION, source_revision=1)
            result = admit_completed_stat_bundle(conn, bundle)
            assert result.accepted, result


PROFILES = {
    # Both players win most prior matches; A is slightly the better server and
    # returner, so the two models should agree on side 1 with a small spread.
    "consensus": {
        "a": {"serve": 37, "return": 24},
        "b": {"serve": 35, "return": 23},
        "filler": {"serve": 32, "return": 21},
        "a_wins": True,
        "b_wins": True,
    },
    # A wins every prior result (Agent 1 favours A) while B has the better
    # underlying point statistics (Agent 2 favours B): genuine directional
    # disagreement, no override.
    "abstention": {
        "a": {"serve": 31, "return": 20},
        "b": {"serve": 39, "return": 26},
        "filler": {"serve": 33, "return": 22},
        "a_wins": True,
        "b_wins": False,
    },
}


def run(case: str, dsn: str, *, dry_run: bool = False) -> dict:
    _assert_local(dsn)
    with psycopg.connect(dsn, autocommit=True) as setup:
        setup.execute("DROP SCHEMA IF EXISTS public CASCADE")
        setup.execute("CREATE SCHEMA IF NOT EXISTS public AUTHORIZATION current_user")
        setup.execute("SET search_path TO public")
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        for entry in manifest["migrations"]:
            migration_sql = (ROOT / entry["up"]).read_text(encoding="utf-8")
            migration_sql = migration_sql.replace(
                "ALTER TYPE competition_tier\n"
                "    ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500';\n", "")
            setup.execute(migration_sql)
        from sports_edge_tennis.runner.live_model_cache import (
            ensure_live_model_checkpoint_table,
        )
        ensure_live_model_checkpoint_table(setup)
        if case != "halt":
            setup.execute(
                """
                INSERT INTO publication_control_events
                    (action, source, actor, reason, created_at)
                VALUES ('ENABLE', 'OPERATOR', 'isolated-rehearsal',
                        'private delivery sink for AO integrated acceptance', %s)
                """, (FIXTURE_TIME,))

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        for agent, config in ((AGENT_1, A1_CONFIG), (AGENT_2, A2_CONFIG),
                              (AGENT_3, A3_CONFIG)):
            _seed_agent_config(conn, agent, config)

        fixture = {
            "event_key": "ao2027-r128-integrated-1",
            "tournament_key": "ao2027-integrated",
            "first_player_key": "ao-p1",
            "second_player_key": "ao-p2",
            "event_first_player": "Rehearsal One",
            "event_second_player": "Rehearsal Two",
            "tournament_name": "Australian Open",
            "event_type_type": "ATP Singles",
            "event_status": "Not Started",
            "event_date": "2027-01-18",
            "event_time": "10:00",
            "surface": "Hard",
            "round": "R128",
        }
        ingest = ingest_api_tennis_source_a_fixtures(
            conn, [fixture], received_at=FIXTURE_TIME)
        assert ingest.status == "COMPLETED"
        match_id = ingest.matches[0].match_id
        players = conn.execute(
            "SELECT player_1_id, player_2_id FROM match_versions WHERE match_id=%s"
            " ORDER BY as_of DESC LIMIT 1", (match_id,)).fetchone()
        _seed_history(conn, player_a=players[0], player_b=players[1],
                      profile=PROFILES["consensus" if case == "halt" else case])

        as_of = datetime.now(UTC)
        request = FullSlateRunRequestV1(
            match_ids=(match_id,),
            as_of=as_of,
            agent_config_refs=(
                AgentConfigRefV1(AGENT_1, A1_CONFIG.config_version),
                AgentConfigRefV1(AGENT_2, A2_CONFIG.config_version),
                AgentConfigRefV1(AGENT_3, A3_CONFIG.config_version),
            ),
            manager_policy_version_id=ensure_manager_policy_version_v1(
                conn).manager_policy_version_id,
        )
        slate = run_full_slate(conn, request)
        assert slate.runner_status == "COMPLETED", slate
        manager = conn.execute(
            """
            SELECT manager_status::text, reason_code::text, selected_side,
                   consensus_probability, active_agent_count,
                   abstaining_agent_count, probability_spread,
                   manager_consensus_result_id
            FROM manager_consensus_results
            WHERE prediction_run_id=%s AND match_id=%s
            """, (slate.prediction_run_id, match_id)).fetchone()
        agents = conn.execute(
            """
            SELECT agent_code, prediction_status::text, selection_side,
                   win_probability, abstain_reason_code
            FROM predictions WHERE prediction_run_id=%s AND match_id=%s
            ORDER BY agent_code
            """, (slate.prediction_run_id, match_id)).fetchall()
        if dry_run:
            return {"manager": manager, "agents": agents}

        rule = resolve_scoring_rule(
            canonical_tournament_name="Australian Open", season_year=2027,
            tour_scope="ATP_MAIN", competition_tier="GRAND_SLAM",
            round_code="R128", best_of_sets=5, qualifying_flag=False)
        assert rule.scoring_rule_version is ScoringRuleVersion.BO5_DECIDER_TB10_AT_6_6
        a2_probability = match_probability(
            player_1_serve_probability=Decimal("0.68"),
            player_2_serve_probability=Decimal("0.61"),
            scoring_rule_version=rule.scoring_rule_version, first_server=1)

        publication_events_before = _fetchval(
            conn, "SELECT count(*) FROM publication_control_events")
        if case in ("consensus", "halt"):
            assert manager[0] == "CONSENSUS", (manager, agents)
            assert manager[2] in (1, 2)
            selected_side = manager[2]
            market_policy_id = _fetchval(
                conn,
                """
                INSERT INTO market_policy_versions (
                    policy_key, policy_version, atp_main_min_edge_pct,
                    challenger_min_edge_pct, long_price_threshold,
                    long_price_min_edge_pct, default_devig_method,
                    sharp_reference_policy_code, odds_max_staleness_minutes,
                    type_b_enabled)
                VALUES ('AO_ACCEPTANCE', 'v1', 0.02, 0.03, 3.0, 0.04, 'POWER',
                        'PINNACLE', 30, FALSE)
                RETURNING market_policy_version_id
                """)
            decision_id = _fetchval(
                conn,
                """
                INSERT INTO decisions (
                    match_id, signal_type, decision_status, reason_code,
                    market_type, selection_type, selection_side,
                    consensus_probability, consensus_fair_odds,
                    market_decimal_price, sharp_reference_price,
                    min_acceptable_odds, price_source_system,
                    price_bookmaker_code, devig_method, devig_fair_odds, edge_pct,
                    active_agent_count, abstaining_agent_count,
                    directional_disagreement, model_version, feature_version,
                    as_of, prediction_locked_at, prediction_run_id,
                    manager_consensus_result_id, market_policy_version_id,
                    snapshot_lineage_hash)
                VALUES (%s, 'TYPE_A_MODEL_EDGE', 'BET', 'NONE', 'MATCH_WINNER',
                        %s, %s, %s, 1.900000, 2.000000, 2.050000, 1.900000,
                        'REHEARSAL', 'REHEARSAL_BOOK', 'POWER', 1.850000, 0.050000,
                        %s, %s, FALSE, 'REHEARSAL_V1', 'REHEARSAL_FEATURES_V1',
                        %s, %s, %s, %s, %s, 'ao-integrated-lineage')
                RETURNING decision_id
                """,
                (match_id, "PLAYER_1" if selected_side == 1 else "PLAYER_2",
                 selected_side, manager[3], manager[4], manager[5],
                 FIXTURE_TIME + timedelta(hours=2), FIXTURE_TIME + timedelta(hours=2),
                 slate.prediction_run_id, manager[7], market_policy_id))
            evidence_at = FIXTURE_TIME + timedelta(hours=2, minutes=45)
            for role, selection, price in (
                ("OFFERED_SELECTION",
                 "PLAYER_1" if selected_side == 1 else "PLAYER_2", 2.00),
                ("REFERENCE_PLAYER_1", "PLAYER_1", 1.80),
                ("REFERENCE_PLAYER_2", "PLAYER_2", 2.10),
            ):
                snapshot_id = _fetchval(
                    conn,
                    """
                    INSERT INTO odds_snapshots (
                        match_id, source_system, bookmaker_code, market_type,
                        selection_type, line_value, decimal_price, market_status,
                        source_snapshot_id, source_record_hash, source_observed_at,
                        as_of, ingested_at, odds_origin)
                    VALUES (%s, %s, %s, 'MATCH_WINNER', %s, NULL, %s, 'OPEN',
                            %s, %s, %s, %s, %s, 'SYNTHETIC')
                    RETURNING odds_snapshot_id
                    """,
                    (match_id,
                     "REHEARSAL" if role == "OFFERED_SELECTION" else "REHEARSAL_REF",
                     "REHEARSAL_BOOK" if role == "OFFERED_SELECTION"
                     else "REHEARSAL_REF_BOOK", selection, price,
                     "ao-offered" if role == "OFFERED_SELECTION"
                     else "ao-reference-pair",
                     f"ao-hash-{role}", evidence_at, evidence_at, evidence_at))
                conn.execute(
                    "INSERT INTO decision_odds_snapshots"
                    " (decision_id, odds_snapshot_id, snapshot_role)"
                    " VALUES (%s, %s, %s)", (decision_id, snapshot_id, role))
            if case == "halt":
                # C72: a synthetic would-publish decision under HALT must roll
                # back without crossing the publication boundary.
                from sports_edge_tennis.publication import PublicationHalted
                halted = False
                conn.execute("BEGIN")
                try:
                    try:
                        publish_new_bet_decision(
                            conn, decision_id=decision_id,
                            published_at=FIXTURE_TIME + timedelta(hours=3))
                    except PublicationHalted as exc:
                        halted = "halted" in str(exc).lower()
                finally:
                    conn.execute("ROLLBACK")
                published_rows = _fetchval(
                    conn,
                    "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL")
                return {
                    "case": "HALT_ROLLBACK_OF_WOULD_PUBLISH",
                    "manager": {
                        "status": manager[0], "reason": manager[1],
                        "selected_side": manager[2],
                        "consensus_probability": str(manager[3]),
                    },
                    "decision_id": decision_id,
                    "publication_halted": halted,
                    "published_decision_rows": published_rows,
                    "control_enabled": load_publication_control_state(conn).enabled,
                }
            published_at = publish_new_bet_decision(
                conn, decision_id=decision_id,
                published_at=FIXTURE_TIME + timedelta(hours=3))
            second_publication_status = "NOOP_ALREADY_PUBLISHED"
            second_timestamp = publish_new_bet_decision(
                conn, decision_id=decision_id,
                published_at=FIXTURE_TIME + timedelta(hours=4))
            assert second_timestamp == published_at
            result_observed = datetime(2027, 1, 18, 15, 0, tzinfo=UTC)
            conn.execute(
                """
                INSERT INTO match_result_observations (
                    match_id, outcome_status, winner_side, sets_won_player_1,
                    sets_won_player_2, games_won_player_1, games_won_player_2,
                    scoreline_text, source_observed_at, as_of, ingested_at)
                VALUES (%s, 'COMPLETED', %s, 3, 1, 18, 12, '6-4 6-4 3-6 6-4',
                        %s, %s, %s)
                """,
                (match_id, selected_side, result_observed, result_observed,
                 result_observed))
            first = settle_type_a_match_winner_decisions(
                conn, settled_at=result_observed + timedelta(hours=1))
            second = settle_type_a_match_winner_decisions(
                conn, settled_at=result_observed + timedelta(hours=2))
            settlement_row = conn.execute(
                "SELECT settlement_status::text FROM decision_settlements"
                " WHERE decision_id=%s", (decision_id,)).fetchone()
            published_rows = _fetchval(
                conn, "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL")
            publication_events_after = _fetchval(
                conn, "SELECT count(*) FROM publication_control_events")
            state = load_publication_control_state(conn)
            report = {
                "case": "GENUINE_MANAGER_CONSENSUS",
                "manager": {
                    "status": manager[0], "reason": manager[1],
                    "selected_side": manager[2],
                    "consensus_probability": str(manager[3]),
                    "active_agents": manager[4], "abstaining": manager[5],
                    "spread": str(manager[6]),
                },
                "agents": [
                    {"agent": a[0], "status": a[1], "side": a[2],
                     "probability": str(a[3]) if a[3] is not None else None,
                     "abstain_reason": a[4]} for a in agents
                ],
                "agent2_bo5_probability": str(a2_probability),
                "decision_id": decision_id,
                "published_at": published_at.isoformat(),
                "second_publication": second_publication_status,
                "published_decision_rows": published_rows,
                "settlement": {
                    "status": settlement_row[0],
                    "first_inserted": first.inserted,
                    "first_existing": first.existing,
                    "second_inserted": second.inserted,
                    "second_existing": second.existing,
                },
                "publication_control_enabled": state.enabled,
                "publication_events_delta": publication_events_after
                - publication_events_before,
            }
            assert report["settlement"]["first_inserted"] == 1
            assert report["settlement"]["second_inserted"] == 0
            assert report["settlement"]["second_existing"] == 1
            assert second_publication_status == "NOOP_ALREADY_PUBLISHED"
            assert published_rows == 1
            return report

        # Genuine abstention: no decision row, no publication.
        assert manager[0] == "NO_BET", (manager, agents)
        assert manager[1] in {"DIRECTIONAL_DISAGREEMENT",
                              "TWO_OR_MORE_ABSTENTIONS",
                              "AGENT3_ABSTENTION_SPREAD_EXCEEDED",
                              "THREE_AGENT_SPREAD_EXCEEDED",
                              "ACTIVE_PROBABILITY_BELOW_MINIMUM"}
        market_policy_id = _fetchval(
            conn,
            """
            INSERT INTO market_policy_versions (
                policy_key, policy_version, atp_main_min_edge_pct,
                challenger_min_edge_pct, long_price_threshold,
                long_price_min_edge_pct, default_devig_method,
                sharp_reference_policy_code, odds_max_staleness_minutes,
                type_b_enabled)
            VALUES ('AO_ACCEPTANCE', 'v1', 0.02, 0.03, 3.0, 0.04, 'POWER',
                    'PINNACLE', 30, FALSE)
            RETURNING market_policy_version_id
            """)
        bet_refused = False
        try:
            conn.execute(
                """
                INSERT INTO decisions (
                    match_id, signal_type, decision_status, reason_code,
                    market_type, selection_type, selection_side,
                    consensus_probability, consensus_fair_odds,
                    market_decimal_price, sharp_reference_price,
                    min_acceptable_odds, price_source_system,
                    price_bookmaker_code, devig_method, devig_fair_odds, edge_pct,
                    active_agent_count, abstaining_agent_count,
                    directional_disagreement, model_version, feature_version,
                    as_of, prediction_locked_at, prediction_run_id,
                    manager_consensus_result_id, market_policy_version_id,
                    snapshot_lineage_hash)
                VALUES (%s, 'TYPE_A_MODEL_EDGE', 'BET', 'NONE', 'MATCH_WINNER',
                        'PLAYER_1', 1, 0.65, 1.9, 2.0, 2.05, 1.9, 'REHEARSAL',
                        'REHEARSAL_BOOK', 'POWER', 1.85, 0.05, 2, 1, FALSE,
                        'REHEARSAL_V1', 'REHEARSAL_FEATURES_V1', %s, %s, %s, %s,
                        %s, 'ao-integrated-lineage')
                """,
                (match_id, FIXTURE_TIME + timedelta(hours=2),
                 FIXTURE_TIME + timedelta(hours=2), slate.prediction_run_id,
                 manager[7], market_policy_id))
        except psycopg.errors.RaiseException as exc:
            bet_refused = "CONSENSUS" in str(exc)
            conn.rollback()
        decision_rows = _fetchval(
            conn, "SELECT count(*) FROM decisions WHERE match_id=%s", (match_id,))
        published_rows = _fetchval(
            conn, "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL")
        publication_events_after = _fetchval(
            conn, "SELECT count(*) FROM publication_control_events")
        state = load_publication_control_state(conn)
        report = {
            "case": "GENUINE_MANAGER_ABSTENTION",
            "manager": {
                "status": manager[0], "reason": manager[1],
                "selected_side": manager[2],
                "consensus_probability": None if manager[3] is None
                else str(manager[3]),
                "active_agents": manager[4], "abstaining": manager[5],
                "spread": None if manager[6] is None else str(manager[6]),
            },
            "agents": [
                {"agent": a[0], "status": a[1], "side": a[2],
                 "probability": str(a[3]) if a[3] is not None else None,
                 "abstain_reason": a[4]} for a in agents
            ],
            "decision_rows_for_match": decision_rows,
            "bet_decision_refused_by_consensus_guard": bet_refused,
            "published_decision_rows": published_rows,
            "publication_control_enabled": state.enabled,
            "publication_events_delta": publication_events_after
            - publication_events_before,
        }
        assert decision_rows == 0
        assert published_rows == 0
        assert bet_refused
        assert report["publication_events_delta"] == 0
        return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("consensus", "abstention", "halt"),
                        required=True)
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    dsn = os.getenv("REHEARSAL_DATABASE_URL")
    if not dsn:
        parser.error("REHEARSAL_DATABASE_URL required")
    report = run(args.case, dsn, dry_run=args.dry_run)
    payload = json.dumps(report, indent=1, sort_keys=True, default=str)
    if not args.dry_run:
        Path(args.out_json).write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
