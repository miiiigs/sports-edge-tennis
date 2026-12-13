"""Isolated PostgreSQL role and runner acceptance.

Creates a disposable database, applies the selected migration manifest (the
exact PR456 0001-0022 set or the current 0001-0024 integration set), provisions
four separate logins (owner, runtime, research, dashboard) and exercises the real
application paths. No production DSN, provider call or credential is used.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from sports_edge_tennis.agents.contracts import AGENT_PROBABILITY_REPRESENTATIONS
from sports_edge_tennis.live import batch, production_batch
from sports_edge_tennis.live import provider_circuit as pc
from sports_edge_tennis.live.oddspapi_bootstrap import (
    ensure_oddspapi_bookmaker_mappings,
)
from sports_edge_tennis.live.orchestrator import LivePilotSportradarFailed
from sports_edge_tennis.clv.service import ensure_close_ledger, load_clv_summary
from sports_edge_tennis.live.history_refresh_resilient import ensure_checkpoint_table as ensure_history_checkpoint
from sports_edge_tennis.live.oddspapi_ledger import (
    OddspapiLedgerConfig, OddspapiBudgetExceeded, month_to_date_count,
    reserve_attempt, record_outcome,
)
from sports_edge_tennis.market.persistence import ensure_market_policy_version_v2
from sports_edge_tennis.market.type_b_persistence import ensure_type_b_ledger
from sports_edge_tennis.ops.security_roles import (
    RolePlan,
    provision_checkpoint_table,
    provision_roles,
)
from sports_edge_tennis.performance.shadow_strategy import ensure_shadow_strategy_schema
from sports_edge_tennis.veto.service import ensure_veto_audit_ledger
from sports_edge_tennis.publication_control import (
    halt_publication,
    load_publication_control_state,
)
from sports_edge_tennis.validation.runner_release_preflight import (
    inspect_runner_schema,
    runtime_role_sentinels,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = Path(
    os.environ.get(
        "TENNIS_MIGRATION_MANIFEST",
        REPO_ROOT / "db/migrations/manifest.json",
    )
)
MANIFEST = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _utc(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 9, 15, hour, minute, tzinfo=UTC)


def _admin_dsn() -> str:
    dsn = os.environ.get("TEST_POSTGRES_DSN") or os.environ.get("DATABASE_URL")
    if not dsn:
        pytest.skip("PostgreSQL DSN not configured")
    return dsn


def _dsn(base: str, **overrides: str) -> str:
    return make_conninfo(base, **overrides)


def _apply_migrations(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        for entry in MANIFEST["migrations"]:
            conn.execute((REPO_ROOT / entry["up"]).read_text(encoding="utf-8"))


def _seed_reference_data(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        ensure_market_policy_version_v2(conn)
        ensure_oddspapi_bookmaker_mappings(conn)


def _seed_core_prediction(dsn: str) -> tuple[int, int, int]:
    """One player/tournament/match/prediction run and a single prediction."""
    with psycopg.connect(dsn, autocommit=True) as conn:
        p1 = conn.execute(
            "INSERT INTO players (canonical_name) VALUES ('Role P1') RETURNING player_id"
        ).fetchone()[0]
        p2 = conn.execute(
            "INSERT INTO players (canonical_name) VALUES ('Role P2') RETURNING player_id"
        ).fetchone()[0]
        tournament = conn.execute(
            "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier) "
            "VALUES ('Role Open', 'ATP_MAIN', 'ATP_250') RETURNING tournament_id"
        ).fetchone()[0]
        edition = conn.execute(
            "INSERT INTO tournament_editions (tournament_id, season_year, edition_name) "
            "VALUES (%s, 2026, 'Role Open 2026') RETURNING tournament_edition_id",
            (tournament,),
        ).fetchone()[0]
        match = conn.execute(
            "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
            (edition,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO match_versions (match_id, player_1_id, player_2_id, match_start_at,"
            " tour_scope, competition_tier, surface, round_code, best_of_sets,"
            " qualifying_flag, match_status, source_observed_at, as_of)"
            " VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_250', 'HARD', 'R32', 3,"
            " FALSE, 'SCHEDULED', %s, %s)",
            (match, p1, p2, _utc(18), _utc(10), _utc(10)),
        )
        run = conn.execute(
            "INSERT INTO prediction_runs (run_status, as_of, started_at,"
            " prediction_contract_version) VALUES ('RUNNING', %s, %s,"
            " 'predictive_agent_result_v1') RETURNING prediction_run_id",
            (_utc(10), _utc(10)),
        ).fetchone()[0]
        with conn.transaction():
            conn.execute(
                "SET CONSTRAINTS fk_predictions_prediction_run_finalization DEFERRED"
            )
            conn.execute(
                "INSERT INTO prediction_run_targets (prediction_run_id, match_id)"
                " VALUES (%s, %s)",
                (run, match),
            )
            configs = {}
            for agent in (
                "AGENT_1_SURFACE_ELO",
                "AGENT_2_HIERARCHICAL_MARKOV",
                "AGENT_3_INTRANSITIVITY",
            ):
                configs[agent] = conn.execute(
                    "INSERT INTO agent_config_versions (agent_code, config_version,"
                    " model_version, feature_version, parameter_schema_version, config_payload)"
                    " VALUES (%s, %s, 'm1', 'f1', 'params-v1',"
                    " '{\"role\": true}'::jsonb) RETURNING agent_config_version_id",
                    (agent, f"role-{agent.lower()}"),
                ).fetchone()[0]
            prediction = None
            for agent, config in configs.items():
                prediction = conn.execute(
                    "INSERT INTO predictions (match_id, prediction_run_id, agent_config_version_id,"
                    " agent_code, prediction_status, selection_side, win_probability,"
                    " model_version, feature_version, as_of, prediction_locked_at,"
                    " probability_representation) VALUES (%s, %s, %s, %s,"
                    " 'PREDICTED', 1, 0.600000, 'm1', 'f1', %s, %s, %s)"
                    " RETURNING prediction_id",
                    (
                        match,
                        run,
                        config,
                        agent,
                        _utc(10),
                        _utc(10, 30),
                        AGENT_PROBABILITY_REPRESENTATIONS[agent],
                    ),
                ).fetchone()[0]
            conn.execute(
                "UPDATE prediction_runs SET run_status = 'COMPLETED',"
                " prediction_finalized_at = %s, ended_at = %s"
                " WHERE prediction_run_id = %s",
                (_utc(10, 30), _utc(10, 35), run),
            )
    return match, run, prediction


@pytest.fixture()
def lab():
    admin_base = _admin_dsn()
    suffix = uuid.uuid4().hex[:8]
    database = f"tennis_acc_{suffix}"
    plan = RolePlan(
        owner=f"tennis_owner_{suffix}",
        app=f"tennis_app_{suffix}",
        research=f"tennis_research_{suffix}",
        dashboard=f"tennis_dashboard_{suffix}",
    )
    passwords = {
        name: uuid.uuid4().hex
        for name in (plan.owner, plan.app, plan.research, plan.dashboard)
    }
    with psycopg.connect(admin_base, autocommit=True) as admin:
        for name, password in passwords.items():
            admin.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOREPLICATION NOBYPASSRLS PASSWORD {}"
                ).format(sql.Identifier(name), sql.Literal(password))
            )
        admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(database), sql.Identifier(plan.owner)
            )
        )
    dsns = {
        name: _dsn(
            admin_base, dbname=database, user=name, password=passwords[name]
        )
        for name in (plan.owner, plan.app, plan.research, plan.dashboard)
    }
    try:
        _apply_migrations(dsns[plan.owner])
        with psycopg.connect(dsns[plan.owner], autocommit=True) as conn:
            provision_checkpoint_table(conn)
            ensure_history_checkpoint(conn)
            # Ledgers are provisioned by the isolated migration owner, not the app.
            ensure_close_ledger(conn)
            ensure_veto_audit_ledger(conn)
            ensure_type_b_ledger(conn)
            ensure_shadow_strategy_schema(conn)
        # Role attributes/grants are applied by the separate security
        # administrator inside the target database, not by the migration owner.
        with psycopg.connect(_dsn(admin_base, dbname=database), autocommit=True) as conn:
            provision_roles(
                conn, database=database, plan=plan, transfer=False
            )
        _seed_reference_data(dsns[plan.owner])
        yield SimpleNamespace(
            database=database, plan=plan, dsns=dsns, admin_base=admin_base
        )
    finally:
        with psycopg.connect(admin_base, autocommit=True) as admin:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (database,),
            )
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database))
            )
            for name in (plan.dashboard, plan.research, plan.app, plan.owner):
                admin.execute(
                    sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name))
                )


def _denied(conn, statement, params=None):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(statement, params)


def _insert_bet_decision(
    conn, match_id: int, prediction_run_id: int, *, as_of: datetime,
    market_policy_version_id: int,
) -> int:
    return conn.execute(
        "INSERT INTO decisions ("
        " match_id, prediction_run_id, signal_type, decision_status, reason_code,"
        " market_type, selection_type, selection_side, consensus_probability,"
        " consensus_fair_odds, market_decimal_price, sharp_reference_price,"
        " price_source_system, price_bookmaker_code, devig_method, devig_fair_odds,"
        " edge_pct, min_acceptable_odds, active_agent_count, model_version,"
        " feature_version, as_of, prediction_locked_at, created_at,"
        " market_policy_version_id)"
        " VALUES (%s, %s, 'TYPE_A_MODEL_EDGE', 'BET', 'NONE', 'MATCH_WINNER',"
        " 'PLAYER_1', 1, 0.600000, 2.0, 2.2, 2.0, 'SOFT', 'BOOK_A', 'POWER',"
        " 2.0, 0.100000, 2.0, 3, 'm1', 'f1', %s, %s, %s, %s)"
        " RETURNING decision_id",
        (
            match_id,
            prediction_run_id,
            as_of,
            as_of + timedelta(seconds=30),
            as_of + timedelta(seconds=31),
            market_policy_version_id,
        ),
    ).fetchone()[0]


def _seed_publication_prices(conn, *, match_id: int, decision_id: int, observed_at: datetime):
    """Synthetic cutoff-visible offered and reference observations; no supplier calls."""
    for source, book, side, price, generation, role in (
        ("SHARP", "PINNACLE", "PLAYER_1", "2.00", "reference", "REFERENCE_PLAYER_1"),
        ("SHARP", "PINNACLE", "PLAYER_2", "2.00", "reference", "REFERENCE_PLAYER_2"),
        ("SOFT", "BOOK_A", "PLAYER_1", "2.20", "offer", "OFFERED_SELECTION"),
        ("SOFT", "BOOK_A", "PLAYER_2", "1.80", "offer", None),
    ):
        snapshot_key = f"role-{decision_id}-{generation}"
        snapshot = conn.execute(
            """INSERT INTO odds_snapshots (
                match_id, source_system, bookmaker_code, market_type, selection_type,
                decimal_price, market_status, source_snapshot_id, source_record_hash,
                source_observed_at, as_of, ingested_at, created_at)
               VALUES (%s, %s, %s, 'MATCH_WINNER', %s, %s, 'OPEN', %s, %s, %s, %s, %s, %s)
               RETURNING odds_snapshot_id""",
            (match_id, source, book, side, Decimal(price), snapshot_key,
             f"{snapshot_key}-{side}", observed_at, observed_at, observed_at, observed_at),
        ).fetchone()[0]
        if role is not None:
            conn.execute(
                """INSERT INTO decision_odds_snapshots
                   (decision_id, odds_snapshot_id, snapshot_role)
                   VALUES (%s, %s, %s)""",
                (decision_id, snapshot, role),
            )


def test_halt_blocks_publication_and_settlement_is_idempotent(lab):
    match, run, _prediction = _seed_core_prediction(lab.dsns[lab.plan.owner])
    with psycopg.connect(lab.dsns[lab.plan.owner], autocommit=True) as owner:
        policy_id = ensure_market_policy_version_v2(owner).market_policy_version_id
        # Publication is fail-closed. Record the explicit operator ENABLE that a
        # real deployment would need before this isolated appraisal can publish.
        from sports_edge_tennis.publication_control import enable_publication

        enable_publication(
            owner,
            actor="release-operator",
            reason="isolated publication acceptance",
            created_at=_utc(0),
        )
    app = psycopg.connect(lab.dsns[lab.plan.app], autocommit=True)
    try:
        app.execute(
            "INSERT INTO match_result_observations"
            " (match_id, outcome_status, winner_side, source_observed_at, as_of)"
            " VALUES (%s, 'COMPLETED', 1, %s, %s)",
            (match, _utc(12), _utc(12)),
        )
        from sports_edge_tennis.publication import (
            PublicationError,
            publish_new_bet_decision,
        )
        from sports_edge_tennis.settlement.service import (
            settle_type_a_match_winner_decisions,
        )

        first = _insert_bet_decision(
            app, match, run, as_of=_utc(10, 45), market_policy_version_id=policy_id,
        )
        with pytest.raises(PublicationError, match="offered price evidence missing"):
            publish_new_bet_decision(app, decision_id=first, published_at=_utc(10, 46))
        assert app.execute(
            "SELECT published_at FROM decisions WHERE decision_id = %s", (first,)
        ).fetchone()[0] is None
        _seed_publication_prices(app, match_id=match, decision_id=first, observed_at=_utc(10, 40))
        published = publish_new_bet_decision(
            app, decision_id=first, published_at=_utc(10, 46)
        )
        assert published == _utc(10, 46)

        settled = settle_type_a_match_winner_decisions(app, settled_at=_utc(13))
        assert settled.inserted == 1 and settled.won == 1
        assert app.execute(
            "SELECT settlement_status FROM decision_settlements"
            " WHERE decision_id = %s",
            (first,),
        ).fetchone()[0] == "WON"
        again = settle_type_a_match_winner_decisions(app, settled_at=_utc(14))
        assert again.inserted == 0 and again.existing == 1

        halt_at = _utc(14, 30)
        halt_publication(
            app, source="SYSTEM", reason="isolated publication halt", created_at=halt_at
        )
        second = _insert_bet_decision(
            app, match, run, as_of=_utc(14, 35), market_policy_version_id=policy_id,
        )
        _seed_publication_prices(app, match_id=match, decision_id=second, observed_at=_utc(14, 34))
        with pytest.raises(PublicationError, match="publication halted by control state"):
            publish_new_bet_decision(
                app, decision_id=second, published_at=_utc(14, 40)
            )
        assert app.execute(
            "SELECT published_at FROM decisions WHERE decision_id = %s", (second,)
        ).fetchone()[0] is None
        enable_events = app.execute(
            "SELECT count(*) FROM publication_control_events WHERE action = 'ENABLE'"
        ).fetchone()[0]
        assert enable_events == 1
        report = inspect_runner_schema(app, expected_halt_since=halt_at)
        assert report["halt_window"]["ready"] is True
        assert report["halt_window"]["publications_at_or_after_halt"] == 0
    finally:
        app.close()


def test_role_boundaries_are_enforced_for_real_logins(lab):
    app = psycopg.connect(lab.dsns[lab.plan.app], autocommit=True)
    research = psycopg.connect(lab.dsns[lab.plan.research], autocommit=True)
    dashboard = psycopg.connect(lab.dsns[lab.plan.dashboard], autocommit=True)
    owner = psycopg.connect(lab.dsns[lab.plan.owner], autocommit=True)
    try:
        match, run, prediction = _seed_core_prediction(lab.dsns[lab.plan.owner])

        # Owner retains DDL.
        owner.execute("CREATE TABLE ddl_probe (id int)")
        owner.execute("DROP TABLE ddl_probe")

        # Runtime: DDL and administration denied.
        _denied(app, "CREATE TABLE app_probe (id int)")
        _denied(app, "CREATE SCHEMA app_probe_schema")
        _denied(app, "ALTER TABLE predictions ADD COLUMN app_probe int")
        _denied(app, "DROP TABLE predictions")
        _denied(app, "TRUNCATE TABLE predictions")
        _denied(app, "CREATE ROLE app_probe_role")
        _denied(app, "CREATE DATABASE app_probe_db")
        app.execute("GRANT SELECT ON predictions TO PUBLIC")
        assert not app.execute(
            "SELECT has_table_privilege('public', 'predictions', 'SELECT')"
        ).fetchone()[0]
        _denied(app, "SET ROLE " + lab.plan.owner)

        # Runtime: no blanket write/delete on immutable history.
        _denied(app, "DELETE FROM predictions")
        _denied(app, "UPDATE predictions SET win_probability = 0.1")
        _denied(app, "DELETE FROM decisions")
        _denied(
            app,
            "DELETE FROM publication_control_events",
        )

        # Runtime: expected grants and real operations.
        assert app.execute(
            "SELECT has_table_privilege(current_user, 'predictions', 'INSERT'),"
            " has_table_privilege(current_user, 'predictions', 'UPDATE'),"
            " has_table_privilege(current_user, 'predictions', 'DELETE'),"
            " has_table_privilege(current_user, 'live_model_state_checkpoints', 'DELETE')"
        ).fetchone() == (True, False, False, True)
        run_row = app.execute(
            "INSERT INTO ingest_runs (source_system, source_dataset, started_at, status)"
            " VALUES ('ROLE_TEST', 'synthetic', %s, 'RUNNING') RETURNING ingest_run_id",
            (_utc(10),),
        ).fetchone()[0]
        app.execute(
            "UPDATE ingest_runs SET status = 'COMPLETED', finished_at = %s"
            " WHERE ingest_run_id = %s",
            (_utc(11), run_row),
        )
        from sports_edge_tennis.runner.live_model_cache import (
            load_checkpoint,
            save_checkpoint,
        )

        save_checkpoint(
            app,
            checkpoint_key="ROLE_TEST",
            model_version="m1",
            feature_version="f1",
            checkpoint_cutoff=_utc(10),
            observation_count=1,
            payload=b"role-acceptance",
        )
        assert load_checkpoint(
            app,
            checkpoint_key="ROLE_TEST",
            model_version="m1",
            feature_version="f1",
        ) is not None
        app.execute("DELETE FROM live_model_state_checkpoints WHERE checkpoint_key = 'ROLE_TEST'")

        # Research: authorized prediction history readable, writes denied.
        assert research.execute(
            "SELECT count(*) FROM predictions WHERE prediction_id = %s", (prediction,)
        ).fetchone()[0] == 1
        assert research.execute(
            "SELECT count(*) FROM match_stat_observations mso"
            " JOIN match_versions mv ON mv.match_id = mso.match_id"
            " JOIN players p ON p.player_id = mso.player_id"
            " JOIN matches m ON m.match_id = mv.match_id"
            " JOIN tournament_editions te"
            "   ON te.tournament_edition_id = m.tournament_edition_id"
            " WHERE FALSE"
        ).fetchone()[0] == 0
        # PR444 census-role requirements: the selected-schema read path must
        # resolve every table the independent acquisition census queries.
        assert research.execute(
            "SELECT count(*) FROM match_versions mv"
            " JOIN matches m USING (match_id)"
            " JOIN tournament_editions te USING (tournament_edition_id)"
            " JOIN odds_snapshots s ON s.match_id = mv.match_id"
            " JOIN raw_odds_observations r USING (raw_odds_observation_id)"
            " JOIN match_source_ids ms ON ms.match_id = mv.match_id"
            " JOIN tournament_source_ids ts"
            "   ON ts.tournament_id = te.tournament_id"
            " JOIN predictions p ON p.match_id = mv.match_id"
            " JOIN prediction_runs pr USING (prediction_run_id)"
            " WHERE FALSE"
        ).fetchone()[0] == 0
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            research.execute(
                "INSERT INTO data_health_checks (source_system, dataset_name, checked_at,"
                " freshness_state, status) VALUES ('X','Y',%s,'UNKNOWN','ERROR')",
                (_utc(10),),
            )
        # Dec9 reader uses this exact mapping join. The ledger contains only
        # request metadata, not credentials or raw supplier payloads.
        assert research.execute(
            "SELECT count(*) FROM odds_snapshots o"
            " JOIN provider_bookmaker_mappings b USING (provider_bookmaker_mapping_id)"
            " WHERE FALSE"
        ).fetchone()[0] == 0
        assert research.execute(
            "SELECT count(*) FROM oddspapi_request_ledger WHERE FALSE"
        ).fetchone()[0] == 0
        research.execute("SET default_transaction_read_only = off")
        for table in ("provider_bookmaker_mappings", "oddspapi_request_ledger"):
            assert research.execute(
                "SELECT has_table_privilege(current_user,%s,'SELECT')", (table,)
            ).fetchone()[0] is True
            for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "TRIGGER"):
                assert research.execute(
                    "SELECT has_table_privilege(current_user,%s,%s)", (table, privilege)
                ).fetchone()[0] is False
            _denied(research, f"DELETE FROM {table} WHERE FALSE")
        _denied(research, "INSERT INTO predictions (match_id) VALUES (%s)", (match,))
        _denied(research, "UPDATE predictions SET win_probability = 0.1")
        _denied(research, "DELETE FROM predictions")
        _denied(research, "CREATE TABLE research_probe (id int)")

        # Dashboard: read model readable, writes denied.
        assert dashboard.execute(
            "SELECT p.prediction_id, r.prediction_run_id, m.match_id"
            " FROM predictions p JOIN prediction_runs r USING (prediction_run_id)"
            " JOIN matches m USING (match_id) WHERE p.prediction_id = %s",
            (prediction,),
        ).fetchone() == (prediction, run, match)
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            dashboard.execute("UPDATE predictions SET win_probability = 0.1")

        # Preflight through the exact restricted runtime login.
        role_report = runtime_role_sentinels(app)
        assert role_report["current_role_restricted"] is True
        assert role_report["session_role_restricted"] is True
        assert role_report["ready"] is True
        assert role_report["full_privilege_equivalence_verified"] is False
        preflight = inspect_runner_schema(app)
        assert preflight["sentinels_ready"] is True, preflight
        assert preflight["runtime_role_restricted"] is True
        assert preflight["reference_data_ready"] is True
        assert preflight["startup_ddl_free_verified"] is False
        assert preflight["release_authorized"] is False

        # HALT is append-only from the runtime and continuous in preflight.
        halt_at = datetime.now(UTC) - timedelta(seconds=5)
        halt_publication(
            app, source="SYSTEM", reason="isolated role acceptance", created_at=halt_at
        )
        assert load_publication_control_state(app).enabled is False
        report = inspect_runner_schema(app, expected_halt_since=halt_at)
        assert report["halt_confirmed"] is True
        assert report["halt_window"]["ready"] is True
        assert report["halt_window"]["publications_at_or_after_halt"] == 0
        # The runtime can append HALT (no actor column) but cannot insert the
        # operator-only ENABLE event.
        _denied(
            app,
            "INSERT INTO publication_control_events"
            " (action, source, reason, actor, created_at)"
            " VALUES ('ENABLE', 'OPERATOR', 'runtime attempt', 'qa', %s)",
            (halt_at,),
        )
        from sports_edge_tennis.publication_control import enable_publication

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            enable_publication(
                app, actor="qa", reason="runtime attempt", created_at=halt_at
            )
        # Operator impersonation: supplying an actor is denied by column grant.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            halt_publication(
                app,
                source="OPERATOR",
                reason="impersonation attempt",
                actor="qa",
                created_at=halt_at,
            )
        # Direct SQL bypass without the actor column must fail the database
        # checks, not silently create an operator event.
        with pytest.raises(psycopg.errors.CheckViolation):
            app.execute(
                "INSERT INTO publication_control_events (action, source, reason, created_at)"
                " VALUES ('HALT', 'OPERATOR', 'direct bypass', %s)",
                (halt_at,),
            )
        with pytest.raises(psycopg.errors.CheckViolation):
            app.execute(
                "INSERT INTO publication_control_events (action, source, reason, created_at)"
                " VALUES ('ENABLE', 'OPERATOR', 'direct bypass', %s)",
                (halt_at,),
            )

        # Research/dashboard cannot modify authorized prediction history.
        assert research.execute(
            "SELECT count(*) FROM predictions WHERE prediction_id = %s", (prediction,)
        ).fetchone()[0] == 1
        assert dashboard.execute(
            "SELECT count(*) FROM predictions WHERE prediction_id = %s", (prediction,)
        ).fetchone()[0] == 1
    finally:
        app.close()
        research.close()
        dashboard.close()
        owner.close()


def _seed_staging_corpus(conn) -> None:
    now = datetime.now(UTC)
    earlier = now - timedelta(minutes=5)
    tournament_id = conn.execute(
        "INSERT INTO tournaments (canonical_name, tour_scope, competition_tier)"
        " VALUES ('Staging Open', 'ATP_MAIN', 'ATP_250') RETURNING tournament_id"
    ).fetchone()[0]
    edition_id = conn.execute(
        "INSERT INTO tournament_editions (tournament_id, season_year, edition_name, surface)"
        " VALUES (%s, 2026, 'Staging 2026', 'HARD') RETURNING tournament_edition_id",
        (tournament_id,),
    ).fetchone()[0]
    match_id = conn.execute(
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition_id,),
    ).fetchone()[0]
    player_1 = conn.execute(
        "INSERT INTO players (canonical_name) VALUES ('Staging P1') RETURNING player_id"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO players (canonical_name) VALUES ('Staging P2')"
    )
    conn.execute(
        "INSERT INTO match_result_observations"
        " (match_id, outcome_status, winner_side, source_observed_at, as_of)"
        " VALUES (%s, 'COMPLETED', 1, %s, %s)",
        (match_id, earlier, now),
    )
    conn.execute(
        "INSERT INTO match_stat_observations"
        " (match_id, player_id, source_system, source_record_id, observation_kind,"
        " source_observed_at, as_of)"
        " VALUES (%s, %s, 'API_TENNIS', 'staging-stat-1', 'RAW_SOURCE', %s, %s)",
        (match_id, player_1, earlier, now),
    )


def _success(slate_date):
    return SimpleNamespace(
        slate_date=slate_date,
        status="LIVE_MVP_SUCCESS",
        fixture_count=0,
        fixture_rows_seen=0,
        fixture_rows_ingested=0,
        fixture_rows_rejected=0,
        fixture_rejection_reasons=(),
        target_count=0,
        manager_consensus_count=0,
        pinnapi_requests=0,
        prediction_run_id=None,
    )


def _setenv(monkeypatch, values):
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def test_runner_cold_warm_failure_and_halt_acceptance(
    lab, monkeypatch, capsys, request
):
    owner_dsn = lab.dsns[lab.plan.owner]
    app_dsn = lab.dsns[lab.plan.app]
    _match, run, prediction = _seed_core_prediction(owner_dsn)
    with psycopg.connect(owner_dsn, autocommit=True) as conn:
        _seed_staging_corpus(conn)

    scope = f"acceptance-{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("TENNIS_DATABASE_URL", app_dsn)
    monkeypatch.setenv("TENNIS_ENVIRONMENT", scope)
    monkeypatch.setenv("TENNIS_PROVIDER_CIRCUIT_COOLDOWN_SECONDS", "3600")
    _setenv(
        monkeypatch,
        {
            "TENNIS_DATA_PROVIDER_MODE": "SPORTRADAR_V3",
            "TENNIS_ODDS_PROVIDER_MODE": "ODDSPAPI_TENNIS",
            "TENNIS_DATA_FAILOVER_AUTHORIZATION": "SPORTRADAR_DATA_ONLY_V1",
            "TENNIS_ODDS_FAILOVER_AUTHORIZATION": "ODDSPAPI_ODDS_V1",
            "SPORTRADAR_TENNIS_API_KEY": "synthetic",
            "SPORTRADAR_TENNIS_ACCESS_LEVEL": "production",
            "SPORTRADAR_TENNIS_LANGUAGE": "en",
            "ODDSPAPI_API_KEY": "synthetic",
            "API_TENNIS_API_KEY": "synthetic",
            "PINNAPI_KEY": "synthetic",
        },
    )

    # Seed a synthetic HALT in the isolated database before the batch starts.
    halt_at = datetime.now(UTC) - timedelta(seconds=10)
    with psycopg.connect(app_dsn, autocommit=True) as conn:
        halt_publication(
            conn, source="SYSTEM", reason="isolated runner acceptance", created_at=halt_at
        )

    ddl_attempts: list[str] = []
    statement_count: list[int] = []

    class TracingCursor(psycopg.Cursor):
        def execute(self, query, params=None, **kwargs):
            rendered = (
                query.as_string(self.connection)
                if isinstance(query, sql.Composable)
                else query
            )
            if isinstance(rendered, bytes):
                rendered = rendered.decode("utf-8")
            statement_count.append(1)
            if re.search(
                r"(?im)^\s*(CREATE|ALTER|DROP|TRUNCATE|GRANT|REVOKE|COMMENT|REINDEX|VACUUM)\b",
                rendered,
            ):
                ddl_attempts.append(rendered)
            return super().execute(query, params, **kwargs)

    original_connect = psycopg.connect

    def tracing_connect(*args, **kwargs):
        kwargs["cursor_factory"] = TracingCursor
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(psycopg, "connect", tracing_connect)
    acquire = production_batch.production_lock.acquire_production_batch_lock
    monkeypatch.setattr(
        production_batch.production_lock,
        "acquire_production_batch_lock",
        lambda *a, **k: acquire(*a, **k, connect=tracing_connect),
    )
    health_calls: list[dict] = []
    monkeypatch.setattr(production_batch, "_live_batch_gap_cycle", lambda *a, **k: None)
    monkeypatch.setattr(
        production_batch,
        "_live_operational_health_cycle",
        lambda *a, **k: health_calls.append(k),
    )
    monkeypatch.setattr(production_batch, "validation_mode_enabled", lambda: True)
    monkeypatch.setattr(batch, "load_price_scanner_candidate_match_ids", lambda conn, **k: ())
    monkeypatch.setattr(batch, "activation_from_env", lambda: None)
    monkeypatch.setattr(batch, "ensure_pinnapi_bookmaker_mapping", lambda conn: None)

    calls: list[dict] = []

    def healthy_run(**kwargs):
        calls.append(kwargs)
        return _success(kwargs["slate_date"].isoformat())

    # Cold start: primary provider failure, then fallback success.
    monkeypatch.setattr(
        batch,
        "run_live_mvp",
        lambda **kw: (_ for _ in ()).throw(
            LivePilotSportradarFailed("429", failure_kind="HTTP_429")
        ),
    )
    assert production_batch.main([]) == 2
    out_first = capsys.readouterr().out
    assert "PROVIDER_FAILOVER state=OPEN" in out_first
    assert _read_state(app_dsn, scope) == pc.STATE_OPEN
    assert health_calls[-1]["live_status"] == 2

    # Warm start in the same process with the fallback provider.
    monkeypatch.delenv("ODDSPAPI_API_KEY", raising=False)
    monkeypatch.setattr(batch, "run_live_mvp", healthy_run)
    assert production_batch.main([]) == 0
    out_warm = capsys.readouterr().out
    assert calls[0]["api_tennis_key"] == "synthetic"
    assert "PROVIDER_FAILOVER state=OPEN" in out_warm
    assert health_calls[-1]["live_status"] == 0

    # Failure recovery: interrupt the live stage, then restart cleanly.
    original_live_main = production_batch.live_batch_main

    def interrupted(*args, summary_sink, **kwargs):
        summary_sink({"prediction_run_ids": (run,), "failed_slates": 1})
        raise KeyboardInterrupt("isolated acceptance interruption")

    monkeypatch.setattr(production_batch, "live_batch_main", interrupted)
    with pytest.raises(KeyboardInterrupt):
        production_batch.main([])
    out_interrupted = capsys.readouterr().out
    assert "PRODUCTION_TERMINAL_HEALTH reason=LIVE_BATCH_EXCEPTION exit=2" in out_interrupted
    assert "PRODUCTION_LOCK_RELEASED" in out_interrupted
    assert health_calls[-1]["terminal_reason"] == "LIVE_BATCH_EXCEPTION"
    assert health_calls[-1]["live_status"] == 2
    assert health_calls[-1]["prediction_run_ids"] == (run,)

    monkeypatch.setattr(production_batch, "live_batch_main", original_live_main)
    assert production_batch.main([]) == 0
    out_restart = capsys.readouterr().out
    assert "PRODUCTION_LOCK_ACQUIRED" in out_restart
    assert "PRODUCTION_BATCH_SKIPPED" not in out_restart
    assert health_calls[-1]["terminal_reason"] == "VALIDATION_ONLY"

    # Zero runtime DDL through the real restricted login.
    assert statement_count
    assert not ddl_attempts, ddl_attempts

    # Prediction records, HALT state and lock are intact after recovery.
    with psycopg.connect(app_dsn, autocommit=True) as conn:
        assert conn.execute(
            "SELECT win_probability FROM predictions WHERE prediction_id = %s",
            (prediction,),
        ).fetchone()[0] == Decimal("0.600000")
        assert conn.execute(
            "SELECT count(*) FROM prediction_runs WHERE prediction_run_id = %s", (run,)
        ).fetchone()[0] == 1
        assert load_publication_control_state(conn).enabled is False
        assert conn.execute(
            "SELECT count(*) FROM publication_control_events WHERE action = 'ENABLE'"
        ).fetchone()[0] == 0
        report = inspect_runner_schema(conn, expected_halt_since=halt_at)
        assert report["halt_confirmed"] is True
        assert report["halt_window"]["ready"] is True
        assert report["halt_window"]["publications_at_or_after_halt"] == 0


def _read_state(dsn: str, scope: str) -> str:
    with psycopg.connect(dsn, autocommit=True) as conn:
        state = pc.PostgresCircuitStateStore(conn).load(scope)
    assert state is not None
    return state.state


def test_restricted_oddspapi_ledger_reserve_finalize_and_budget(lab):
    """Exercise real restricted login with synthetic attempts; no HTTP calls."""
    with psycopg.connect(lab.dsns[lab.plan.app], autocommit=True) as app:
        config = OddspapiLedgerConfig(monthly_limit=3, reserve=1)
        def reserve(retry=0):
            return reserve_attempt(
                app, config=config, endpoint="/synthetic-fixture", 
                request_purpose="QUALIFICATION", classification="PRODUCTION",
                now=_utc(10), bookmaker="synthetic", correlation_id="role-ledger-test",
                retry_sequence=retry,
            )
        first = reserve()
        assert month_to_date_count(app, month="2026-09") == 1
        record_outcome(app, ledger_id=first, success=True, http_status=200)
        second = reserve(1)
        record_outcome(app, ledger_id=second, success=False, http_status=503,
                       error_kind="synthetic", retry_sequence=2)
        rows = app.execute(
            "SELECT attempt_status, http_status, error_kind, retry_sequence, endpoint "
            "FROM oddspapi_request_ledger WHERE oddspapi_request_ledger_id IN (%s,%s) "
            "ORDER BY oddspapi_request_ledger_id", (first, second)
        ).fetchall()
        assert rows == [
            ("SUCCESS", 200, None, 0, "/synthetic-fixture"),
            ("FAILURE", 503, "synthetic", 2, "/synthetic-fixture"),
        ]
        assert month_to_date_count(app, month="2026-09") == 2
        with pytest.raises(OddspapiBudgetExceeded):
            reserve()
        for column in ("endpoint", "bookmaker", "billing_month", "correlation_id",
                       "requested_at", "classification", "request_purpose"):
            _denied(app, f"UPDATE oddspapi_request_ledger SET {column} = {column}")
        _denied(app, "DELETE FROM oddspapi_request_ledger")
        assert month_to_date_count(app, month="2026-09") == 2


def test_restricted_oddspapi_cache_expiry_and_recovery(lab):
    """Expired derived cache entries must not kill bookmaker acquisition."""
    from sports_edge_tennis.live.oddspapi_identity_cache import (
        OddspapiCachedIdentity, load_cached_identity, partition_cached_identities,
        upsert_cached_identity,
    )

    match, _, _ = _seed_core_prediction(lab.dsns[lab.plan.owner])
    with psycopg.connect(lab.dsns[lab.plan.app], autocommit=True) as app:
        old = OddspapiCachedIdentity(
            canonical_match_id=match, sportradar_event_id=None,
            oddspapi_event_id="synthetic-old", betradar_id=None,
            oddspapi_tournament_id=1, player_orientation="DIRECT",
            resolution_status="EXACT", scheduled_start=_utc(12),
            resolved_at=_utc(10) - timedelta(days=2),
            last_verified_at=_utc(10) - timedelta(days=2),
        )
        upsert_cached_identity(app, old)
        assert load_cached_identity(app, match_id=match) == old
        warm, cold = partition_cached_identities(
            app, candidates=[(match, None, _utc(12))], now=_utc(10),
        )
        assert warm == {} and cold == [match]
        assert load_cached_identity(app, match_id=match) is None
        from dataclasses import replace
        fresh = replace(old, oddspapi_event_id="synthetic-new",
                        resolved_at=_utc(10), last_verified_at=_utc(10))
        upsert_cached_identity(app, fresh)
        warm, cold = partition_cached_identities(
            app, candidates=[(match, None, _utc(12))], now=_utc(10),
        )
        assert warm == {match: fresh} and cold == []
        _denied(app, "DELETE FROM predictions")
        _denied(app, "DELETE FROM match_source_ids")
        _denied(app, "DELETE FROM oddspapi_request_ledger")
        if app.execute("SELECT to_regclass('public.oddspapi_event_identity_history')").fetchone()[0]:
            _denied(app, "DELETE FROM oddspapi_event_identity_history")


def test_restricted_history_refresh_checkpoint_resume_without_ddl(lab):
    from datetime import date
    from sports_edge_tennis.live.history_refresh import HistoryRefreshChunkOutcome
    from sports_edge_tennis.live.history_refresh_resilient import (
        run_resilient_history_refresh, _load_checkpoint,
    )
    from sports_edge_tennis.ops.runtime_schema_guard import existing_schema_only

    calls = []
    def fake_refresh(conn, *, api_key, start_date, end_date):
        calls.append((start_date, end_date))
        return HistoryRefreshChunkOutcome(
            start_date=start_date, end_date=end_date, fixtures_seen=0,
            fixtures_ingested=0, fixture_rejections=0, terminal_results_seen=0,
            results_inserted=0, results_unchanged=0, result_rejections=0,
        )

    with psycopg.connect(lab.dsns[lab.plan.app], autocommit=True) as app:
        assert not app.execute("SELECT has_schema_privilege(current_user,'public','CREATE')").fetchone()[0]
        kwargs = dict(api_key="synthetic", start_date=date(2026, 9, 1),
                      end_date=date(2026, 9, 1), chunk_days=1,
                      checkpoint_key="ROLE_HISTORY_TEST", refresh_chunk=fake_refresh)
        with existing_schema_only():
            run_resilient_history_refresh(app, **kwargs)
            run_resilient_history_refresh(app, **kwargs)
        assert len(calls) == 1
        checkpoint = _load_checkpoint(app, checkpoint_key="ROLE_HISTORY_TEST")
        assert checkpoint.completed_chunks == 1
        assert checkpoint.next_start_date == date(2026, 9, 2)
        _denied(app, "DELETE FROM history_refresh_checkpoints")
        _denied(app, "DELETE FROM predictions")

    with psycopg.connect(lab.dsns[lab.plan.owner], autocommit=True) as owner:
        owner.execute("DROP TABLE history_refresh_checkpoints")
    with psycopg.connect(lab.dsns[lab.plan.app], autocommit=True) as app:
        with existing_schema_only(), pytest.raises(RuntimeError, match="not owner-provisioned"):
            run_resilient_history_refresh(app, **kwargs)
        assert len(calls) == 1  # fail before any provider operation


def test_dashboard_can_read_halt_and_close_evidence_without_writes(lab):
    with psycopg.connect(lab.dsns[lab.plan.owner], autocommit=True) as owner:
        halt_publication(owner, source="OPERATOR", reason="synthetic role acceptance", actor="test")
    with psycopg.connect(lab.dsns[lab.plan.dashboard], autocommit=True) as dashboard:
        assert not load_publication_control_state(dashboard).enabled
        summary = load_clv_summary(dashboard)
        assert summary.initialized and summary.close_records == 0
        dashboard.execute("SET default_transaction_read_only = off")
        for table in ("publication_control_events", "decision_close_evidence",
                      "player_source_ids", "agent_config_versions",
                      "decision_veto_audits", "oddspapi_request_ledger"):
            assert dashboard.execute(
                "SELECT has_table_privilege(current_user,%s,'SELECT')", (table,)
            ).fetchone()[0]
            dashboard.execute(f"SELECT count(*) FROM {table} WHERE FALSE")
            _denied(dashboard, f"DELETE FROM {table}")
            assert not dashboard.execute(
                "SELECT has_table_privilege(current_user,%s,'INSERT,UPDATE,DELETE,TRUNCATE')",
                (table,),
            ).fetchone()[0]


def test_unfinished_diagnostic_reservation_consumes_allowance_across_restart(lab):
    """A crash after reservation must not create free quota for diagnostics."""
    config = OddspapiLedgerConfig(monthly_limit=2, reserve=1)
    dsn = lab.dsns[lab.plan.app]
    args = dict(config=config, endpoint="synthetic-probe", request_purpose="DIAGNOSTIC",
                classification="DIAGNOSTIC", now=_utc(10))
    with psycopg.connect(dsn, autocommit=True) as first:
        reservation = reserve_attempt(first, **args)
        assert month_to_date_count(first, month="2026-09") == 1
    with psycopg.connect(dsn, autocommit=True) as restarted:
        assert month_to_date_count(restarted, month="2026-09") == 1
        with pytest.raises(OddspapiBudgetExceeded):
            reserve_attempt(restarted, **args)
        record_outcome(restarted, ledger_id=reservation, success=False,
                       http_status=200, error_kind="PARSE")
        with pytest.raises(RuntimeError, match="already finalized"):
            record_outcome(restarted, ledger_id=reservation, success=True, http_status=200)
        assert restarted.execute("""
            SELECT attempt_status,http_status,error_kind FROM oddspapi_request_ledger
            WHERE oddspapi_request_ledger_id=%s
        """, (reservation,)).fetchone() == ("FAILURE",200,"PARSE")
        assert month_to_date_count(restarted, month="2026-09") == 1


def test_ledger_never_reserves_inside_rollbackable_outer_transaction(lab, monkeypatch):
    """Real restricted login: a savepoint cannot authorize a billable socket."""
    from sports_edge_tennis.live import oddspapi
    from sports_edge_tennis.live.oddspapi_ledger import OddspapiLedgerBinding
    dsn = lab.dsns[lab.plan.app]
    calls = []
    monkeypatch.setattr(oddspapi.requests, "get", lambda *a, **k: calls.append(a))
    def invoke(conn):
        ledger = OddspapiLedgerBinding(conn=conn,
            config=OddspapiLedgerConfig(monthly_limit=2, reserve=1),
            request_purpose="DISCOVERY", classification="PRODUCTION",
            correlation_id="isolated-transaction-boundary")
        return oddspapi._get_json("https://example.invalid", params={},
                                  timeout=1, label="synthetic", ledger=ledger)
    with psycopg.connect(dsn, autocommit=True) as app:
        with app.transaction():
            with pytest.raises(RuntimeError, match="idle autocommit"):
                invoke(app)
        assert app.execute("SELECT count(*) FROM oddspapi_request_ledger").fetchone()[0] == 0
    with psycopg.connect(dsn, autocommit=False) as app:
        with pytest.raises(RuntimeError, match="idle autocommit"):
            invoke(app)
    assert calls == []


def test_ledger_serializes_last_slot_under_repeatable_read_default(lab):
    """Independent real logins competing for one remaining reservation."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from psycopg import IsolationLevel

    dsn = lab.dsns[lab.plan.app]
    barrier = Barrier(2)
    def compete():
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.isolation_level = IsolationLevel.REPEATABLE_READ
            barrier.wait(timeout=10)
            try:
                reserve_attempt(conn, config=OddspapiLedgerConfig(monthly_limit=2,reserve=1),
                    endpoint="synthetic-race", request_purpose="DISCOVERY",
                    classification="PRODUCTION", now=_utc(10))
            except OddspapiBudgetExceeded:
                return "blocked"
            return "reserved"
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: compete(), range(2)))
    assert sorted(outcomes) == ["blocked", "reserved"]
    with psycopg.connect(dsn,autocommit=True) as conn:
        assert month_to_date_count(conn,month="2026-09") == 1


def test_private_evidence_and_generation_control_permissions(lab):
    """Migrations 0027-0029 must be usable by the runtime, read-only elsewhere."""
    owner = psycopg.connect(lab.dsns[lab.plan.owner], autocommit=True)
    app = psycopg.connect(lab.dsns[lab.plan.app], autocommit=True)
    research = psycopg.connect(lab.dsns[lab.plan.research], autocommit=True)
    dashboard = psycopg.connect(lab.dsns[lab.plan.dashboard], autocommit=True)
    try:
        for table in ("private_agent2_input_evidence", "private_settlement_dispute_events"):
            assert app.execute(
                "SELECT has_table_privilege(current_user, %s, 'INSERT')", (table,)
            ).fetchone()[0] is True
            assert research.execute(
                "SELECT has_table_privilege(current_user, %s, 'SELECT')", (table,)
            ).fetchone()[0] is True
            assert research.execute(
                "SELECT has_table_privilege(current_user, %s, 'INSERT')", (table,)
            ).fetchone()[0] is False
            assert dashboard.execute(
                "SELECT has_table_privilege(current_user, %s, 'SELECT')", (table,)
            ).fetchone()[0] is False

        assert app.execute(
            "SELECT has_table_privilege(current_user, 'input_generation_revisions', 'SELECT')"
        ).fetchone()[0] is True
        assert app.execute(
            "SELECT has_function_privilege(current_user, "
            "'public.lock_input_generation_revisions()', 'EXECUTE')"
        ).fetchone()[0] is True
        for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            assert app.execute(
                "SELECT has_table_privilege(current_user, "
                "'input_generation_revisions', %s)",
                (verb,),
            ).fetchone()[0] is False

        definer, owner_name = owner.execute(
            "SELECT p.prosecdef, pg_get_userbyid(p.proowner) "
            "FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
            "WHERE n.nspname='public' AND p.proname='bump_input_generation_revision'"
        ).fetchone()
        assert definer is True
        assert owner_name == lab.plan.owner
        assert owner.execute(
            "SELECT count(*) FROM input_generation_revisions"
        ).fetchone()[0] == 22  # 21 from 0029 + source_stat_receipt_history from 0030

        # Migration 0030: the runtime owns the admission state, the restricted
        # research role must not read or write the receipt ledger, and the
        # dashboard has no need for it.
        mutable = {
            "source_stat_receipt_state",
            "source_stat_contest",
            "reference_invalidation_generation",
        }
        for table in (
            "source_stat_receipt_state", "source_stat_receipt_history",
            "source_stat_conflict_quarantine", "source_stat_contest",
            "reference_invalidation_generation",
        ):
            assert app.execute(
                "SELECT has_table_privilege(current_user, %s, 'INSERT')", (table,),
            ).fetchone()[0] is True
            assert app.execute(
                "SELECT has_table_privilege(current_user, %s, 'UPDATE')", (table,),
            ).fetchone()[0] is (table in mutable)
            assert research.execute(
                "SELECT has_table_privilege(current_user, %s, 'SELECT')", (table,)
            ).fetchone()[0] is False
            assert dashboard.execute(
                "SELECT has_table_privilege(current_user, %s, 'SELECT')", (table,)
            ).fetchone()[0] is False
            assert research.execute(
                "SELECT has_table_privilege(current_user, %s, 'SELECT')", (table,)
            ).fetchone()[0] is False
            assert dashboard.execute(
                "SELECT has_table_privilege(current_user, %s, 'SELECT')", (table,)
            ).fetchone()[0] is False
        for verb in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            assert research.execute(
                "SELECT has_table_privilege(current_user, "
                "'source_stat_receipt_history', %s)", (verb,),
            ).fetchone()[0] is False
    finally:
        for conn in (owner, app, research, dashboard):
            conn.close()
