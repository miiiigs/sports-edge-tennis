"""Reaudit exact frozen 26 November selective-performance population.

Read-only. Separates old 1593 rows, 501 observation-time survivors, and exact
OddsPapi feed timing-eligible replacements. No extrapolation to other feeds,
identity approval, actual start, or independent original-time certification.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, UTC
import hashlib
import io
import json
import math
import os
from pathlib import Path
import psycopg
from sports_edge_tennis.validation.inactive_book_and_cutoff_audit import SQL,FIELDS,cutoff_pair

POPULATION_SHA256="0b662ad741b6555f4f0a8aa34c248c3ab013f71dd5ef8783df66478cb5fe0d34"

def frozen_rows(path):
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=POPULATION_SHA256:
        raise ValueError("frozen CSV hash mismatch")
    rows=list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
    old=[r for r in rows if r["market_p1"] and float(r["market_age_hours"])<=24]
    if len(rows)!=3223 or len(old)!=1593 or len({r["prediction_id"] for r in old})!=1593 or len({r["match_id"] for r in old})!=1593 or sum(float(r["market_age_hours"])<0 for r in old)!=1092:
        raise ValueError("frozen population count mismatch")
    return old

def score(rows, key):
    values=[(float(r[key]),int(r["y"])) for r in rows]
    if not values:return {"n":0,"wins":0,"accuracy":None,"brier":None,"log_loss":None}
    n=len(values);wins=sum((p>=.5)==bool(y) for p,y in values)
    return {"n":n,"wins":wins,"accuracy":wins/n,"brier":sum((p-y)**2 for p,y in values)/n,
        "log_loss":-sum(y*math.log(max(p,1e-12))+(1-y)*math.log(max(1-p,1e-12)) for p,y in values)/n}

def audit(conn, old):
    if conn.execute("SHOW transaction_read_only").fetchone()[0]!="on":
        raise ValueError("read-only connection required")
    ids=[int(r["match_id"]) for r in old]
    pids=[int(r["prediction_id"]) for r in old]
    predictions={r[0]:r[1:] for r in conn.execute("""SELECT p.prediction_id,p.match_id,
        p.prediction_run_id,p.as_of,p.created_at,p.prediction_locked_at,
        p.selection_side,p.win_probability::float8
        FROM predictions p WHERE p.prediction_id=ANY(%s)""",(pids,))}
    quote_sql=SQL.replace("ORDER BY o.match_id,o.odds_snapshot_id","AND o.match_id=ANY(%s) ORDER BY o.match_id,o.odds_snapshot_id")
    if quote_sql==SQL:raise ValueError("quote scope missing")
    quotes=defaultdict(list)
    for r in conn.execute(quote_sql,(ids,)):
        row=dict(zip(FIELDS,r,strict=True));quotes[row["match_id"]].append(row)
    # The old median mixed providers. Report other-source inventory, not a
    # silent replacement with OddsPapi-only results.
    other={r[0]:r[1] for r in conn.execute("""SELECT o.match_id,count(*)
        FROM odds_snapshots o LEFT JOIN raw_odds_observations r USING(raw_odds_observation_id)
        WHERE o.match_id=ANY(%s) AND o.market_type='MATCH_WINNER'
        AND r.provider_code IS DISTINCT FROM 'ODDSPAPI' GROUP BY o.match_id""",(ids,))}
    report=[];by_feed=defaultdict(list)
    for row in old:
        pid,mid=int(row["prediction_id"]),int(row["match_id"])
        cutoff=datetime.fromisoformat(row["as_of"]);start=datetime.fromisoformat(row["match_start_at"])
        p=predictions.get(pid)
        item={"prediction_id":pid,"match_id":mid,"original_as_of":cutoff,
          "legacy_market_age_hours":float(row["market_age_hours"]),
          "legacy_observed_after_cutoff":float(row["market_age_hours"])<0,
          "other_or_unlinked_source_rows":other.get(mid,0),"feed_pairs":{}}
        if not p or p[0]!=mid or p[1]!=int(row["prediction_run_id"]) or p[2]!=cutoff or p[3]!=datetime.fromisoformat(row["prediction_created_at"]) or p[4] is None or p[5]!=int(row["stored_side"]) or abs(p[6]-float(row["stored_probability"]))>1e-8:
            item["status"]="ORIGINAL_PREDICTION_LINEAGE_UNVERIFIED"
        elif not cutoff<=p[4]<start:
            item["status"]="ORIGINAL_LOCK_OR_START_UNVERIFIED"
        else:
            pairs=cutoff_pair(quotes[mid],cutoff=cutoff,start=start)
            item["status"]="ODDSPAPI_TIMING_ELIGIBLE_PAIR" if pairs else "NO_QUALIFYING_ODDSPAPI_PAIR_IN_INSPECTED_ROWS"
            item["forecast_locked_at"]=p[4];item["feed_pairs"]=pairs
            for feed,pair in pairs.items():
                by_feed[feed].append({**row,"market_p1":pair["p1"]})
        report.append(item)
    survivors=[r for r in old if float(r["market_age_hours"])>=0]
    def scores(rs):return {k:score(rs,k) for k in ("p1_original","p1_corrected","market_p1")}
    return {"measured_at":datetime.now(UTC),"population_sha256":POPULATION_SHA256,
      "original_rows":len(old),"late_rows":len(old)-len(survivors),"observation_only_survivors":len(survivors),
      "legacy_scores_superseded":scores(old),"observation_only_scores_not_qualified":scores(survivors),
      "replacement_scope":"EXACT_FROZEN_1593_ODDSPAPI_ONLY_NOT_ALL_LEGACY_FEEDS",
      "fixture_status_counts":dict(Counter(x["status"] for x in report)),
      "legacy_survivor_status_counts":dict(Counter(x["status"] for x in report if not x["legacy_observed_after_cutoff"])),
      "per_feed_timing_eligible_scores":{feed:scores(rs) for feed,rs in by_feed.items()},
      "fixtures":report,"original_time_certified":0,"provider_calls":0,"database_writes":0,
      "limitations":["Archived aggregate lacks exact original quote IDs; replacement pairs are newly selected, not proof old prices survive.",
        "Other or unlinked sources counted separately, not adjudicated.",
        "Same raw response and receipt/storage checks, but no independent identity or archive proof.",
        "Latest raw records without normalized rows not covered by this selector."]}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--population",type=Path,required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    old=frozen_rows(a.population)
    with psycopg.connect(os.environ["TENNIS_DATABASE_URL"],autocommit=True,options="-c default_transaction_read_only=on",connect_timeout=10) as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            result=audit(conn,old)
    with a.output.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2,default=str,allow_nan=False)
    print(json.dumps({k:v for k,v in result.items() if k!="fixtures"},default=str))
    return 0

if __name__=="__main__":raise SystemExit(main())
