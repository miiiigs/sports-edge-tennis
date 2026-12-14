"""Least-privilege PostgreSQL roles for the tennis runtime.

This module is the reviewable source of truth for operational role boundaries.
It intentionally separates ownership (DDL), the runtime application, research
read-only access and the dashboard reader. It never provisions reference data,
runs migrations or prints credentials.

The grant matrix is derived from the actual SQL paths under ``src``:

* the live runner appends predictions, odds, identity, health and ledger rows;
* lifecycle tables (``ingest_runs``, ``prediction_runs``) and publication state
  are updated in place;
* ``live_model_state_checkpoints`` and ``oddspapi_event_identity_cache`` are
  derived caches; the runtime may delete stale entries from these only;
* historical observation tables are append-only and never deleted at runtime.

Broad ``SELECT`` is deliberate: candidate selection, history reads and
reconciliation legitimately span most tables. ``INSERT`` is limited to tables
with an append path. ``UPDATE`` is limited to mutable lifecycle/state tables.
No role other than the owner receives DDL, ``TRUNCATE`` or administrative
attributes.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from psycopg import Connection, sql

APP_ROLE = "tennis_app"
RESEARCH_ROLE = "tennis_research"
DASHBOARD_ROLE = "tennis_dashboard"
OWNER_ROLE = "tennis_owner"

# ---------------------------------------------------------------------------
# Grant matrix
# ---------------------------------------------------------------------------

# Tables appended by the runtime (live cycle, settlement, backfills, repair).
APP_INSERT_TABLES = frozenset(
    {
        # Migration 0025 writes these from SECURITY INVOKER triggers on players and
        # player_aliases, so the application role needs INSERT even though the
        # application never inserts them directly. Their own append-only triggers
        # still forbid UPDATE and DELETE, so this is not a rewrite grant.
        "player_name_versions",
        "player_alias_versions",
        "acquisition_pending",
        "source_stat_receipt_state",
        "source_stat_receipt_history",
        "source_stat_conflict_quarantine",
        "source_stat_contest",
        "reference_invalidation_generation",
        "a2_history_data_regimes",
        "a3_support_diagnostics",
        "agent_config_versions",
        "cross_provider_match_reconciliations",
        "data_health_checks",
        "decision_agents",
        "decision_clv",
        "decision_odds_snapshots",
        "decision_settlements",
        "decisions",
        "identity_resolution_candidates",
        "identity_resolution_events",
        "identity_resolution_provenance",
        "ingest_runs",
        "live_model_state_checkpoints",
        "history_refresh_checkpoints",
        "manager_consensus_results",
        "manager_policy_versions",
        "market_policy_versions",
        "match_result_observations",
        "match_source_ids",
        "match_stat_observations",
        "match_version_sources",
        "match_versions",
        "matches",
        "model_identity_bridge_events",
        "odds_snapshots",
        "oddspapi_event_identity_cache",
        "oddspapi_event_identity_history",
        "oddspapi_request_ledger",
        "player_aliases",
        "player_source_ids",
        "players",
        "prediction_feature_snapshots",
        "prediction_run_targets",
        "prediction_runs",
        "predictions",
        "private_agent2_input_evidence",
        "private_settlement_dispute_events",
        "provider_bookmaker_mappings",
        "provider_fixture_metadata",
        "rating_snapshots",
        "raw_odds_observations",
        "tournament_editions",
        "tournament_identity_corrections",
        "tournament_source_ids",
        "tournaments",
        # Append-only operational lanes added after the original matrix review.
        # Confirmed runtime write targets (INSERT only, append-only guarded):
        "decision_close_evidence",
        "decision_veto_audits",
        "shadow_strategy_clv",
        "shadow_strategy_observation_odds",
        "shadow_strategy_observations",
        "shadow_strategy_positions",
        "shadow_strategy_registry",
        "shadow_strategy_runs",
        "shadow_strategy_settlements",
        "type_b_scan_runs",
        "type_b_value_signals",
    }
)

# Mutable runtime state. Everything else is append-only or reference data.
APP_UPDATE_TABLES = frozenset(
    {
        # Durable acquisition state machine: PENDING -> CAPTURED/terminal. DELETE
        # is deliberately not granted so captured evidence cannot be silently
        # removed by the runtime.
        "acquisition_pending",
        "source_stat_receipt_state",
        "source_stat_contest",
        "reference_invalidation_generation",
        "decisions",  # one-way published_at transition
        "ingest_runs",  # RUNNING -> terminal
        "live_model_state_checkpoints",  # derived cache upsert
        "history_refresh_checkpoints",  # durable refresh progress
        "oddspapi_event_identity_cache",  # verified identity upsert
        "player_aliases",  # last_observed_at upsert
        "prediction_runs",  # RUNNING -> finalized/terminal
        "tournament_editions",  # surface/format repair
    }
)

# Only derived caches may be deleted by the runtime. Identity invalidation
# removes a stale mapping, not canonical identity or append-only history.
APP_DELETE_TABLES = frozenset({"live_model_state_checkpoints", "oddspapi_event_identity_cache"})

# Row-lock-only tables. The runtime must be able to take a `SELECT ... FOR
# UPDATE` lock on these rows because an owner-provisioned guard trigger does so
# while inserting their children (``guard_market_decision_insert`` locks the
# ``manager_consensus_results`` parent of a market decision). These tables are
# append-only and carry ``trg_*_append_only_mutation`` triggers, so the grant
# enables row locking and cannot be used to mutate or delete history: an actual
# UPDATE or DELETE still raises from the trigger regardless of the grant.
APP_LOCK_ONLY_TABLES = frozenset({"manager_consensus_results"})

# Column-level UPDATE for lifecycle transitions that must not become a general
# row-write grant. The OddsPapi request ledger reserves an attempt and then
# finalises exactly these four columns (``record_outcome``); endpoint, bookmaker,
# correlation id and billing month stay immutable after reservation.
APP_COLUMN_UPDATE: dict[str, tuple[str, ...]] = {
    "oddspapi_request_ledger": (
        "attempt_status",
        "http_status",
        "error_kind",
        "retry_sequence",
    ),
}

# The checkpoint table is provisioned by the owner, not created at runtime.
CHECKPOINT_TABLE = "live_model_state_checkpoints"

OPTIONAL_LATER_TABLES = frozenset(
    {
        "prediction_feature_snapshots",
        "oddspapi_event_identity_history",
        "private_agent2_input_evidence",
        "private_settlement_dispute_events",
        "identity_resolution_provenance",
    }
)

# Ledgers provisioned by explicit owner setup tooling rather than the migration
# manifest. Grants are applied only for tables that exist; a fresh schema leaves
# the matching runner lane in verify-only mode, where it fails closed.
RUNTIME_PROVISIONED_TABLES = frozenset(
    {
        "history_refresh_checkpoints",
        "decision_close_evidence",
        "decision_veto_audits",
        "shadow_strategy_clv",
        "shadow_strategy_observation_odds",
        "shadow_strategy_observations",
        "shadow_strategy_positions",
        "shadow_strategy_registry",
        "shadow_strategy_runs",
        "shadow_strategy_settlements",
        "type_b_scan_runs",
        "type_b_value_signals",
    }
)

RESEARCH_TABLES = frozenset(
    {
        # Dec9 independent stored-evidence reader joins normalized book mappings;
        # the request ledger supports restricted read-only quota reconciliation.
        "provider_bookmaker_mappings",
        "oddspapi_request_ledger",
        # PIT identity/model-input lineage: Agent 1/2 history reconstruction
        # reads version sources, aliases and rating snapshots; the model policy
        # and HALT evidence are required to reproduce an issued forecast.
        "agent_config_versions",
        "match_version_sources",
        "player_alias_versions",
        "player_aliases",
        "player_name_versions",
        "publication_control_events",
        "rating_snapshots",
        "a2_history_data_regimes",
        "decision_agents",
        "decision_clv",
        "decision_odds_snapshots",
        "decision_settlements",
        "decisions",
        "ingest_runs",
        "manager_consensus_results",
        "manager_policy_versions",
        "market_policy_versions",
        "match_result_observations",
        "match_source_ids",
        "match_stat_observations",
        "match_versions",
        "matches",
        "model_identity_bridge_events",
        "odds_snapshots",
        "player_source_ids",
        "players",
        "identity_resolution_provenance",
        "prediction_feature_snapshots",
        "prediction_run_targets",
        "prediction_runs",
        "predictions",
        "private_agent2_input_evidence",
        "private_settlement_dispute_events",
        "raw_odds_observations",
        "tournament_editions",
        "tournament_source_ids",
        "tournaments",
    }
)

DASHBOARD_TABLES = frozenset(
    {
        # Actual authenticated production route reads, verified Dec 8.
        "player_source_ids",
        "agent_config_versions",
        "decision_veto_audits",
        "oddspapi_request_ledger",
        "publication_control_events",  # fail-closed current offer containment
        "decision_close_evidence",  # read-only CLV summary
        "a3_support_diagnostics",
        "data_health_checks",
        "decision_agents",
        "decision_clv",
        "decision_odds_snapshots",
        "decision_settlements",
        "decisions",
        "ingest_runs",
        "manager_consensus_results",
        "manager_policy_versions",
        "market_policy_versions",
        "match_result_observations",
        "match_source_ids",
        "match_versions",
        "matches",
        "odds_snapshots",
        "players",
        "prediction_feature_snapshots",
        "prediction_run_targets",
        "prediction_runs",
        "predictions",
        "provider_bookmaker_mappings",
        "provider_fixture_metadata",
        "raw_odds_observations",
        "tournament_editions",
        "tournaments",
    }
)


@dataclass(frozen=True)
class RolePlan:
    owner: str = OWNER_ROLE
    app: str = APP_ROLE
    research: str = RESEARCH_ROLE
    dashboard: str = DASHBOARD_ROLE


@dataclass
class ProvisionReport:
    created: list[str] = field(default_factory=list)
    ownership_transferred: int = 0
    app_tables: int = 0
    research_tables: int = 0
    dashboard_tables: int = 0
    checkpoint_provisioned: bool = False


def _ident(name: str) -> sql.Identifier:
    return sql.Identifier(name)


def _role_exists(conn: Connection, name: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
        is not None
    )


def _create_login(conn: Connection, name: str, password: str | None) -> bool:
    """Create or update a login without ever sending a plaintext password.

    The password is converted to a SCRAM-SHA-256 verifier locally, so the value
    cannot appear in the server statement log, ``pg_stat_activity`` or an error
    context.
    """
    from sports_edge_tennis.ops.credential_store import scram_sha256_verifier

    if _role_exists(conn, name):
        if password is not None:
            conn.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    _ident(name), sql.Literal(scram_sha256_verifier(password))
                )
            )
        return False
    secret = (
        sql.Literal(scram_sha256_verifier(password))
        if password is not None
        else sql.SQL("NULL")
    )
    conn.execute(
        sql.SQL(
            "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
            "NOREPLICATION NOBYPASSRLS PASSWORD {}"
        ).format(_ident(name), secret)
    )
    return True


def transfer_ownership(conn: Connection, owner: str, database: str) -> int:
    """Make ``owner`` own the database, schema and public objects.

    Deliberately avoids ``REASSIGN OWNED``: that command also rewrites shared
    object ownership and is too broad for a runtime cutover. Run as a superuser
    or as the current object owner.
    """
    conn.execute(
        sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
            _ident(database), _ident(owner)
        )
    )
    conn.execute(
        sql.SQL("ALTER SCHEMA public OWNER TO {}").format(_ident(owner))
    )
    count = 0
    rows = conn.execute(
        """
        SELECT c.relname, c.relkind
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r','p','S','v','m')
          AND NOT (
            c.relkind = 'S' AND EXISTS (
              SELECT 1 FROM pg_depend d
              WHERE d.objid = c.oid AND d.classid = 'pg_class'::regclass
                AND d.deptype IN ('a','i')
            )
          )
        """
    ).fetchall()
    for relname, relkind in rows:
        statement = {
            "r": "ALTER TABLE public.{} OWNER TO {}",
            "p": "ALTER TABLE public.{} OWNER TO {}",
            "S": "ALTER SEQUENCE public.{} OWNER TO {}",
            "v": "ALTER VIEW public.{} OWNER TO {}",
            "m": "ALTER MATERIALIZED VIEW public.{} OWNER TO {}",
        }[relkind]
        conn.execute(
            sql.SQL(statement).format(_ident(relname), _ident(owner))
        )
        count += 1
    for (procedure,) in conn.execute(
        """
        SELECT p.oid::regprocedure::text
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
        """
    ).fetchall():
        conn.execute(
            sql.SQL("ALTER FUNCTION {} OWNER TO {}").format(
                sql.SQL(procedure), _ident(owner)
            )
        )
        count += 1
    return count


def provision_checkpoint_table(conn: Connection) -> None:
    """Owner-only provisioning of the derived checkpoint table."""
    from sports_edge_tennis.runner.live_model_cache import (
        ensure_live_model_checkpoint_table,
    )

    ensure_live_model_checkpoint_table(conn)


def _grant_tables(conn: Connection, role: str, tables: frozenset[str], verbs: str) -> int:
    if not tables:
        return 0
    conn.execute(
        sql.SQL("GRANT {} ON {} TO {}").format(
            sql.SQL(verbs),
            sql.SQL(", ").join(
                sql.SQL("public.{}").format(_ident(t)) for t in sorted(tables)
            ),
            _ident(role),
        )
    )
    return len(tables)


def provision_roles(
    conn: Connection,
    *,
    database: str,
    plan: RolePlan | None = None,
    owner_password: str | None = None,
    app_password: str | None = None,
    research_password: str | None = None,
    dashboard_password: str | None = None,
    transfer: bool = True,
) -> ProvisionReport:
    """Provision or update the four operational roles.

    ``conn`` must be an autocommit connection with permission to create roles
    and transfer ownership (superuser in the disposable lab, database owner in
    production). Passwords are optional; when omitted an existing role keeps its
    credential and a new role is created without a password (reported, not
    printed).
    """
    report = ProvisionReport()
    plan = plan or RolePlan()
    for name, password in (
        (plan.owner, owner_password),
        (plan.app, app_password),
        (plan.research, research_password),
        (plan.dashboard, dashboard_password),
    ):
        if _create_login(conn, name, password):
            report.created.append(name)

    if transfer:
        report.ownership_transferred = transfer_ownership(conn, plan.owner, database)

    # Database-level: no PUBLIC create/temp/connect; explicit CONNECT only.
    conn.execute(
        sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(_ident(database))
    )
    conn.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}, {}, {}").format(
            _ident(database),
            _ident(plan.owner),
            _ident(plan.app),
            _ident(plan.research),
            _ident(plan.dashboard),
        )
    )

    # Schema-level: USAGE only for runtime roles. DDL stays with the owner.
    conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
    for name in (plan.app, plan.research, plan.dashboard):
        conn.execute(
            sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(_ident(name))
        )
        conn.execute(
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(_ident(name))
        )

    tables = [r[0] for r in conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname='public'"
    ).fetchall()]
    available = set(tables)
    missing = (
        (APP_INSERT_TABLES | APP_UPDATE_TABLES | APP_DELETE_TABLES | APP_LOCK_ONLY_TABLES)
        - available
        - OPTIONAL_LATER_TABLES
        - RUNTIME_PROVISIONED_TABLES
        - {CHECKPOINT_TABLE}
    )
    if missing:
        raise RuntimeError(
            "grant matrix references tables that do not exist: "
            + ",".join(sorted(missing))
        )

    # Application runtime. Schema 0001-0022 (PR456-compatible) predates the
    # optional 0023/0024 research tables; grant only what exists.
    conn.execute(
        sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA public TO {}").format(
            _ident(plan.app)
        )
    )
    report.app_tables += len(available)
    report.app_tables += _grant_tables(
        conn, plan.app, APP_INSERT_TABLES & available, "INSERT"
    )
    report.app_tables += _grant_tables(
        conn, plan.app, APP_UPDATE_TABLES & available, "UPDATE"
    )
    report.app_tables += _grant_tables(
        conn, plan.app, APP_LOCK_ONLY_TABLES & available, "UPDATE"
    )
    report.app_tables += _grant_tables(
        conn, plan.app, APP_DELETE_TABLES & available, "DELETE"
    )
    # Publication control: runtime may append HALT records but must not supply
    # the operator-only actor column, so it cannot insert ENABLE.
    conn.execute(
        sql.SQL("REVOKE INSERT ON public.publication_control_events FROM {}").format(
            _ident(plan.app)
        )
    )
    conn.execute(
        sql.SQL(
            "GRANT INSERT (action, source, reason, created_at) "
            "ON public.publication_control_events TO {}"
        ).format(_ident(plan.app))
    )
    # Ledger lifecycle: column-level UPDATE only (see APP_COLUMN_UPDATE).
    for table, columns in APP_COLUMN_UPDATE.items():
        if table not in available:
            continue
        conn.execute(
            sql.SQL("REVOKE UPDATE ON public.{} FROM {}").format(
                _ident(table), _ident(plan.app)
            )
        )
        conn.execute(
            sql.SQL("GRANT UPDATE ({}) ON public.{} TO {}").format(
                sql.SQL(", ").join(_ident(c) for c in columns),
                _ident(table),
                _ident(plan.app),
            )
        )
    conn.execute(
        sql.SQL(
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}"
        ).format(_ident(plan.app))
    )
    conn.execute(
        sql.SQL("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC")
    )
    conn.execute(
        sql.SQL("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {}").format(
            _ident(plan.app)
        )
    )

    # Research: authorized prediction history, SELECT only.
    report.research_tables = _grant_tables(
        conn, plan.research, RESEARCH_TABLES & available, "SELECT"
    )
    conn.execute(
        sql.SQL("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES "
                "IN SCHEMA public FROM {}").format(_ident(plan.research))
    )

    # Dashboard: presentation read model, SELECT only.
    report.dashboard_tables = _grant_tables(
        conn, plan.dashboard, DASHBOARD_TABLES & available, "SELECT"
    )

    # Session hardening. Read-only is defence in depth, not a substitute for
    # the missing write grants.
    conn.execute(
        sql.SQL("ALTER ROLE {} SET default_transaction_read_only = off").format(
            _ident(plan.app)
        )
    )
    conn.execute(
        sql.SQL("ALTER ROLE {} SET statement_timeout = '60s'").format(
            _ident(plan.app)
        )
    )
    conn.execute(
        sql.SQL(
            "ALTER ROLE {} SET idle_in_transaction_session_timeout = '120s'"
        ).format(_ident(plan.app))
    )
    for name, timeout in ((plan.research, "30s"), (plan.dashboard, "15s")):
        conn.execute(
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(
                _ident(name)
            )
        )
        conn.execute(
            sql.SQL("ALTER ROLE {} SET statement_timeout = {}").format(
                _ident(name), sql.Literal(timeout)
            )
        )

    # Future migrations under the owner keep read access in sync. Write grants
    # are deliberately not defaulted; they require review of this matrix.
    conn.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
            "GRANT SELECT ON TABLES TO {}, {}, {}"
        ).format(
            _ident(plan.owner),
            _ident(plan.app),
            _ident(plan.research),
            _ident(plan.dashboard),
        )
    )
    return report


def drop_roles(conn: Connection, plan: RolePlan | None = None) -> None:
    """Drop non-owner roles after revoking their grants. Lab/test cleanup only."""
    plan = plan or RolePlan()
    for name in (plan.app, plan.research, plan.dashboard):
        if _role_exists(conn, name):
            conn.execute(
                sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(
                    _ident(name)
                )
            )
            conn.execute(
                sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(
                    _ident(name)
                )
            )
            conn.execute(
                sql.SQL("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM {}").format(
                    _ident(name)
                )
            )
            conn.execute(
                sql.SQL("REVOKE ALL ON SCHEMA public FROM {}").format(_ident(name))
            )
            conn.execute(sql.SQL("DROP OWNED BY {}").format(_ident(name)))
            conn.execute(sql.SQL("DROP ROLE {}").format(_ident(name)))
