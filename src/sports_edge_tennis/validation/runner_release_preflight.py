"""Read-only sentinel preflight for the proposed runner-only release.

Never invokes bootstrap, runner, provider or publication operations. Passing
sentinels is necessary, not a complete schema equivalence or release check.
"""
from sports_edge_tennis.live import production_batch as pb
from sports_edge_tennis.data.model_identity_bridge import schema_state as bridge_state

LEDGER_COLUMNS = {
    "oddspapi_request_ledger": {
        "oddspapi_request_ledger_id","requested_at","billing_month","endpoint","bookmaker",
        "tournament_chunk_size","request_purpose","classification","attempt_status",
        "http_status","retry_sequence","correlation_id","error_kind","created_at",
    },
    "oddspapi_event_identity_cache": {
        "canonical_match_id","sportradar_event_id","oddspapi_event_id","betradar_id",
        "oddspapi_tournament_id","player_orientation","resolution_status",
        "scheduled_start","resolved_at","last_verified_at",
    },
}
LEDGER_INDEXES = {
    "idx_oddspapi_request_ledger_month","idx_oddspapi_request_ledger_requested_at",
    "idx_oddspapi_event_identity_betradar",
}

def ledger_sentinels(conn):
    rows=conn.execute("""SELECT table_name,column_name FROM information_schema.columns
        WHERE table_schema='public' AND table_name=ANY(%s)""",(list(LEDGER_COLUMNS),)).fetchall()
    missing=sorted(f"{table}.{col}" for table,cols in LEDGER_COLUMNS.items()
                   for col in cols if (table,col) not in set(rows))
    indexes=conn.execute("""SELECT c.relname FROM pg_class c JOIN pg_namespace n
        ON n.oid=c.relnamespace JOIN pg_index i ON i.indexrelid=c.oid
        WHERE n.nspname='public' AND c.relname=ANY(%s)
          AND i.indisvalid AND i.indisready""",(sorted(LEDGER_INDEXES),)).fetchall()
    missing_indexes=sorted(LEDGER_INDEXES-{r[0] for r in indexes})
    return {"present":not missing and not missing_indexes,"missing_columns":missing,
            "missing_indexes":missing_indexes}

def inspect_runner_schema(conn, *, require_oddspapi=True):
    if not conn.autocommit or conn.info.transaction_status.name!="IDLE":
        raise ValueError("dedicated idle autocommit connection required")
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute("SET LOCAL statement_timeout='15s'")
        if conn.execute("SHOW transaction_read_only").fetchone()[0]!="on":
            raise RuntimeError("read-only transaction required")
        checks={
            "quarter_kelly":pb._quarter_kelly_schema_state(conn)==(True,pb._STAKING_CONSTRAINTS),
            "publication_control":pb._publication_control_schema_state(conn)==(True,True),
            "model_identity_bridge":bridge_state(conn)==(True,True),
            "strict_manager_v2":pb._strict_manager_v2_schema_state(conn)==(True,True),
            "prediction_abstention":pb._prediction_abstention_schema_state(conn)==(True,pb._PREDICTION_ABSTENTION_CONSTRAINTS,True),
            "tournament_identity_corrections":pb._tournament_identity_corrections_schema_state(conn)==(True,True),
            "provider_fixture_metadata":pb._provider_fixture_metadata_schema_state(conn)==(True,True),
            "a3_support_diagnostics":pb._a3_support_diagnostics_schema_state(conn)==(True,True),
        }
        ledger=ledger_sentinels(conn) if require_oddspapi else None
        if ledger is not None:
            checks["oddspapi_ledger"]=ledger["present"]
        # Missing control event is not equivalent to a confirmed HALT.
        action=None
        if checks["publication_control"]:
            row=conn.execute("""SELECT action::text FROM publication_control_events
                ORDER BY created_at DESC,publication_control_event_id DESC LIMIT 1""").fetchone()
            action=row[0] if row else None
    return {"checks":checks,"ledger":ledger,"publication_control":action,
            "sentinels_ready":all(checks.values()),"halt_confirmed":action=="HALT",
            "read_only":True,"provider_calls":0,
            "startup_ddl_free_verified":False,"full_schema_equivalence_verified":False,
            "release_authorized":False}
