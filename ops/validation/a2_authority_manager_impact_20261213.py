"""Controlled Agent 2 / Manager impact of the source-stat authority (local PG).

Runs the actual history loader, the actual Agent 2 model and the actual Manager
v1 consensus function against a disposable PostgreSQL database. Every input is
synthetic and labelled as such; the purpose is to measure how a real accepted
stat correction propagates through history, the shared population prior, the
cache checkpoint and the Manager decision.

No production data, provider call, publication or spend is used.
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sports_edge_tennis.agents.agent2_hierarchical_markov import (  # noqa: E402
    PredictionRequest,
    ScoringRuleVersion,
    predict,
)
from sports_edge_tennis.data.contracts import MatchStatLine  # noqa: E402
from sports_edge_tennis.data.prediction_persistence import (  # noqa: E402
    PersistedPredictiveAgentPrediction,
)
from sports_edge_tennis.data.source_revision_authority import (  # noqa: E402
    AdmissionClassification,
    OrderBasis,
    StatBundle,
    admit_completed_stat_bundle,
)
from sports_edge_tennis.manager.consensus import evaluate_consensus  # noqa: E402
from sports_edge_tennis.manager.contracts import ManagerPolicyV1  # noqa: E402
from sports_edge_tennis.runner.inputs import (  # noqa: E402
    _agent2_full_snapshot,
    _player_state,
    _population_prior,
    build_agent2_history_snapshot,
)

DSN_ENV = os.environ.get("A2_IMPACT_DSN") or os.environ.get("TEST_POSTGRES_DSN")
ADMIN_DSN = os.environ.get("A2_IMPACT_ADMIN_DSN") or (
    "postgresql://postgres@127.0.0.1:55441/postgres")
DB_NAME = "a2_impact"
EVID = Path(r"C:\dev\private-evidence\execution_20261213")

POLICY = None  # loaded from the applied migration rows in main()


def _load_policy(conn) -> ManagerPolicyV1:
    row = conn.execute(
        "SELECT manager_policy_version_id, policy_key, policy_version,"
        " allow_agent3_abstention, three_agent_max_probability_spread,"
        " agent3_abstention_max_probability_spread, min_active_agent_probability"
        " FROM manager_policy_versions WHERE manager_policy_version_id = 1"
    ).fetchone()
    return ManagerPolicyV1(
        manager_policy_version_id=row[0], policy_key=row[1], policy_version=row[2],
        three_agent_max_probability_spread=Decimal(str(row[4])),
        agent3_abstention_max_probability_spread=Decimal(str(row[5])),
        min_active_agent_probability=Decimal(str(row[6])),
        allow_agent3_abstention=row[3],
    )


def _line(won: int, total: int, ret: int) -> MatchStatLine:
    return MatchStatLine(
        first_serves_in=None, first_serve_points_won=won,
        second_serve_points_won=max(0, (total - won) // 2),
        service_points_played=total, return_points_won=ret,
        aces=5, double_faults=2, break_points_saved=3, break_points_faced=4,
    )


def _reset_database() -> str:
    with psycopg.connect(ADMIN_DSN, autocommit=True) as admin:
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s", (DB_NAME,))
        admin.execute(f'DROP DATABASE IF EXISTS "{DB_NAME}"')
        admin.execute(f'CREATE DATABASE "{DB_NAME}"')
    dsn = f"postgresql://postgres@127.0.0.1:55441/{DB_NAME}"
    manifest = json.loads(
        (ROOT / "db/migrations/manifest.json").read_text(encoding="utf-8"))
    with psycopg.connect(dsn, autocommit=True) as conn:
        for entry in manifest["migrations"]:
            conn.execute((ROOT / entry["up"]).read_text(encoding="utf-8"))
        # The derived checkpoint table is owner-provisioned, not a migration;
        # provision it here exactly as the test harness does.
        from sports_edge_tennis.runner.live_model_cache import _CHECKPOINT_DDL
        conn.execute(_CHECKPOINT_DDL)
    return dsn


def _seed(conn) -> dict:
    tournament = conn.execute(
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier) "
        "VALUES ('Rotterdam', 'ATP_MAIN', 'ATP_500') RETURNING tournament_id"
    ).fetchone()[0]
    edition = conn.execute(
        "INSERT INTO tournament_editions (tournament_id, season_year, edition_name,"
        " surface, start_date, end_date) VALUES (%s, 2026, 'Impact 2026', 'HARD',"
        " '2026-09-01', '2026-09-30') RETURNING tournament_edition_id",
        (tournament,),
    ).fetchone()[0]
    names = ["Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"]
    players = {
        name: conn.execute(
            "INSERT INTO players (canonical_name, status) VALUES (%s, 'ACTIVE')"
            " RETURNING player_id", (name,)).fetchone()[0]
        for name in names
    }
    return {"edition": edition, "players": players}


def _add_match(conn, *, edition, p1, p2, start, status="COMPLETED"):
    match = conn.execute(
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition,)).fetchone()[0]
    version = conn.execute(
        """
        INSERT INTO match_versions (
            match_id, player_1_id, player_2_id, match_start_at, tour_scope,
            competition_tier, surface, round_code, best_of_sets, qualifying_flag,
            match_status, source_observed_at, as_of)
        VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_500', 'HARD', 'R32', 3, FALSE,
                %s, %s, %s) RETURNING match_version_id
        """,
        (match, p1, p2, start, status, start, start)).fetchone()[0]
    return match, version


def _complete(conn, *, edition, p1, p2, start, p1_won, p1_ret, record):
    match, _ = _add_match(conn, edition=edition, p1=p1, p2=p2, start=start)
    conn.execute(
        "INSERT INTO match_result_observations (match_id, outcome_status,"
        " winner_side, source_observed_at, as_of) VALUES (%s, 'COMPLETED', 1, %s, %s)",
        (match, start, start))
    bundle = StatBundle(
        match_id=match, player_1_id=p1, player_2_id=p2,
        player_1=_line(p1_won, 60, p1_ret),
        player_2=_line(60 - p1_won - 6, 58, 60 - p1_ret - 4),
        source_system="API_TENNIS", source_record_id=record,
        source_observed_at=start, as_of=start,
        order_basis=OrderBasis.SOURCE_REVISION, source_revision=1)
    result = admit_completed_stat_bundle(conn, bundle)
    assert result.classification is AdmissionClassification.INITIAL_ACCEPTANCE, result
    return match, bundle


def _predict_for(conn, snapshot, *, p1, p2, as_of):
    request = PredictionRequest(
        player_1_id=p1, player_2_id=p2, surface="HARD",
        tour_scope="ATP_MAIN", competition_tier="ATP_TOUR", best_of_sets=3,
        scoring_rule_version=ScoringRuleVersion.BO3_TB7_ALL_SETS,
        player_1_state=_player_state(snapshot, p1, "HARD"),
        player_2_state=_player_state(snapshot, p2, "HARD"),
        population_prior_state=_population_prior(snapshot, "HARD", "ATP_MAIN"),
        as_of=as_of,
    )
    return predict(request)


def _manager(a2_result, *, as_of):
    def pred(agent, status, side, probability, representation):
        return PersistedPredictiveAgentPrediction(
            prediction_id=1, prediction_run_id=1, match_id=1, agent_code=agent,
            prediction_status=status, selection_side=side,
            win_probability=None if probability is None else Decimal(str(probability)),
            probability_representation=representation,
            model_version="controlled", feature_version="controlled",
            config_version="controlled", parameter_schema_version="controlled",
            agent_config_version_id=1, as_of=as_of)

    rows = [
        pred("AGENT_1_SURFACE_ELO", "PREDICTED", 1, "0.660000",
             "agent1_raw_probability_v1"),
        pred("AGENT_2_HIERARCHICAL_MARKOV", a2_result.prediction_status,
             a2_result.selection_side, a2_result.win_probability,
             None if a2_result.win_probability is None
             else "agent2_raw_probability_v1"),
        pred("AGENT_3_INTRANSITIVITY", "ABSTAINED", None, None, None),
    ]
    result = evaluate_consensus(
        rows, match_id=1, prediction_run_id=1, policy=POLICY, as_of=as_of)
    return {
        "status": result.manager_status,
        "side": result.selected_side,
        "reason": result.reason_code,
        "probability": None if result.consensus_probability is None
        else str(result.consensus_probability),
    }


def main() -> None:
    dsn = _reset_database()
    EVID.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(dsn, autocommit=True) as conn:
        global POLICY
        POLICY = _load_policy(conn)
        seeded = _seed(conn)
        edition = seeded["edition"]
        players = seeded["players"]
        alpha = players["Alpha"]
        bravo = players["Bravo"]
        charlie = players["Charlie"]
        delta = players["Delta"]

        base = datetime(2026, 9, 1, 10, 0, tzinfo=UTC)
        prior = {}
        for index in range(8):
            start = base + timedelta(days=index)
            prior[("A", index)] = _complete(
                conn, edition=edition, p1=alpha, p2=charlie if index % 2 else delta,
                start=start, p1_won=43, p1_ret=27,
                record=f"alpha-{index}")
            prior[("B", index)] = _complete(
                conn, edition=edition, p1=bravo, p2=delta if index % 2 else charlie,
                start=start + timedelta(hours=2), p1_won=37, p1_ret=24,
                record=f"bravo-{index}")
            prior[("C", index)] = _complete(
                conn, edition=edition, p1=charlie, p2=players["Echo"],
                start=start + timedelta(hours=4), p1_won=36, p1_ret=24,
                record=f"charlie-{index}")
            prior[("D", index)] = _complete(
                conn, edition=edition, p1=delta, p2=players["Foxtrot"],
                start=start + timedelta(hours=6), p1_won=35, p1_ret=23,
                record=f"delta-{index}")

        target_ab, _ = _add_match(
            conn, edition=edition, p1=alpha, p2=bravo,
            start=datetime(2026, 9, 20, 10, 0, tzinfo=UTC), status="SCHEDULED")
        target_cd, _ = _add_match(
            conn, edition=edition, p1=charlie, p2=delta,
            start=datetime(2026, 9, 20, 12, 0, tzinfo=UTC), status="SCHEDULED")

        cutoff = datetime.now(UTC) + timedelta(minutes=1)
        snapshot_before = build_agent2_history_snapshot(conn, cutoff)
        pop_before = snapshot_before.population
        ab_before = _predict_for(conn, snapshot_before, p1=alpha, p2=bravo, as_of=cutoff)
        cd_before = _predict_for(conn, snapshot_before, p1=charlie, p2=delta, as_of=cutoff)
        mgr_ab_before = _manager(ab_before, as_of=cutoff)
        mgr_cd_before = _manager(cd_before, as_of=cutoff)
        alpha_state_before = _player_state(snapshot_before, alpha, "HARD")

        # Accepted correction to Alpha's most recent prior match (same provider
        # record, strictly newer source revision).
        corrected_match, corrected_bundle = prior[("A", 7)]
        revision_two = StatBundle(
            match_id=corrected_match,
            player_1_id=corrected_bundle.player_1_id,
            player_2_id=corrected_bundle.player_2_id,
            player_1=_line(52, 60, 27),
            player_2=_line(2, 58, 27),
            source_system="API_TENNIS",
            source_record_id="alpha-7",
            source_observed_at=corrected_bundle.source_observed_at,
            as_of=datetime.now(UTC),
            order_basis=OrderBasis.SOURCE_REVISION,
            source_revision=2,
        )
        correction = admit_completed_stat_bundle(conn, revision_two)
        assert correction.classification is AdmissionClassification.ACCEPTED_CORRECTION

        cutoff_after = datetime.now(UTC) + timedelta(minutes=2)
        snapshot_after = build_agent2_history_snapshot(conn, cutoff_after)
        full_after, _ = _agent2_full_snapshot(conn, cutoff_after)
        parity = (
            snapshot_after.population == full_after.population
            and snapshot_after.players[alpha].prior_usable_matches
            == full_after.players[alpha].prior_usable_matches
        )
        ab_after = _predict_for(conn, snapshot_after, p1=alpha, p2=bravo, as_of=cutoff_after)
        cd_after = _predict_for(conn, snapshot_after, p1=charlie, p2=delta, as_of=cutoff_after)
        mgr_ab_after = _manager(ab_after, as_of=cutoff_after)
        mgr_cd_after = _manager(cd_after, as_of=cutoff_after)
        alpha_state_after = _player_state(snapshot_after, alpha, "HARD")

        # A local-clock conflicting receipt contests a further prior match; the
        # contested statistics must then leave history and the population prior.
        contested_match, contested_bundle = prior[("B", 7)]
        contested = admit_completed_stat_bundle(conn, StatBundle(
            match_id=contested_match,
            player_1_id=contested_bundle.player_1_id,
            player_2_id=contested_bundle.player_2_id,
            player_1=_line(45, 60, 24),
            player_2=_line(9, 58, 20),
            source_system="API_TENNIS",
            source_record_id="bravo-7",
            source_observed_at=datetime.now(UTC),
            as_of=datetime.now(UTC),
            order_basis=OrderBasis.LOCAL_RECEIPT,
        ))
        cutoff_contest = datetime.now(UTC) + timedelta(minutes=3)
        snapshot_contest = build_agent2_history_snapshot(conn, cutoff_contest)
        ab_contest = _predict_for(
            conn, snapshot_contest, p1=alpha, p2=bravo, as_of=cutoff_contest)
        mgr_ab_contest = _manager(ab_contest, as_of=cutoff_contest)
        bravo_before = _player_state(snapshot_after, bravo, "HARD")
        bravo_contest = _player_state(snapshot_contest, bravo, "HARD")

        def as_float(value):
            return None if value is None else float(value)

        out = {
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "disposition": "CONTROLLED_SYNTHETIC_MEASUREMENT",
            "database": {
                "server_version": conn.execute("SHOW server_version").fetchone()[0],
                "dsn_role": "local disposable superuser",
                "production_data": False,
            },
            "fixtures": {
                "corrected": {
                    "match_id": corrected_match,
                    "classification": correction.classification.value,
                    "revision": correction.accepted_revision,
                },
                "contested": {
                    "match_id": contested_match,
                    "classification": contested.classification.value,
                    "reason": contested.detail.get("reason"),
                },
                "target_ab": target_ab,
                "target_cd": target_cd,
            },
            "history_recomputation": {
                "alpha_prior_matches_before": alpha_state_before.prior_usable_matches,
                "alpha_prior_matches_after": alpha_state_after.prior_usable_matches,
                "alpha_overall_serve_points_before": (
                    alpha_state_before.overall_serve_points_played),
                "alpha_overall_serve_points_after": (
                    alpha_state_after.overall_serve_points_played),
                "bravo_prior_matches_before_contest": bravo_before.prior_usable_matches,
                "bravo_prior_matches_after_contest": bravo_contest.prior_usable_matches,
                "population_prior_before": {k: str(v) for k, v in dataclasses.asdict(pop_before).items()},
                "population_prior_after": {
                    k: str(v) for k, v in dataclasses.asdict(
                        snapshot_after.population).items()},
                "cache_checkpoint_equals_full_rebuild": parity,
            },
            "agent2_probability": {
                "ab_before": as_float(ab_before.win_probability),
                "ab_after": as_float(ab_after.win_probability),
                "ab_after_contest": as_float(ab_contest.win_probability),
                "cd_unrelated_before": as_float(cd_before.win_probability),
                "cd_unrelated_after": as_float(cd_after.win_probability),
                "ab_side_before": ab_before.selection_side,
                "ab_side_after": ab_after.selection_side,
                "ab_side_after_contest": ab_contest.selection_side,
            },
            "manager_v1": {
                "ab_before": mgr_ab_before,
                "ab_after": mgr_ab_after,
                "ab_after_contest": mgr_ab_contest,
                "cd_unrelated_before": mgr_cd_before,
                "cd_unrelated_after": mgr_cd_after,
                "ab_changed": mgr_ab_before != mgr_ab_after,
                "ab_changed_after_contest": mgr_ab_after != mgr_ab_contest,
                "unrelated_changed": mgr_cd_before != mgr_cd_after,
            },
            "invalidation": {
                "correction_generations": correction.generations,
                "contest_generations": contested.generations,
            },
        }
        out["manager_decisions_measured"] = 5
        out["manager_decisions_changed"] = sum(
            1 for flag in (out["manager_v1"]["ab_changed"],
                           out["manager_v1"]["ab_changed_after_contest"],
                           out["manager_v1"]["unrelated_changed"]) if flag)
        out["manager_decisions_unchanged"] = 5 - out["manager_decisions_changed"]
        out["manager_decisions_unknown"] = 0
        (EVID / "a2_authority_manager_impact_20261213.json").write_text(
            json.dumps(out, indent=1, default=str), encoding="utf-8")
        print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
