"""Private bounded operator command, no credentials in arguments or output."""
import argparse
import csv
import json
import os
from collections import defaultdict
from pathlib import Path

import psycopg
from sports_edge_tennis.validation.a1_cutoff_bounded_replay import replay_cutoff


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--population",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--group-offset",type=int,default=0)
    parser.add_argument("--max-groups",type=int,default=1)
    parser.add_argument("--authorized-historical-replay",action="store_true")
    args=parser.parse_args()
    if not args.authorized_historical_replay:
        parser.error("written historical data/use authorization required before replay")
    if args.group_offset<0 or not 1<=args.max_groups<=10:
        parser.error("bounded groups required (1–10)")
    dsn=os.getenv("TENNIS_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not dsn:
        parser.error("existing secure DB environment required")
    grouped=defaultdict(list)
    with args.population.open(newline="",encoding="utf-8") as f:
        for row in csv.DictReader(f):
            grouped[row["as_of"]].append(row)
    keys=sorted(grouped)[args.group_offset:args.group_offset+args.max_groups]
    results=[]
    try:
        with psycopg.connect(dsn,autocommit=True) as conn:
            for key in keys:
                with conn.transaction():
                    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    conn.execute("SET LOCAL statement_timeout='120s'")
                    results.append(replay_cutoff(conn,grouped[key]))
    except Exception:
        # Do not print DSN or connection exception details.
        print(json.dumps({"status":"REPLAY_BLOCKED_OR_FAILED","completed_groups":len(results)}))
        return 1
    with args.out.open("x",encoding="utf-8") as f:
        json.dump({"groups":results,"classification":"RETROSPECTIVE_ONLY","can_promote":False},f,indent=2)
    print(json.dumps({"status":"LOCAL_REPLAY_WRITTEN","groups":len(results),"can_promote":False}))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
