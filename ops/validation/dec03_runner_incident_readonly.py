"""Read-only production incident diagnostic, schema 0022 compatible.

Run only from an authorized environment. No credentials, provider responses,
error_summary, notes, SQL text or raw exception messages are printed. No
runner invocation, provider request, publication change or database write.
"""
from __future__ import annotations
import argparse
import json
import os
from datetime import UTC, datetime, timedelta
import psycopg

SCHEMA_MARKERS = (
    "publication_control_events","prediction_feature_snapshots",
    "oddspapi_event_identity_history","player_name_versions","player_alias_versions",
    "identity_resolution_provenance","forward_experiment_freezes","forward_originals",
    "forward_delivery_events","forward_settlement_events","forward_fixture_expectations",
)


def inspect(conn, *, since):
    if since.utcoffset() is None:
        raise ValueError("aware incident cutoff required")
    if conn.execute("SHOW transaction_read_only").fetchone()[0] != "on":
        raise ValueError("read-only connection required")
    now = conn.execute("SELECT now()").fetchone()[0]
    if not now-timedelta(days=7) <= since <= now:
        raise ValueError("incident window must be within seven days")
    control = conn.execute("""SELECT publication_control_event_id,action,source,created_at
        FROM publication_control_events ORDER BY created_at DESC,publication_control_event_id DESC LIMIT 1""").fetchone()
    halt = control[3] if control and control[1]=="HALT" else None
    publications = conn.execute("""SELECT count(*),max(published_at) FROM decisions
        WHERE published_at > %s""",(halt,)).fetchone() if halt else None
    runs = conn.execute("""SELECT prediction_run_id,run_status,as_of,started_at,prediction_finalized_at,ended_at
        FROM prediction_runs WHERE started_at >= %s ORDER BY started_at DESC,prediction_run_id DESC LIMIT 40""",(since,)).fetchall()
    ingest = conn.execute("""SELECT source_system,status::text,count(*),max(finished_at)
        FROM ingest_runs WHERE started_at >= %s GROUP BY source_system,status ORDER BY source_system,status""",(since,)).fetchall()
    health = conn.execute("""SELECT source_system,status::text,freshness_state::text,count(*),max(checked_at)
        FROM data_health_checks WHERE checked_at >= %s
        GROUP BY source_system,status,freshness_state ORDER BY source_system,status,freshness_state""",(since,)).fetchall()
    quota = conn.execute("""SELECT classification,attempt_status,http_status,count(*)
        FROM oddspapi_request_ledger WHERE requested_at >= %s
        GROUP BY classification,attempt_status,http_status ORDER BY classification,attempt_status,http_status""",(since,)).fetchall()
    originals=conn.execute("""SELECT count(*),count(DISTINCT match_id) FROM predictions
        WHERE prediction_run_id=2898 AND match_id BETWEEN 134650 AND 134654""").fetchone()
    markers={name:conn.execute("SELECT to_regclass(%s) IS NOT NULL",("public."+name,)).fetchone()[0]
             for name in SCHEMA_MARKERS}
    return {"audit_utc":now,"since_utc":since,"read_only":True,
        "latest_control":dict(zip(("id","action","source","created_at"),control)) if control else None,
        "new_publications_after_current_halt":publications[0] if publications else None,
        "latest_publication_after_current_halt":publications[1] if publications else None,
        "recent_prediction_runs":[dict(zip(("id","status","cutoff","started","finalized","ended"),r)) for r in runs],
        "ingest_counts_by_source_status":ingest,"health_counts_by_source_status_freshness":health,
        "request_counts_by_class_status_http":quota,"dec1_original_agent_rows":originals[0],
        "dec1_original_fixtures":originals[1],"schema_markers":markers,
        "root_cause_certified":False,"provider_calls":0,"database_writes":0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since",required=True)
    args=parser.parse_args()
    try:
        since=datetime.fromisoformat(args.since.replace("Z","+00:00"))
        if since.utcoffset() is None:
            raise ValueError("aware incident cutoff required")
        since=since.astimezone(UTC)
        dsn=os.environ.get("TENNIS_DATABASE_URL") or os.environ.get("DATABASE_URL")
        if not dsn:
            raise ValueError("database connection unavailable")
        with psycopg.connect(dsn,connect_timeout=5,
                options="-c default_transaction_read_only=on -c statement_timeout=15000") as conn:
            result=inspect(conn,since=since)
        print(json.dumps(result,default=str,sort_keys=True,indent=2))
        return 0
    except (ValueError,psycopg.Error) as exc:
        print("READ_ONLY_INCIDENT_AUDIT_FAILED "+type(exc).__name__)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
