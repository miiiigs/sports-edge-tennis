from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from sports_edge_tennis.agents.agent1_surface_elo import (
    DEFAULT_CONFIG as A1_CONFIG,
)
from sports_edge_tennis.agents.agent2_hierarchical_markov import (
    DEFAULT_CONFIG as A2_CONFIG,
)
from sports_edge_tennis.agents.agent3_intransitivity import (
    DEFAULT_CONFIG as A3_CONFIG,
)
from sports_edge_tennis.manager.persistence import (
    ensure_manager_policy_version_current,
    ensure_manager_policy_version_v1,
)
from sports_edge_tennis.runner import (
    AgentConfigRefV1,
    FullSlateRunRequestV1,
    RunnerLifecycleError,
    RunnerRequestError,
    run_full_slate,
)
from sports_edge_tennis.runner.persistence import (
    mark_prediction_run_failed,
    persisted_counts,
)


A1 = "AGENT_1_SURFACE_ELO"
A2 = "AGENT_2_HIERARCHICAL_MARKOV"
A3 = "AGENT_3_INTRANSITIVITY"


def _utc(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 8, 23, hour, minute, tzinfo=timezone.utc)


def _fetchval(conn: psycopg.Connection, sql: str, params: tuple = ()) -> int:
    return conn.execute(sql, params).fetchone()[0]


def _insert_player(conn: psycopg.Connection, name: str) -> int:
    return _fetchval(conn, "INSERT INTO players (canonical_name) VALUES (%s) RETURNING player_id", (name,))


def _insert_scheduled_target(
    conn: psycopg.Connection,
    *,
    surface: str | None = "HARD",
    round_code: str | None = "R32",
    best_of_sets: int = 3,
    qualifying_flag: bool = False,
    match_status: str = "SCHEDULED",
    source_observed_at: datetime | None = None,
    as_of: datetime | None = None,
    ingested_at: datetime | None = None,
) -> dict:
    version_as_of = as_of or _utc(8, 0)
    version_source = source_observed_at or version_as_of
    p1 = _insert_player(conn, "Player One")
    p2 = _insert_player(conn, "Player Two")
    tournament_id = _fetchval(
        conn,
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier) VALUES ('Manager Open', 'ATP_MAIN', 'ATP_250') RETURNING tournament_id",
    )
    edition_id = _fetchval(
        conn,
        "INSERT INTO tournament_editions (tournament_id, season_year, edition_name) VALUES (%s, 2026, 'Manager Open 2026') RETURNING tournament_edition_id",
        (tournament_id,),
    )
    match_id = _fetchval(
        conn,
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition_id,),
    )
    match_version_id = _fetchval(
        conn,
        """
        INSERT INTO match_versions (
            match_id, player_1_id, player_2_id, match_start_at, tour_scope, competition_tier,
            surface, round_code, best_of_sets, qualifying_flag, match_status,
            source_observed_at, as_of, ingested_at
        )
        VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_250', %s, %s, %s, %s, %s, %s, %s, COALESCE(%s, now()))
        RETURNING match_version_id
        """,
        (
            match_id,
            p1,
            p2,
            version_as_of + timedelta(days=1),
            surface,
            round_code,
            best_of_sets,
            qualifying_flag,
            match_status,
            version_source,
            version_as_of,
            ingested_at,
        ),
    )
    return {"match_id": match_id, "match_version_id": match_version_id, "player_1_id": p1, "player_2_id": p2}


def _insert_agent_config(conn: psycopg.Connection, agent_code: str, config) -> int:
    return _fetchval(
        conn,
        """
        INSERT INTO agent_config_versions (
            agent_code, config_version, model_version, feature_version, calibration_version,
            parameter_schema_version, config_payload
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
        RETURNING agent_config_version_id
        """,
        (
            agent_code,
            config.config_version,
            config.model_version,
            config.feature_version,
            None,
            config.parameter_schema_version,
            json.dumps(config.to_payload()),
        ),
    )


def _insert_agent_config_raw(
    conn: psycopg.Connection,
    *,
    agent_code: str,
    config_version: str,
    model_version: str,
    feature_version: str,
    parameter_schema_version: str,
    calibration_version: str | None = None,
    payload: dict | None = None,
) -> int:
    return _fetchval(
        conn,
        """
        INSERT INTO agent_config_versions (
            agent_code, config_version, model_version, feature_version, calibration_version,
            parameter_schema_version, config_payload
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
        RETURNING agent_config_version_id
        """,
        (
            agent_code,
            config_version,
            model_version,
            feature_version,
            calibration_version,
            parameter_schema_version,
            json.dumps(payload if payload is not None else {"empty": True}),
        ),
    )


def _seed_configs(conn: psycopg.Connection) -> None:
    _insert_agent_config(conn, A1, A1_CONFIG)
    _insert_agent_config(conn, A2, A2_CONFIG)
    _insert_agent_config(conn, A3, A3_CONFIG)


def _request(conn: psycopg.Connection, *, match_ids, as_of=_utc(10, 0)) -> FullSlateRunRequestV1:
    return FullSlateRunRequestV1(
        match_ids=tuple(match_ids),
        as_of=as_of,
        agent_config_refs=(
            AgentConfigRefV1(A1, A1_CONFIG.config_version),
            AgentConfigRefV1(A2, A2_CONFIG.config_version),
            AgentConfigRefV1(A3, A3_CONFIG.config_version),
        ),
        manager_policy_version_id=ensure_manager_policy_version_v1(conn).manager_policy_version_id,
    )


def test_valid_one_target_full_slate(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db)
    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))

    assert outcome.runner_status == "COMPLETED"
    assert outcome.target_count == 1
    assert outcome.prediction_result_count == 3
    assert outcome.manager_result_count == 1

    run = db.execute(
        "SELECT run_status, prediction_finalized_at FROM prediction_runs WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()
    assert run[0] == "COMPLETED"
    assert run[1] is not None


def _insert_bo5_australian_open_target(conn: psycopg.Connection) -> dict:
    p1 = _insert_player(conn, "AO Player One")
    p2 = _insert_player(conn, "AO Player Two")
    tournament_id = _fetchval(
        conn,
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier) "
        "VALUES ('Australian Open', 'ATP_MAIN', 'GRAND_SLAM') RETURNING tournament_id",
    )
    edition_id = _fetchval(
        conn,
        "INSERT INTO tournament_editions (tournament_id, season_year, edition_name, surface, start_date) "
        "VALUES (%s, 2027, 'Australian Open 2027', 'HARD', '2027-01-18') "
        "RETURNING tournament_edition_id",
        (tournament_id,),
    )
    match_id = _fetchval(
        conn,
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition_id,),
    )
    # The fixture is a January 2027 event observed in November 2026. The run is
    # a genuine real-clock pre-match run, not a future-dated simulation, so the
    # production `created_at >= as_of` guard stays fully enforced.
    version_as_of = datetime(2026, 11, 20, 8, 0, tzinfo=timezone.utc)
    match_version_id = _fetchval(
        conn,
        """
        INSERT INTO match_versions (
            match_id, player_1_id, player_2_id, match_start_at, tour_scope, competition_tier,
            surface, round_code, best_of_sets, qualifying_flag, match_status,
            source_observed_at, as_of, ingested_at
        )
        VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'GRAND_SLAM', 'HARD', 'R128', 5, FALSE,
                'SCHEDULED', %s, %s, %s)
        RETURNING match_version_id
        """,
        (
            match_id,
            p1,
            p2,
            datetime(2027, 1, 18, 10, 0, tzinfo=timezone.utc),
            version_as_of,
            version_as_of,
            version_as_of,
        ),
    )
    return {"match_id": match_id, "match_version_id": match_version_id}


def test_bo5_australian_open_target_runs_full_slate_and_keeps_format(
    db: psycopg.Connection,
):
    from sports_edge_tennis.agents.agent2_hierarchical_markov import ScoringRuleVersion
    from sports_edge_tennis.data.agent2_history import resolve_scoring_rule

    _seed_configs(db)
    target = _insert_bo5_australian_open_target(db)
    outcome = run_full_slate(
        db,
        _request(
            db,
            match_ids=[target["match_id"]],
            as_of=datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc),
        ),
        # Deterministic clock, still in the real past; no future-date bypass.
        clock=lambda: datetime(2026, 11, 20, 9, 1, tzinfo=timezone.utc),
    )
    assert outcome.runner_status == "COMPLETED"
    assert outcome.target_count == 1
    assert outcome.manager_result_count == 1

    format_row = db.execute(
        "SELECT best_of_sets, round_code, qualifying_flag FROM match_versions "
        "WHERE match_version_id=%s",
        (target["match_version_id"],),
    ).fetchone()
    assert format_row == (5, "R128", False)
    resolved = resolve_scoring_rule(
        canonical_tournament_name="Australian Open",
        season_year=2027,
        tour_scope="ATP_MAIN",
        competition_tier="GRAND_SLAM",
        round_code="R128",
        best_of_sets=5,
        qualifying_flag=False,
    )
    assert resolved.scoring_rule_version is ScoringRuleVersion.BO5_DECIDER_TB10_AT_6_6


def test_multi_target_full_slate(db: psycopg.Connection):
    _seed_configs(db)
    t1 = _insert_scheduled_target(db)
    t2 = _insert_scheduled_target(db)
    outcome = run_full_slate(db, _request(db, match_ids=[t1["match_id"], t2["match_id"]]))

    assert outcome.runner_status == "COMPLETED"
    assert outcome.target_count == 2
    assert outcome.prediction_result_count == 6
    assert outcome.manager_result_count == 2


def test_unknown_surface_still_completes(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db, surface=None)
    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))

    assert outcome.runner_status == "COMPLETED"
    assert outcome.prediction_result_count == 3
    assert outcome.manager_result_count == 1


def test_full_slate_persists_request_time_agent1_snapshot(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db)
    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert outcome.runner_status == "COMPLETED"

    rows = db.execute(
        """
        SELECT s.match_version_id, s.player_1_id, s.player_2_id,
               s.identity_complete, s.surface_known, s.main_draw_verified,
               s.player_1_overall_match_count, s.player_2_overall_match_count,
               s.player_1_surface_match_count, s.player_2_surface_match_count,
               s.rating_uncertainty, s.rating_uncertainty_source,
               s.model_version, s.feature_version, s.agent_config_version_id,
               p.prediction_run_id, p.model_version, p.feature_version
        FROM prediction_feature_snapshots s
        JOIN predictions p ON p.prediction_id = s.prediction_id
        WHERE p.prediction_run_id = %s AND s.agent_code = 'AGENT_1_SURFACE_ELO'
        """,
        (outcome.prediction_run_id,),
    ).fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row[0] == target["match_version_id"]
    assert (row[1], row[2]) == (target["player_1_id"], target["player_2_id"])
    # No prior history exists in this fixture: history completeness is false,
    # but the surface is known and the fixture is a main draw.
    assert row[3] is False and row[4] is True and row[5] is True
    assert (row[6], row[7]) == (0, 0)
    assert (row[8], row[9]) == (0, 0)
    assert row[10] is None and row[11] is None
    assert row[12] == A1_CONFIG.model_version
    assert row[13] == A1_CONFIG.feature_version
    assert row[14] == db.execute(
        "SELECT agent_config_version_id FROM agent_config_versions "
        "WHERE agent_code = %s AND config_version = %s",
        (A1, A1_CONFIG.config_version),
    ).fetchone()[0]
    # Snapshot metadata agrees with the immutable prediction row it binds.
    assert (row[12], row[13]) == (row[16], row[17])
    assert row[15] == outcome.prediction_run_id


def test_agent_exception_fails_run(db: psycopg.Connection, monkeypatch):
    _seed_configs(db)
    target = _insert_scheduled_target(db)

    import sports_edge_tennis.runner.full_slate as full_slate

    def boom(request, history=(), config=None):
        raise RuntimeError("agent1 exploded")

    monkeypatch.setattr(full_slate, "predict_agent1", boom)

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))

    assert outcome.runner_status == "PREDICTION_FAILED"
    assert outcome.failure_stage == "AGENT_EXECUTION"
    assert outcome.prediction_result_count == 0

    run = db.execute(
        "SELECT run_status, prediction_finalized_at FROM prediction_runs WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()
    assert run[0] == "FAILED"
    assert run[1] is None
    assert db.execute(
        "SELECT count(*) FROM prediction_run_targets WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()[0] == 1


def test_agent2_exception_fails_run(db: psycopg.Connection, monkeypatch):
    _seed_configs(db)
    target = _insert_scheduled_target(db)

    import sports_edge_tennis.runner.full_slate as full_slate

    monkeypatch.setattr(full_slate, "predict_agent2", lambda request, config=None: (_ for _ in ()).throw(RuntimeError("agent2 exploded")))

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert outcome.runner_status == "PREDICTION_FAILED"


def test_agent3_exception_fails_run(db: psycopg.Connection, monkeypatch):
    _seed_configs(db)
    target = _insert_scheduled_target(db)

    import sports_edge_tennis.runner.full_slate as full_slate

    monkeypatch.setattr(full_slate, "predict_agent3", lambda request, config=None: (_ for _ in ()).throw(RuntimeError("agent3 exploded")))

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert outcome.runner_status == "PREDICTION_FAILED"


def test_wrong_agent_code_fails_run(db: psycopg.Connection, monkeypatch):
    _seed_configs(db)
    target = _insert_scheduled_target(db)

    import sports_edge_tennis.runner.full_slate as full_slate

    real = full_slate.adapt_agent1_result

    def bad(result, config=None):
        adapted = real(result, config=config)
        return replace(adapted, agent_code=A2)

    monkeypatch.setattr(full_slate, "adapt_agent1_result", bad)

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert outcome.runner_status == "PREDICTION_FAILED"
    assert outcome.failure_stage == "AGENT_EXECUTION"


def test_wrong_as_of_fails_run(db: psycopg.Connection, monkeypatch):
    _seed_configs(db)
    target = _insert_scheduled_target(db)

    import sports_edge_tennis.runner.full_slate as full_slate

    real = full_slate.adapt_agent1_result

    def bad(result, config=None):
        adapted = real(result, config=config)
        return replace(adapted, as_of=_utc(9, 59))

    monkeypatch.setattr(full_slate, "adapt_agent1_result", bad)

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert outcome.runner_status == "PREDICTION_FAILED"


def test_duplicate_target_rejected_without_run(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db)
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, _request(db, match_ids=[target["match_id"], target["match_id"]]))
    assert db.execute("SELECT count(*) FROM prediction_runs").fetchone()[0] == 0


def test_unknown_target_rejected_without_run(db: psycopg.Connection):
    _seed_configs(db)
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, _request(db, match_ids=[999999]))
    assert db.execute("SELECT count(*) FROM prediction_runs").fetchone()[0] == 0


def test_future_as_of_rejected_without_run(db: psycopg.Connection):
    _seed_configs(db)
    _insert_scheduled_target(db, as_of=_utc(8, 0))
    times = iter([_utc(8, 0)])

    request = _request(db, match_ids=[], as_of=_utc(9, 0))
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, request, clock=lambda: next(times))
    assert db.execute("SELECT count(*) FROM prediction_runs").fetchone()[0] == 0


def test_non_scheduled_latest_version_rejected(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db, match_status="SCHEDULED", as_of=_utc(8, 0))
    db.execute(
        """
        INSERT INTO match_versions (
            match_id, player_1_id, player_2_id, match_start_at, tour_scope, competition_tier,
            surface, round_code, best_of_sets, qualifying_flag, match_status,
            source_observed_at, as_of
        )
        VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_250', 'HARD', 'R32', 3, FALSE, 'CANCELLED', %s, %s)
        """,
        (target["match_id"], target["player_1_id"], target["player_2_id"], _utc(13, 0), _utc(9, 0), _utc(9, 0)),
    )
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert db.execute("SELECT count(*) FROM prediction_runs").fetchone()[0] == 0


def test_future_match_version_excluded(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db, match_status="SCHEDULED", as_of=_utc(8, 0))
    db.execute(
        """
        INSERT INTO match_versions (
            match_id, player_1_id, player_2_id, match_start_at, tour_scope, competition_tier,
            surface, round_code, best_of_sets, qualifying_flag, match_status,
            source_observed_at, as_of
        )
        VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_250', 'HARD', 'R32', 3, FALSE, 'CANCELLED', %s, %s)
        """,
        (target["match_id"], target["player_1_id"], target["player_2_id"], _utc(20, 0), _utc(12, 0), _utc(12, 0)),
    )
    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert outcome.runner_status == "COMPLETED"


def test_invalid_manager_policy_rejected(db: psycopg.Connection):
    _seed_configs(db)
    _insert_scheduled_target(db)
    request = FullSlateRunRequestV1(
        match_ids=(),
        as_of=_utc(10, 0),
        agent_config_refs=(
            AgentConfigRefV1(A1, A1_CONFIG.config_version),
            AgentConfigRefV1(A2, A2_CONFIG.config_version),
            AgentConfigRefV1(A3, A3_CONFIG.config_version),
        ),
        manager_policy_version_id=999999,
    )
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, request)
    assert db.execute("SELECT count(*) FROM prediction_runs").fetchone()[0] == 0


def test_unsupported_manager_policy_version_rejected(db: psycopg.Connection):
    _seed_configs(db)
    _insert_scheduled_target(db)
    v2_id = _fetchval(
        db,
        """
        INSERT INTO manager_policy_versions (
            policy_key, policy_version, consensus_mode, allow_agent3_abstention,
            three_agent_max_probability_spread, agent3_abstention_max_probability_spread,
            min_active_agent_probability
        )
        VALUES ('tennis_manager_consensus', 'v3', 'UNANIMOUS_ACTIVE_AGENTS', TRUE, 0.080000, 0.060000, 0.500000)
        RETURNING manager_policy_version_id
        """,
    )
    request = FullSlateRunRequestV1(
        match_ids=(),
        as_of=_utc(10, 0),
        agent_config_refs=(
            AgentConfigRefV1(A1, A1_CONFIG.config_version),
            AgentConfigRefV1(A2, A2_CONFIG.config_version),
            AgentConfigRefV1(A3, A3_CONFIG.config_version),
        ),
        manager_policy_version_id=v2_id,
    )
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, request)


def test_missing_config_rejected(db: psycopg.Connection):
    _insert_agent_config(db, A1, A1_CONFIG)
    _insert_agent_config(db, A2, A2_CONFIG)
    _insert_scheduled_target(db)
    request = _request(db, match_ids=[])
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, request)


def test_typed_config_mismatch_rejected(db: psycopg.Connection):
    _insert_agent_config(db, A1, A1_CONFIG)
    _insert_agent_config(db, A2, A2_CONFIG)
    _insert_agent_config_raw(
        db,
        agent_code=A3,
        config_version=A3_CONFIG.config_version,
        model_version="wrong_model",
        feature_version=A3_CONFIG.feature_version,
        parameter_schema_version=A3_CONFIG.parameter_schema_version,
        payload=A3_CONFIG.to_payload(),
    )
    _insert_scheduled_target(db)
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, _request(db, match_ids=[]))


def test_non_null_calibration_rejected(db: psycopg.Connection):
    _insert_agent_config(db, A1, A1_CONFIG)
    _insert_agent_config(db, A2, A2_CONFIG)
    _insert_agent_config_raw(
        db,
        agent_code=A3,
        config_version=A3_CONFIG.config_version,
        model_version=A3_CONFIG.model_version,
        feature_version=A3_CONFIG.feature_version,
        parameter_schema_version=A3_CONFIG.parameter_schema_version,
        calibration_version="rejected-calibration-v1",
        payload=A3_CONFIG.to_payload(),
    )
    _insert_scheduled_target(db)
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, _request(db, match_ids=[]))


def test_config_payload_mismatch_rejected(db: psycopg.Connection):
    _insert_agent_config(db, A1, A1_CONFIG)
    _insert_agent_config(db, A2, A2_CONFIG)
    wrong_payload = dict(A3_CONFIG.to_payload())
    wrong_payload["half_life_days"] = 9999
    _insert_agent_config_raw(
        db,
        agent_code=A3,
        config_version=A3_CONFIG.config_version,
        model_version=A3_CONFIG.model_version,
        feature_version=A3_CONFIG.feature_version,
        parameter_schema_version=A3_CONFIG.parameter_schema_version,
        payload=wrong_payload,
    )
    _insert_scheduled_target(db)
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, _request(db, match_ids=[]))


def test_clock_timestamps_distinct_from_as_of(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db, as_of=_utc(8, 0))
    times = iter([_utc(9, 0), _utc(9, 30), _utc(9, 35)])

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]], as_of=_utc(8, 0)), clock=lambda: next(times))

    run = db.execute(
        "SELECT started_at, prediction_finalized_at, ended_at, as_of FROM prediction_runs WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()
    assert run[0] == _utc(9, 0)
    assert run[1] == _utc(9, 30)
    assert run[2] == _utc(9, 35)
    assert run[3] == _utc(8, 0)
    assert run[0] != run[3]


def test_empty_slate_audited(db: psycopg.Connection):
    _seed_configs(db)
    outcome = run_full_slate(db, _request(db, match_ids=[]))

    assert outcome.runner_status == "EMPTY_SLATE"
    assert outcome.prediction_run_id is not None
    assert outcome.target_count == 0
    assert outcome.prediction_result_count == 0
    assert outcome.manager_result_count == 0

    run = db.execute(
        "SELECT run_status, prediction_finalized_at FROM prediction_runs WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()
    assert run[0] == "COMPLETED"
    assert run[1] is not None


def test_manager_failure_preserves_prediction_truth(db: psycopg.Connection, monkeypatch):
    _seed_configs(db)
    target = _insert_scheduled_target(db)

    import sports_edge_tennis.runner.full_slate as full_slate

    monkeypatch.setattr(full_slate, "evaluate_and_persist_manager_consensus", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("manager failed")))

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))

    assert outcome.runner_status == "MANAGER_FAILED"
    assert outcome.failure_stage == "MANAGER"
    assert outcome.prediction_result_count == 3
    assert outcome.manager_result_count == 0

    run = db.execute(
        "SELECT run_status, prediction_finalized_at FROM prediction_runs WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()
    assert run[0] == "COMPLETED"
    assert run[1] is not None
    assert db.execute(
        "SELECT count(*) FROM predictions WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()[0] == 3


def test_manager_retry_on_same_run(db: psycopg.Connection, monkeypatch):
    _seed_configs(db)
    target = _insert_scheduled_target(db)

    import sports_edge_tennis.runner.full_slate as full_slate
    from sports_edge_tennis.manager.persistence import evaluate_and_persist_manager_consensus as real_manager

    calls = {"n": 0}

    def flaky(conn, *, prediction_run_id, manager_policy_version_id):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("manager failed")
        return real_manager(conn, prediction_run_id=prediction_run_id, manager_policy_version_id=manager_policy_version_id)

    monkeypatch.setattr(full_slate, "evaluate_and_persist_manager_consensus", flaky)

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert outcome.runner_status == "MANAGER_FAILED"

    retry = real_manager(
        db,
        prediction_run_id=outcome.prediction_run_id,
        manager_policy_version_id=ensure_manager_policy_version_v1(db).manager_policy_version_id,
    )
    assert retry.status == "PERSISTED"
    assert db.execute(
        "SELECT count(*) FROM manager_consensus_results WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()[0] == 1


def test_mark_failed_refuses_completed_run(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db)
    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert outcome.runner_status == "COMPLETED"

    with pytest.raises(RunnerLifecycleError):
        mark_prediction_run_failed(db, prediction_run_id=outcome.prediction_run_id, ended_at=_utc(11, 0))


def test_outcome_counts_from_db(db: psycopg.Connection):
    _seed_configs(db)
    t1 = _insert_scheduled_target(db)
    t2 = _insert_scheduled_target(db)
    t3 = _insert_scheduled_target(db)
    outcome = run_full_slate(db, _request(db, match_ids=[t1["match_id"], t2["match_id"], t3["match_id"]]))

    counts = persisted_counts(db, prediction_run_id=outcome.prediction_run_id)
    assert outcome.target_count == counts.target_count == 3
    assert outcome.prediction_result_count == counts.prediction_count == 9
    assert outcome.manager_result_count == counts.manager_count == 3


def test_retry_lineage_parent_validation(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db)
    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))

    request = _request(db, match_ids=[])
    bad_retry = FullSlateRunRequestV1(
        match_ids=(),
        as_of=_utc(10, 0),
        agent_config_refs=request.agent_config_refs,
        manager_policy_version_id=request.manager_policy_version_id,
        parent_prediction_run_id=outcome.prediction_run_id,
        parent_relation_type="RETRY",
    )
    with pytest.raises(RunnerRequestError):
        run_full_slate(db, bad_retry)


def test_finalization_failure_while_running_marks_failed(db: psycopg.Connection, monkeypatch):
    _seed_configs(db)
    target = _insert_scheduled_target(db)

    import sports_edge_tennis.runner.full_slate as full_slate

    def boom(*args, **kwargs):
        raise RuntimeError("finalization failed before commit")

    monkeypatch.setattr(full_slate, "persist_and_finalize_prediction_matrix", boom)

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))

    assert outcome.runner_status == "PREDICTION_FAILED"
    assert outcome.failure_stage == "PREDICTION_PERSISTENCE"

    run = db.execute(
        "SELECT run_status, prediction_finalized_at, ended_at FROM prediction_runs WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()
    assert run[0] == "FAILED"
    assert run[1] is None
    assert run[2] is not None
    assert db.execute(
        "SELECT count(*) FROM predictions WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()[0] == 0
    assert db.execute(
        "SELECT count(*) FROM prediction_run_targets WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM prediction_runs").fetchone()[0] == 1


def test_finalization_exception_after_commit_does_not_rewrite_failed(
    db: psycopg.Connection, monkeypatch
):
    _seed_configs(db)
    target = _insert_scheduled_target(db)

    import sports_edge_tennis.runner.full_slate as full_slate
    from sports_edge_tennis.data.prediction_persistence import (
        persist_and_finalize_prediction_matrix as real_persist,
    )

    def finalize_then_raise(*args, **kwargs):
        real_persist(*args, **kwargs)
        raise RuntimeError("synthetic post-commit failure")

    monkeypatch.setattr(full_slate, "persist_and_finalize_prediction_matrix", finalize_then_raise)

    mark_failed_calls = []

    def spy_mark_failed(conn, *, prediction_run_id, ended_at):
        mark_failed_calls.append(prediction_run_id)
        raise AssertionError("mark_prediction_run_failed must not be called")

    monkeypatch.setattr(full_slate, "mark_prediction_run_failed", spy_mark_failed)

    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))

    assert outcome.runner_status == "COMPLETED"
    assert mark_failed_calls == []

    run = db.execute(
        "SELECT run_status, prediction_finalized_at FROM prediction_runs WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()
    assert run[0] == "COMPLETED"
    assert run[1] is not None
    assert db.execute(
        "SELECT count(*) FROM predictions WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()[0] == 3
    assert db.execute(
        "SELECT count(*) FROM prediction_run_targets WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()[0] == 1




def test_strict_manager_policy_v2_is_supported_by_full_slate_preflight(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db)
    policy_id = ensure_manager_policy_version_current(
        db
    ).manager_policy_version_id

    request = _request(db, match_ids=[target["match_id"]])
    request = request.__class__(
        match_ids=request.match_ids,
        as_of=request.as_of,
        agent_config_refs=request.agent_config_refs,
        manager_policy_version_id=policy_id,
        parent_prediction_run_id=request.parent_prediction_run_id,
        parent_relation_type=request.parent_relation_type,
    )
    outcome = run_full_slate(db, request)
    assert outcome.prediction_run_id > 0
    assert outcome.target_count == 1
    assert outcome.prediction_result_count == 3


def test_opt_in_identity_resolution_persistence_matches_predictions(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db, ingested_at=_utc(8, 0))
    base = _request(db, match_ids=[target["match_id"]])
    request = base.__class__(
        match_ids=base.match_ids,
        as_of=base.as_of,
        agent_config_refs=base.agent_config_refs,
        manager_policy_version_id=base.manager_policy_version_id,
        persist_identity_resolutions=True,
    )
    outcome = run_full_slate(db, request)

    assert outcome.runner_status == "COMPLETED"
    rows = db.execute(
        """
        SELECT match_id, match_version_id, original_player_id, model_player_id,
               resolution_method, reference_policy, capture_source
        FROM identity_resolution_provenance
        WHERE prediction_run_id = %s
        ORDER BY original_player_id
        """,
        (outcome.prediction_run_id,),
    ).fetchall()
    assert len(rows) == 2
    assert {row[2] for row in rows} == {target["player_1_id"], target["player_2_id"]}
    assert all(row[5] == "identity_reference_pit_v3" for row in rows)
    assert all(row[6] == "LIVE_RUNTIME" for row in rows)
    assert db.execute(
        "SELECT count(*) FROM predictions WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()[0] == 3


def test_default_full_slate_writes_no_identity_resolution_rows(db: psycopg.Connection):
    _seed_configs(db)
    target = _insert_scheduled_target(db)
    outcome = run_full_slate(db, _request(db, match_ids=[target["match_id"]]))
    assert outcome.runner_status == "COMPLETED"
    assert db.execute(
        "SELECT count(*) FROM identity_resolution_provenance WHERE prediction_run_id = %s",
        (outcome.prediction_run_id,),
    ).fetchone()[0] == 0


def test_historical_a1_replay_matches_persisted_live_runner_with_same_snapshot(db):
    from sports_edge_tennis.agents.agent1_surface_elo import predict, PredictionRequest
    from sports_edge_tennis.data.agent1_history import load_agent1_history
    from sports_edge_tennis.runner.targets import resolve_targets
    _seed_configs(db)
    cutoff = _utc(10)
    target = _insert_scheduled_target(db, ingested_at=_utc(8))
    edition = _fetchval(db, "SELECT tournament_edition_id FROM matches WHERE match_id=%s",
                        (target["match_id"],))
    history_id = _fetchval(db, "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id", (edition,))
    db.execute(
        """INSERT INTO match_versions (match_id, player_1_id, player_2_id, match_start_at,
           tour_scope, competition_tier, surface, round_code, best_of_sets, qualifying_flag,
           match_status, source_observed_at, as_of, ingested_at)
           VALUES (%s,%s,%s,%s,'ATP_MAIN','ATP_250','HARD','Q1',3,TRUE,'COMPLETED',%s,%s,%s)""",
        (history_id,target["player_1_id"],target["player_2_id"],_utc(6),_utc(8),_utc(8),_utc(8)))
    db.execute(
        """INSERT INTO match_result_observations (match_id,outcome_status,winner_side,
           source_observed_at,as_of,ingested_at) VALUES (%s,'COMPLETED',1,%s,%s,%s)""",
        (history_id,_utc(9),_utc(9),_utc(9)))
    resolved = resolve_targets(db, match_ids=(target["match_id"],), as_of=cutoff)[0]
    request = PredictionRequest(resolved.player_1_id, resolved.player_2_id,
        resolved.surface,resolved.tour_scope,resolved.competition_tier,
        resolved.best_of_sets,resolved.qualifying_flag,cutoff)
    history = load_agent1_history(db,cutoff=cutoff,ingested_by=cutoff)
    expected = predict(request,history,A1_CONFIG)
    assert expected.diagnostics.eligible_history_match_count == 1
    outcome = run_full_slate(db,_request(db,match_ids=[target["match_id"]],as_of=cutoff))
    assert outcome.runner_status == "COMPLETED"
    actual = db.execute(
        """SELECT selection_side,win_probability,model_version,feature_version
           FROM predictions WHERE prediction_run_id=%s AND agent_code=%s""",
        (outcome.prediction_run_id,A1)).fetchone()
    assert actual == (expected.selection_side, expected.win_probability,
                      expected.model_version, expected.feature_version)
    # A later result correction is unavailable at the original cutoff.
    db.execute(
        """INSERT INTO match_result_observations (match_id,outcome_status,winner_side,
           source_observed_at,as_of,ingested_at) VALUES (%s,'COMPLETED',2,%s,%s,%s)""",
        (history_id,_utc(11),_utc(11),_utc(11)))
    regenerated = predict(request,load_agent1_history(db,cutoff=cutoff,ingested_by=cutoff),A1_CONFIG)
    assert regenerated == expected


def test_optional_a3_sql_failure_preserves_full_slate_and_manager(db, monkeypatch, capsys):
    """Compare the persisted originals, not a reconstructed model pick."""
    from sports_edge_tennis.runner import full_slate

    _seed_configs(db)
    target = _insert_scheduled_target(db)
    request = _request(db, match_ids=[target["match_id"]])

    def originals(run_id):
        predictions = db.execute("""
            SELECT match_id, agent_config_version_id, agent_code, prediction_status,
                   selection_side, win_probability, probability_representation,
                   model_version, feature_version, as_of, abstain_reason_code
            FROM predictions WHERE prediction_run_id=%s ORDER BY agent_code
        """, (run_id,)).fetchall()
        manager = db.execute("""
            SELECT match_id, manager_policy_version_id, manager_status, selected_side,
                   consensus_probability, active_agent_count, abstaining_agent_count,
                   probability_spread, reason_code, as_of
            FROM manager_consensus_results WHERE prediction_run_id=%s
        """, (run_id,)).fetchall()
        return predictions, manager

    def fail_optional(conn, **kwargs):
        conn.execute("SELECT 1/0")

    monkeypatch.setattr(full_slate, "_capture_optional_a3_soft_shadow", fail_optional)
    monkeypatch.delenv("TENNIS_A3_SOFT_SHADOW_CAPTURE", raising=False)
    control = run_full_slate(db, request)
    assert control.runner_status == "COMPLETED"
    assert "TENNIS_A3_SOFT_SHADOW_" not in capsys.readouterr().out

    monkeypatch.setenv("TENNIS_A3_SOFT_SHADOW_CAPTURE", "1")
    experimental = run_full_slate(db, request)
    assert experimental.runner_status == "COMPLETED"
    assert experimental.prediction_result_count == 3
    assert experimental.manager_result_count == 1
    assert originals(control.prediction_run_id) == originals(experimental.prediction_run_id)
    output = capsys.readouterr().out
    assert '"sqlstate": "22012"' in output
    assert "TENNIS_A3_SOFT_SHADOW_HEARTBEAT" in output
    assert '"attempted": 1' in output
    assert '"failed": 1' in output
    assert '"captured": 0' in output


def test_optional_a3_success_reuses_exact_request_and_preserves_persisted_outputs(db, monkeypatch, capsys):
    from sports_edge_tennis.runner import full_slate
    from sports_edge_tennis.validation import a3_soft_common_opponent_ess_shadow as shadow

    _seed_configs(db)
    target = _insert_scheduled_target(db, as_of=datetime.now(timezone.utc)-timedelta(minutes=5))
    cutoff = datetime.now(timezone.utc)
    request = _request(db, match_ids=[target["match_id"]], as_of=cutoff)
    actual_predict = full_slate.predict_agent3
    actual_capture = shadow.capture_provisional_live_shadow
    originals = []

    def observe_original(req, **kwargs):
        result = actual_predict(req, **kwargs)
        originals.append((req, result))
        return result

    def verify_reuse(req, **kwargs):
        assert req is originals[-1][0]
        assert req.history_snapshot is originals[-1][0].history_snapshot
        assert kwargs["original_result"] is originals[-1][1]
        return actual_capture(req, **kwargs)

    def rows(run_id):
        predictions = db.execute("""
            SELECT agent_code, prediction_status, selection_side, win_probability,
                   probability_representation, model_version, feature_version, as_of, abstain_reason_code
            FROM predictions WHERE prediction_run_id=%s ORDER BY agent_code
        """, (run_id,)).fetchall()
        manager = db.execute("""
            SELECT manager_status, selected_side, consensus_probability, active_agent_count,
                   abstaining_agent_count, probability_spread, reason_code, as_of
            FROM manager_consensus_results WHERE prediction_run_id=%s
        """, (run_id,)).fetchall()
        return predictions, manager

    monkeypatch.setattr(full_slate, "predict_agent3", observe_original)
    monkeypatch.setattr(shadow, "capture_provisional_live_shadow", verify_reuse)
    monkeypatch.delenv("TENNIS_A3_SOFT_SHADOW_CAPTURE", raising=False)
    control = run_full_slate(db, request)
    assert control.runner_status == "COMPLETED"
    capsys.readouterr()
    monkeypatch.setenv("TENNIS_A3_SOFT_SHADOW_CAPTURE", "1")
    experimental = run_full_slate(db, request)
    assert experimental.runner_status == "COMPLETED"
    assert rows(control.prediction_run_id) == rows(experimental.prediction_run_id)
    lines = capsys.readouterr().out.splitlines()
    records = [json.loads(line.split(" ", 1)[1]) for line in lines
               if line.startswith("TENNIS_A3_SOFT_PROSPECTIVE_SHADOW ")]
    assert len(records) == 1
    assert records[0]["prediction_run_id"] == experimental.prediction_run_id
    assert records[0]["original_match_version_id"] == target["match_version_id"]
    assert records[0]["completion_clock_observed"] is True
    heartbeat = [json.loads(line.split(" ", 1)[1]) for line in lines
                 if line.startswith("TENNIS_A3_SOFT_SHADOW_HEARTBEAT ")]
    assert len(heartbeat) == 1
    assert heartbeat[0]["captured"] == 1 and heartbeat[0]["failed"] == 0
    assert heartbeat[0]["observer_elapsed_ns"] > 0


@pytest.mark.parametrize("delta", [1, -6, 0])
def test_brian_dec10_one_point_saved_and_cold_decision(db, migrated_postgres, delta):
    """WorkerRace seed from Brian's Dec10 pack, without its lab patches."""
    from datetime import timedelta
    from tests import test_agent2_history as h
    from sports_edge_tennis.runner import full_slate as fs, inputs
    from sports_edge_tennis.runner.live_model_cache import ensure_live_model_checkpoint_table

    ensure_live_model_checkpoint_table(db)
    db.execute("DELETE FROM live_model_state_checkpoints")
    _seed_configs(db)
    t = _insert_bo5_australian_open_target(db)
    p, q = db.execute(
        "SELECT player_1_id, player_2_id FROM match_versions WHERE match_version_id=%s",
        (t["match_version_id"],),
    ).fetchone()
    common = dict(tour_scope="ATP_MAIN", competition_tier="GRAND_SLAM", surface="HARD")
    history_ids = []
    for j in range(5):
        when = datetime(2026,1,16+j,12,tzinfo=timezone.utc)
        k, _ = h._insert_match_shell(
            db, tournament_name="Australian Open", season_year=2026,
            start_date="2026-01-10", end_date="2026-01-28", **common,
        )
        history_ids.append(k)
        h._insert_match_version(
            db, match_id=k, player_1_id=p, player_2_id=q,
            round_code="R32", best_of_sets=5, qualifying_flag=False,
            match_status="SCHEDULED", match_start_at=when-timedelta(hours=3),
            as_of=when-timedelta(days=1), source_observed_at=when-timedelta(days=1), **common,
        )
        h._insert_result(db, match_id=k, outcome_status="COMPLETED",
                         winner_side=1 if j%3 else 2, source_observed_at=when, as_of=when)
        for i, player in enumerate((p,q)):
            wins=(37,36)
            h._insert_stat(db,match_id=k,player_id=player,source_record_id=f"{k}-{player}",
                           source_observed_at=when,as_of=when,service_points_played=60,
                           first_serve_points_won=wins[i]-10,second_serve_points_won=10,
                           return_points_won=60-wins[1-i],source_system="API_TENNIS")

    def observe(conn, cutoff):
        o=fs.run_full_slate(conn,_request(conn,match_ids=[t["match_id"]],as_of=cutoff))
        assert o.runner_status == "COMPLETED"
        a=conn.execute(
            "SELECT agent_code,selection_side,win_probability FROM predictions "
            "WHERE prediction_run_id=%s ORDER BY agent_code",(o.prediction_run_id,),
        ).fetchall()
        m=conn.execute(
            "SELECT manager_status,selected_side,reason_code,consensus_probability "
            "FROM manager_consensus_results WHERE prediction_run_id=%s",(o.prediction_run_id,),
        ).fetchall()
        assert len(a)==3 and len(m)==1
        return o.prediction_run_id, (a,m)

    before_cutoff=datetime(2026,11,20,9,tzinfo=timezone.utc)
    later=datetime(2026,11,20,10,tzinfo=timezone.utc)
    old_run, original=observe(db,before_cutoff)
    baseline=inputs.build_agent2_history_snapshot(db,before_cutoff)
    # Hand-computed support, independent of cached/cold equivalence.
    assert len(history_ids)==len(set(history_ids))==5
    for player, serve, ret in ((p,185,120),(q,180,115)):
        state=baseline.players[player]
        assert state.prior_usable_matches==5
        assert state.overall_serve_points_played==state.overall_return_points_played==300
        assert state.overall_serve_points_won==serve and state.overall_return_points_won==ret

    if delta:
        # Match the supplied WorkerRace backfill clock; do not delete the cache.
        stamp=datetime(2026,11,19,12,tzinfo=timezone.utc)
        wins=(37+delta,36)
        for i,player in enumerate((p,q)):
            h._insert_stat(db,match_id=k,player_id=player,source_record_id=f"correction-{i}",
                           source_observed_at=stamp,as_of=stamp,service_points_played=60,
                           first_serve_points_won=wins[i]-10,second_serve_points_won=10,
                           return_points_won=60-wins[1-i],source_system="API_TENNIS")
    with psycopg.connect(migrated_postgres,autocommit=True) as reopened:
        _, saved=observe(reopened,later)
        state=inputs.build_agent2_history_snapshot(reopened,later)
    assert state.players[p].overall_serve_points_won==185+delta
    assert state.players[q].overall_return_points_won==115-delta
    db.execute("DELETE FROM live_model_state_checkpoints")
    _, fresh=observe(db,later)
    assert saved==fresh
    assert db.execute(
        "SELECT agent_code,selection_side,win_probability FROM predictions "
        "WHERE prediction_run_id=%s ORDER BY agent_code",(old_run,),
    ).fetchall()==original[0]
    print(f"BRIAN_DEC10_POINT delta={delta} before={original!r} saved={saved!r} fresh={fresh!r}")
    if delta:
        assert original[0][1] != fresh[0][1]
    else:
        assert original==fresh


@pytest.mark.parametrize("bridged_slots", [(0,), (1,), (0, 1)])
def test_bridged_fixture_snapshot_preserves_original_and_model_orientation(db, bridged_slots):
    from sports_edge_tennis.data.identity_runtime import load_identity_resolutions
    from sports_edge_tennis.runner.targets import resolve_target
    from sports_edge_tennis.runner.inputs import build_agent1_request, load_agent1_history_observations
    from sports_edge_tennis.agents.agent1_surface_elo import replay_history, resolved_player_states
    from tests.test_model_identity_bulk_resolver import _seed_bridge, _seed_candidate, _source

    _seed_configs(db)
    target = _insert_scheduled_target(db, ingested_at=_utc(8))
    original = (target["player_1_id"], target["player_2_id"])
    model = list(original)
    for slot in bridged_slots:
        _source(db, player_id=original[slot], system="API_TENNIS",
                source_id=f"cutover-live-{slot}", created_at=_utc(5))
        model[slot] = _seed_candidate(db, name=f"Historical {slot}",
            alias=f"Historical {slot}", observed_at=_utc(6))
        _seed_bridge(db, live_player_id=original[slot], historical_player_id=model[slot],
                     activated_at=_utc(7))
    request = _request(db, match_ids=[target["match_id"]])
    resolved = resolve_target(db, match_id=target["match_id"], as_of=request.as_of)
    assert (resolved.player_1_id, resolved.player_2_id) == tuple(model)
    replay = replay_history(load_agent1_history_observations(db, request.as_of),
                            request.as_of, A1_CONFIG)
    states = resolved_player_states(build_agent1_request(resolved, request.as_of), replay, A1_CONFIG)
    outcome = run_full_slate(db, request)
    assert outcome.runner_status == "COMPLETED", outcome.failure_reason
    assert outcome.prediction_result_count == 3
    assert outcome.manager_result_count == 1
    snapshot = db.execute(
        "SELECT player_1_id, player_2_id, player_1_overall_match_count, "
        "player_2_overall_match_count FROM prediction_feature_snapshots "
        "WHERE prediction_run_id=%s", (outcome.prediction_run_id,),
    ).fetchone()
    assert snapshot == (*original, states[0].overall_match_count, states[1].overall_match_count)
    records = load_identity_resolutions(db, prediction_run_id=outcome.prediction_run_id)
    assert len(records) == 2
    assert all(record.verified for record in records)
    assert {r.observation.original_player_id: r.observation.model_player_id for r in records} == dict(zip(original, model))
    assert all(r.observation.match_version_id == target["match_version_id"] for r in records)
