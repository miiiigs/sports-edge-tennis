"""Read-only exact raw-lineage inactive-bookmaker audit and cutoff selection.

No provider requests, mutation, or production acceptance. Preserve the legacy
reports for reproduction. A new strict pair is only timing/availability eligible,
not independently approved identity, publication or commercial clearance.
"""
from __future__ import annotations
import argparse
from collections import defaultdict, Counter
from datetime import datetime, UTC, timedelta
import hashlib
import json
import os
from pathlib import Path
import psycopg
from sports_edge_tennis.odds.normalizer import stable_json, SNAPSHOT_ID_VERSION
from sports_edge_tennis.validation.oddspapi_current_board_review import classify_current_pair

def exact_snapshot(row, slug):
    identity={"provider_code":"ODDSPAPI","provider_event_id":row["event"],
              "provider_bookmaker_key":slug,"provider_market_key":f'{row["event"]}:{slug}:121',
              "provider_observation_key":row["observation_key"],"market_type":"MATCH_WINNER",
              "observation_time":row["observation_time"]}
    return SNAPSHOT_ID_VERSION+":"+hashlib.sha256(stable_json(identity).encode()).hexdigest()

def feed_for_row(row):
    books=row["payload"].get("bookmakerOdds",{})
    if not isinstance(books,dict):
        return None
    matches=[slug for slug,book in books.items() if isinstance(book,dict)
             and exact_snapshot(row,slug)==row["snapshot"]]
    return matches[0] if len(matches)==1 else None

def cutoff_pair(rows, *, cutoff, start):
    """Latest available same-response pair per exact feed, no stale fallback.

    A later observed but not yet persisted pair is unavailable at cutoff.
    Latest eligible observation is selected before status checks, so an
    inactive latest state cannot silently revert to an earlier OPEN pair.
    """
    groups=defaultdict(list)
    for row in rows:
        feed=feed_for_row(row)
        if feed is None:
            continue
        clocks=[row.get(k) for k in ("observed","received","raw_created","ingested","as_of","created")]
        if any(c is None or c.utcoffset() is None for c in clocks):
            continue
        observed,received,raw_created,ingested,as_of,created=clocks
        if not (observed<=received<=raw_created<=ingested<=cutoff
                and observed<=as_of<=cutoff and ingested<=created<=cutoff
                and cutoff<start):
            continue
        groups[(feed,row["raw_id"],row["snapshot"])].append(row)
    latest={}
    for (feed,raw_id,snapshot),legs in groups.items():
        key=(max(x["received"] for x in legs),raw_id,snapshot)
        if feed not in latest or key>latest[feed][0]:
            latest[feed]=(key,legs)
    result={}
    for feed,(_,legs) in latest.items():
        if len(legs)!=2 or {r["side"] for r in legs}!={"PLAYER_1","PLAYER_2"}:
            continue
        if any(r["status"]!="OPEN" or r["observed"]<cutoff-timedelta(hours=6) for r in legs):
            continue
        raw=legs[0]["payload"]["bookmakerOdds"][feed]
        review=classify_current_pair(feed,raw,received_at=legs[0]["received"])
        if review["status"]!="ACTIVE_PAIR_REPORTED_AT_RECEIPT":
            continue
        from math import isfinite
        prices={r["side"]:r["price"] for r in legs}
        if not all(isfinite(p) and p>1 for p in prices.values()):
            continue
        total=sum(1/p for p in prices.values())
        if not .95<=total<=1.25:
            continue
        result[feed]={"raw_id":legs[0]["raw_id"],"snapshot":legs[0]["snapshot"],
            "quote_ids":[r["id"] for r in legs],"prices":prices,
            "observed_at":max(r["observed"] for r in legs),"received_at":max(r["received"] for r in legs),
            "stored_at":max(r["created"] for r in legs),"forecast_cutoff":cutoff,
            "p1":(1/prices["PLAYER_1"])/total,
            "standard_benchmark_eligible":False,"original_time_qualified":False}
    return result

SQL="""SELECT o.odds_snapshot_id,o.match_id,o.source_snapshot_id,o.selection_type::text,
 o.market_status::text,o.decimal_price::float8,o.source_observed_at,o.as_of,o.ingested_at,o.created_at,
 r.raw_odds_observation_id,r.provider_event_id,r.provider_observation_key,r.observation_time,
 r.received_at,r.created_at,r.payload_json
 FROM odds_snapshots o JOIN raw_odds_observations r USING(raw_odds_observation_id)
 WHERE r.provider_code='ODDSPAPI' AND r.payload_json ? 'bookmakerOdds'
 AND o.market_type='MATCH_WINNER' ORDER BY o.match_id,o.odds_snapshot_id"""
FIELDS=("id","match_id","snapshot","side","status","price","observed","as_of","ingested","created",
        "raw_id","event","observation_key","observation_time","received","raw_created","payload")
LOCK_SQL="""SELECT DISTINCT ON (p.match_id) p.match_id,p.prediction_locked_at,v.match_start_at
 FROM predictions p JOIN prediction_runs pr USING(prediction_run_id)
 JOIN LATERAL (SELECT match_start_at FROM match_versions m
   WHERE m.match_id=p.match_id AND m.as_of<=p.as_of AND m.source_observed_at<=p.as_of
     AND m.ingested_at<=p.as_of ORDER BY m.as_of DESC,m.match_version_id DESC LIMIT 1) v ON TRUE
 WHERE p.agent_code='AGENT_1_SURFACE_ELO' AND p.prediction_status='PREDICTED'
 AND pr.run_status='COMPLETED' AND pr.experiment_id IS NULL AND p.experiment_id IS NULL
 AND p.prediction_locked_at IS NOT NULL
 ORDER BY p.match_id,p.prediction_locked_at,p.prediction_id"""

def inspect(conn):
    if conn.execute("SHOW transaction_read_only").fetchone()[0]!="on":
        raise ValueError("read-only connection required")
    locks={r[0]:(r[1],r[2]) for r in conn.execute(LOCK_SQL)}
    by_match=defaultdict(list); affected=[]; counts=Counter()
    for values in conn.execute(SQL):
        row=dict(zip(FIELDS,values,strict=True))
        feed=feed_for_row(row)
        counts["linked_rows"]+=1
        if feed is None:
            counts["unresolved_exact_feed"]+=1
            continue
        counts["exact_feed_rows"]+=1
        if row["status"]=="OPEN" and row["payload"]["bookmakerOdds"][feed].get("bookmakerIsActive") is False:
            affected.append({"id":row["id"],"match_id":row["match_id"],"raw_id":row["raw_id"],"feed":feed})
        by_match[row["match_id"]].append(row)
    pairs={}
    for match_id,rows in by_match.items():
        if match_id in locks and locks[match_id][1] is not None:
            selected=cutoff_pair(rows,cutoff=locks[match_id][0],start=locks[match_id][1])
            if selected:
                pairs[match_id]=selected
    # Direct persisted decision lineage, not a price/time coincidence.
    links=[]
    if affected:
        ids=[x["id"] for x in affected]
        for r in conn.execute("""SELECT l.odds_snapshot_id,l.decision_id,l.snapshot_role::text,
            d.match_id,d.decision_status::text,d.as_of,d.published_at
            FROM decision_odds_snapshots l JOIN decisions d USING(decision_id)
            WHERE l.odds_snapshot_id=ANY(%s)
            ORDER BY l.odds_snapshot_id,l.decision_id,l.snapshot_role""",(ids,)):
            links.append(dict(zip(("snapshot_id","decision_id","role","match_id","status","as_of","published_at"),r,strict=True)))
    return {"measured_at":datetime.now(UTC),"counts":dict(counts),
      "direct_decision_links":links,"linked_distinct_decisions":len({x["decision_id"] for x in links}),
      "linked_affected_snapshot_rows":len({x["snapshot_id"] for x in links}),
      "confirmed_inactive_open_rows":len(affected),"affected_distinct_matches":len({x["match_id"] for x in affected}),
      "affected_rows":affected,"timing_eligible_pair_matches":len(pairs),"timing_eligible_pairs":pairs,
      "original_time_qualified":0,"provider_calls":0,"database_writes":0,
      "limitations":["Exact snapshot hash required; unmatched rows not inferred.","Not a replacement for independent identity or archive qualification.","Direct decision links establish recorded lineage, not a counterfactual impact on the decision. Unlinked rows do not prove non-use by historical reports."]}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    with psycopg.connect(os.environ["TENNIS_DATABASE_URL"],autocommit=True,options="-c default_transaction_read_only=on",connect_timeout=10) as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            result=inspect(conn)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,indent=2,default=str,allow_nan=False)
    print(json.dumps({k:v for k,v in result.items() if k not in ("affected_rows","timing_eligible_pairs")},default=str))
    return 0
if __name__=="__main__":
    raise SystemExit(main())
