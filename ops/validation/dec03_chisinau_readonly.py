"""Bounded read-only Chisinau incident evidence. No provider calls or writes."""
from __future__ import annotations

import json
import os
from datetime import UTC, datetime
import psycopg
from psycopg.rows import dict_row

FIXTURES = (
    ("Feldbausch", "Rottoli"),
    ("Wehnelt", "de Jonge"),
    ("Blancaneaux", "Planinsek"),
    ("Sanchez Martinez", "Rincon"),
)
DAY = datetime(2026, 12, 3, tzinfo=UTC)
END = datetime(2026, 12, 4, tzinfo=UTC)

def query(conn, sql, params=()):
    return conn.execute(sql, params).fetchall()

def inspect(conn):
    if conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] != "on":
        raise ValueError("read-only transaction required")
    now = conn.execute("SELECT now() AS audit_utc").fetchone()["audit_utc"]
    control = query(conn, """SELECT publication_control_event_id,action::text AS action,
        source::text AS source,created_at FROM publication_control_events
        ORDER BY created_at DESC,publication_control_event_id DESC LIMIT 1""")
    after_halt = None
    if control and control[0]["action"] == "HALT":
        after_halt = query(conn, "SELECT count(*) AS publications, max(published_at) AS latest FROM decisions WHERE published_at > %s", (control[0]["created_at"],))[0]
    output = []
    for a, b in FIXTURES:
        # Candidate lookup only. Do not infer identity or silently choose between duplicates.
        # Use surname fragments, not provider IDs or automatic identity mutation.
        candidates = query(conn, """SELECT DISTINCT mv.match_id,t.canonical_name AS tournament,
                p1.canonical_name AS player_1,p2.canonical_name AS player_2
            FROM match_versions mv JOIN matches m USING (match_id)
            JOIN tournament_editions te USING (tournament_edition_id)
            JOIN tournaments t USING (tournament_id)
            JOIN players p1 ON p1.player_id=mv.player_1_id
            JOIN players p2 ON p2.player_id=mv.player_2_id
            WHERE mv.match_start_at >= %s AND mv.match_start_at < %s
            AND ((translate(lower(p1.canonical_name),'áéíóú','aeiou') LIKE %s AND translate(lower(p2.canonical_name),'áéíóú','aeiou') LIKE %s)
              OR (translate(lower(p1.canonical_name),'áéíóú','aeiou') LIKE %s AND translate(lower(p2.canonical_name),'áéíóú','aeiou') LIKE %s))
            ORDER BY mv.match_id LIMIT 51""",
            (DAY, END, "%"+a.lower()+"%", "%"+b.lower()+"%", "%"+b.lower()+"%", "%"+a.lower()+"%"))
        item = {"requested_pair":[a,b],"candidate_rows":candidates,
                "candidate_lookup_truncated":len(candidates)>50,
                "identity_status":"REVIEW_REQUIRED" if candidates else "NOT_LOCATED_BY_QUERY",
                "independent_archive":"UNVERIFIED","matches":[]}
        ids = sorted({r["match_id"] for r in candidates})
        if len(candidates)>50:
            output.append(item)
            continue
        for match_id in ids:
            versions = query(conn, """SELECT match_version_id,match_start_at,match_status::text,
                player_1_id,player_2_id,source_observed_at,as_of,ingested_at,created_at
                FROM match_versions WHERE match_id=%s
                ORDER BY as_of,match_version_id LIMIT 501""",(match_id,))
            mappings = query(conn, """SELECT source_system,count(*) AS rows,min(created_at) AS first_recorded,
                max(created_at) AS latest_recorded FROM match_source_ids WHERE match_id=%s
                GROUP BY source_system ORDER BY source_system""",(match_id,))
            runs = query(conn, """SELECT pr.prediction_run_id,pr.run_status,pr.as_of,
                pr.started_at,pr.prediction_finalized_at,pr.ended_at,pr.experiment_id,
                pr.prediction_contract_version,pr.parent_prediction_run_id,pr.parent_relation_type,
                mcr.manager_consensus_result_id,mcr.manager_status::text,mcr.reason_code::text,
                mcr.as_of AS manager_cutoff,mcr.created_at AS manager_created_at
                FROM prediction_run_targets rt JOIN prediction_runs pr USING(prediction_run_id)
                LEFT JOIN manager_consensus_results mcr ON mcr.prediction_run_id=rt.prediction_run_id
                    AND mcr.match_id=rt.match_id
                WHERE rt.match_id=%s ORDER BY pr.as_of,pr.prediction_run_id LIMIT 501""",(match_id,))
            predictions = query(conn, """SELECT prediction_id,prediction_run_id,agent_code::text,
                prediction_status::text,abstain_reason_code,selection_side,win_probability,
                model_version,feature_version,experiment_id,as_of,prediction_locked_at,created_at
                FROM predictions WHERE match_id=%s
                ORDER BY as_of,prediction_run_id,prediction_id LIMIT 1501""",(match_id,))
            # Counts and timestamps only: no raw vendor payload or copied quoted prices.
            odds = query(conn, """SELECT source_system,market_status::text,selection_type::text,
                count(*) AS snapshots,min(source_observed_at) AS earliest_observation,
                min(ingested_at) AS earliest_ingest,max(ingested_at) AS latest_ingest
                FROM odds_snapshots WHERE match_id=%s AND market_type='MATCH_WINNER'
                GROUP BY source_system,market_status,selection_type ORDER BY 1,2,3""",(match_id,))
            decisions = query(conn, """SELECT decision_id,prediction_run_id,decision_status::text,
                reason_code::text,as_of,prediction_locked_at,created_at,published_at
                FROM decisions WHERE match_id=%s ORDER BY as_of,decision_id LIMIT 501""",(match_id,))
            item["matches"].append({"match_id":match_id,"versions":versions,"mappings":mappings,
                "runs":runs,"agent_predictions":predictions,"odds_aggregate":odds,"decisions":decisions,
                "truncated":len(versions)>500 or len(runs)>500 or len(predictions)>1500 or len(decisions)>500,
                "raw_provider_availability":"UNKNOWN_WITHOUT_RESPONSE_EVIDENCE",
                "actual_start":"NOT_CERTIFIED_BY_SCHEDULE"})
        output.append(item)
    stats = query(conn, """SELECT stats_reset,temp_files,temp_bytes FROM pg_stat_database
        WHERE datname=current_database()""")
    return {"audit_utc":now,"read_only":True,"provider_calls":0,"database_writes":0,
        "latest_control":control,"publications_after_current_halt":after_halt,
        "database_temp_counters":stats,"fixtures":output,
        "warning":"Candidate matches require identity review; missing rows do not prove provider nonavailability or eligibility. Counters are cumulative; no crash attribution."}

def main():
    dsn=os.environ.get("TENNIS_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not dsn:
        print("CHISINAU_AUDIT_UNAVAILABLE missing_authorized_connection")
        return 2
    try:
        with psycopg.connect(dsn,connect_timeout=5,row_factory=dict_row,
            options="-c default_transaction_read_only=on -c default_transaction_isolation=repeatable\\ read -c statement_timeout=15000") as conn:
            result=inspect(conn)
        print(json.dumps(result,default=str,indent=2))
        return 0
    except (psycopg.Error,ValueError) as exc:
        print("CHISINAU_AUDIT_UNAVAILABLE "+type(exc).__name__)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
