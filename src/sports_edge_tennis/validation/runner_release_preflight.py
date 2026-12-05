"""Read-only sentinel preflight for the proposed runner-only release.

Never invokes bootstrap, runner, provider or publication operations. Passing
sentinels is necessary, not a complete schema equivalence or release check.
"""
from decimal import Decimal
from sports_edge_tennis.market.contracts import MARKET_POLICY_KEY, MARKET_POLICY_CURRENT_VERSION
from sports_edge_tennis.live.oddspapi import ODDSPAPI_PLAN_BOOKMAKERS
from sports_edge_tennis.live.oddspapi_bootstrap import MAPPINGS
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

def reference_data_sentinels(conn, *, require_oddspapi, require_pinnapi=False):
    """Inspect exact frozen policy and currently effective mappings, without seeding.

    Missing or contradictory data blocks release review. A future-dated latest
    mapping is separately rejected because startup and normalization may select
    different versions. These are not claims of full schema equivalence.
    """
    row=conn.execute("""SELECT market_policy_version_id,atp_main_min_edge_pct,
        challenger_min_edge_pct,long_price_threshold,long_price_min_edge_pct,
        default_devig_method::text,sharp_reference_policy_code::text,
        odds_max_staleness_minutes,type_b_enabled
        FROM market_policy_versions WHERE policy_key=%s AND policy_version=%s
        """,(MARKET_POLICY_KEY,MARKET_POLICY_CURRENT_VERSION)).fetchone()
    expected=(Decimal("0.05"),Decimal("0.08"),Decimal("4"),Decimal("0.08"),
              "POWER","PINNACLE_SHARP",15,False)
    policy={"present":row is not None,"equivalent":row is not None and tuple(row[1:])==expected,
            "policy_id":row[0] if row else None}
    mappings={}
    expected_mappings={("ODDSPAPI",key):(code,klass) for key,code,klass in MAPPINGS}
    keys=[]
    if require_oddspapi:
        keys.extend(("ODDSPAPI",key) for key in ODDSPAPI_PLAN_BOOKMAKERS)
    if require_pinnapi:
        from sports_edge_tennis.live.bootstrap import PINNAPI_PROVIDER_CODE,PINNAPI_BOOKMAKER_KEY
        keys.append((PINNAPI_PROVIDER_CODE,PINNAPI_BOOKMAKER_KEY))
        expected_mappings[keys[-1]]=("PINNACLE","SHARP")
    for provider,key in keys:
        mapping=conn.execute("""SELECT bookmaker_code,normalization_class::text,
            effective_from<=transaction_timestamp(),created_at<=transaction_timestamp()
            FROM provider_bookmaker_mappings WHERE provider_code=%s AND provider_bookmaker_key=%s
            ORDER BY effective_from DESC,mapping_version DESC,provider_bookmaker_mapping_id DESC LIMIT 1
            """,(provider,key)).fetchone()
        expected_identity=expected_mappings.get((provider,key))
        ready=bool(mapping and mapping[2] and mapping[3] and
                   expected_identity is not None and tuple(mapping[:2])==expected_identity)
        mappings[f"{provider}:{key}"]={"present":mapping is not None,"ready":ready,
            "identity":list(mapping[:2]) if mapping else None,
            "effective":bool(mapping and mapping[2] and mapping[3])}
    offered=[m["identity"][0] for m in mappings.values() if m["present"] and m["identity"][1]=="OFFERED"]
    distinct=len(offered)==len(set(offered))
    return {"policy":policy,"mappings":mappings,"distinct_offered_books":distinct,
            "ready":policy["equivalent"] and distinct and all(m["ready"] for m in mappings.values())}


def inspect_runner_schema(conn, *, require_oddspapi=True, require_pinnapi=False):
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
        reference=reference_data_sentinels(conn,require_oddspapi=require_oddspapi,
                                           require_pinnapi=require_pinnapi)
    return {"checks":checks,"ledger":ledger,"publication_control":action,
            "sentinels_ready":all(checks.values()),"halt_confirmed":action=="HALT",
            "read_only":True,"provider_calls":0,
            "reference_data":reference,"reference_data_ready":reference["ready"],
            "startup_ddl_free_verified":False,"full_schema_equivalence_verified":False,
            "release_authorized":False}
