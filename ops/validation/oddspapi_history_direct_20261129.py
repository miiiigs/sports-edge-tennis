"""Independent OddsPapi historical diagnostics. No production DB writes.

Default is plan-only. Execute in an approved secret-bearing environment,
with an operator-supplied, rights-cleared fixture manifest. Output is private;
no raw provider payload or credential is printed or committed. Unmapped
fixtures stay in the denominator. This is NOT original-time evidence.
"""
import argparse
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from ops.validation.oddspapi_account_check_20261128 import NoRedirect, summarize
from sports_edge_tennis.odds.providers.oddspapi_tennis import reconstruct_historical_winner

BASE = "https://api.oddspapi.io/v4"
ID = re.compile(r"^[a-zA-Z0-9_-]{1,100}$")
BOOK = re.compile(r"^[a-zA-Z0-9+_.-]{1,80}$")


def instant(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.utcoffset() is None:
        raise ValueError("timezone required")
    return t.astimezone(timezone.utc)


def plan(rows):
    if not 1 <= len(rows) <= 100:
        raise ValueError("one to 100 fixture records required")
    seen, provider_seen = set(), set()
    for r in rows:
        mid = r["match_id"]
        if type(mid) is not int or mid <= 0 or mid in seen:
            raise ValueError("invalid or duplicate canonical match")
        seen.add(mid)
        if r["tour"] not in ("ATP_MAIN", "CHALLENGER"):
            raise ValueError("out-of-scope fixture")
        if not instant(r["issued_at"]) < instant(r["scheduled_start"]):
            raise ValueError("non-prematch issue")
        pid = r.get("provider_fixture_id")
        if pid is not None:
            if not isinstance(pid,str) or not ID.fullmatch(pid) or pid in provider_seen:
                raise ValueError("duplicate or invalid provider fixture")
            provider_seen.add(pid)
            p1,p2=r.get("provider_p1"),r.get("provider_p2")
            if not all(isinstance(p,str) and ID.fullmatch(p) for p in (p1,p2)) or p1==p2:
                raise ValueError("verified provider participant pair required")
            if r.get("orientation") not in ("SAME","REVERSED") or r.get("mapping_verified") is not True:
                raise ValueError("verified orientation required")
    return {"requested":len(rows),"mapped_for_direct_test":len(provider_seen),
            "unmapped":len(rows)-len(provider_seen),
            "historical_requests_max":len(provider_seen),"ordinary_quota_units_historical":0,
            "classification":"PLAN_ONLY_NOT_ACQUISITION"}


def get_json(endpoint, key, params):
    url = BASE + endpoint + "?" + urllib.parse.urlencode({**params,"apiKey":key})
    request = urllib.request.Request(url,headers={"Accept":"application/json"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=12) as response:
            raw = response.read(8_000_001)
        if len(raw)>8_000_000:
            return "RESPONSE_TOO_LARGE",None,None
        return "HTTP_200",json.loads(raw),hashlib.sha256(raw).hexdigest()
    except urllib.error.HTTPError as exc:
        return "HTTP_"+str(exc.code),None,None
    except Exception:
        return "NETWORK_OR_PARSE",None,None


def evaluate_response(row, payload, books):
    if not isinstance(payload,dict) or payload.get("fixtureId")!=row["provider_fixture_id"]:
        raise ValueError("response fixture mismatch")
    # Historical endpoint may omit participants; verified fixture discovery
    # must supply them. Never infer orientation from historical price order.
    for field,value in (("participant1Id",row["provider_p1"]),("participant2Id",row["provider_p2"])):
        if field in payload and str(payload[field])!=value:
            raise ValueError("response participant mismatch")
    bound={**payload,"participant1Id":row["provider_p1"],"participant2Id":row["provider_p2"]}
    # Strict bool and timestamp checks for the winner entries; ambiguous
    # simultaneous states are not resolved by response array order.
    for book in books:
        b=(payload.get("bookmakers") or {}).get(book,{})
        market=(b.get("markets") or {}).get("121",{})
        for outcome in ("121","122"):
            entries=((market.get("outcomes") or {}).get(outcome,{}) .get("players") or {}).get("0",[])
            seen={}
            for e in entries:
                if type(e.get("active")) is not bool:
                    raise ValueError("invalid active state")
                t=instant(e["createdAt"])
                state=(str(e.get("price")),e["active"])
                if t in seen and seen[t]!=state:
                    raise ValueError("ambiguous simultaneous price state")
                seen[t]=state
    output={}
    for label,cutoff in (("provider_history_at_issue",instant(row["issued_at"])),
                         ("scheduled_start_proxy",instant(row["scheduled_start"]))):
        pairs=reconstruct_historical_winner(bound,cutoff=cutoff,bookmakers=books)
        output[label]=[{"bookmaker":p["bookmaker"],"market_id":p["market_id"],
                        "prices_canonical_order":[str(x) for x in (p["prices"] if row["orientation"]=="SAME" else p["prices"][::-1])],
                        "states_canonical_order":p["states"] if row["orientation"]=="SAME" else p["states"][::-1],
                        "provider_created_at":p["reconstructed_at"].isoformat(),
                        "market_status":p["market_status"]} for p in pairs]
    return output


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--execute-authorized",action="store_true")
    p.add_argument("--bookmakers",default="pinnacle+30")
    args=p.parse_args()
    rows=json.loads(args.manifest.read_text())
    summary=plan(rows)
    if not args.execute_authorized:
        print(json.dumps(summary)); return 0
    key=os.getenv("ODDSPAPI_API_KEY")
    if not key:
        print(json.dumps({**summary,"status":"BLOCKED_MISSING_CREDENTIAL","provider_calls":0})); return 2
    books=args.bookmakers.split(",")
    if not 1<=len(books)<=3 or len(set(books))!=len(books) or any(not BOOK.fullmatch(b) for b in books):
        p.error("one to three unique valid bookmaker slugs required")
    status,account,_=get_json("/account",key,{})
    try:
        ent=summarize(account)
        if not ent["tennis_included"] or not set(books)<=set(ent["bookmakers"]) or ent["remaining_allowance"]<=0:
            raise ValueError("entitlement not confirmed")
    except Exception:
        print(json.dumps({"status":"ACCOUNT_OR_ENTITLEMENT_UNVERIFIED","account_calls":1,"history_calls":0})); return 2
    # Private file mode and exclusive create; preserve each attempt durably.
    calls=0
    fd=os.open(args.out,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:
        def write(row):
            data=json.dumps(row,sort_keys=True)
            if key in data:
                raise ValueError("credential echo rejected")
            f.write(data+"\n"); f.flush(); os.fsync(f.fileno())
        write({"kind":"account","entitlement":ent,"classification":"REDACTED_ACCOUNT_EVIDENCE"})
        stopped=False
        for r in rows:
            item={"match_id":r["match_id"],"tour":r["tour"],"classification":"RETROSPECTIVE_PROVIDER_HISTORY",
                  "original_time_possession":False,"independent_mapping_rechecked":False}
            if not r.get("provider_fixture_id"):
                item["status"]="UNMAPPED_NO_REQUEST"
            elif stopped:
                item["status"]="NOT_ATTEMPTED_AFTER_PROVIDER_FAILURE"
            else:
                if calls: time.sleep(5.2)
                calls+=1
                status,payload,digest=get_json("/historical-odds",key,{"fixtureId":r["provider_fixture_id"],"bookmakers":",".join(books)})
                item.update(status=status,received_at=datetime.now(timezone.utc).isoformat(),raw_sha256=digest)
                if status=="HTTP_200":
                    try: item["reconstructed"]=evaluate_response(r,payload,books)
                    except Exception: item["status"]="RESPONSE_IDENTITY_OR_SCHEMA_UNVERIFIED"
                elif status in ("HTTP_401","HTTP_403","HTTP_429"):
                    stopped=True
            write(item)
        write({"kind":"summary","account_calls":1,"historical_calls":calls,"can_promote":False})
    print(json.dumps({"status":"PRIVATE_EVIDENCE_WRITTEN","historical_calls":calls,"can_promote":False}))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
