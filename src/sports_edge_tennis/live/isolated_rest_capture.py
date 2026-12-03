"""One-cycle isolated REST engineering capture on schema 0022+.

Reuses production transport, lock and request ledger; never writes canonical
fixture, odds, forecast or decision data. Private file sink is not an
independent archive. Requires actual approved collection/retention references,
a fresh allowance snapshot and an explicit execution switch. No default cron.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from collections.abc import Mapping

import psycopg

from sports_edge_tennis.live.oddspapi import (
    ODDSPAPI_PLAN_BOOKMAKERS, fetch_oddspapi_tennis_fixtures,
    fetch_oddspapi_tennis_odds_by_tournaments, parse_oddspapi_tennis_fixture,
)
from sports_edge_tennis.live.oddspapi_ledger import (
    OddspapiAttemptCap, OddspapiLedgerBinding, OddspapiLedgerConfig,
    OddspapiBudgetExceeded, billing_month, month_to_date_count, remaining_allowance,
)
from sports_edge_tennis.live.transport import TransportError
from sports_edge_tennis.live.production_lock import (
    acquire_production_batch_lock, release_production_batch_lock, default_environment,
)
from sports_edge_tennis.live.preissue_manifest import persist_private_report
from sports_edge_tennis.live.oddspapi_reconciliation import reconcile_oddspapi_event
from sports_edge_tennis.validation.independent_acquisition_census import census
from sports_edge_tennis.validation.oddspapi_current_board_review import classify_current_pair

VERSION = "ISOLATED_REST_ENGINEERING_CAPTURE_V2"
BOOKS = tuple(ODDSPAPI_PLAN_BOOKMAKERS)


def utcnow():
    return datetime.now(UTC)


def parse_clock(value):
    value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.utcoffset() is None:
        raise ValueError("aware clock required")
    return value


def load_approval(path, *, now):
    raw = path.read_bytes()
    if len(raw) > 32768:
        raise ValueError("approval too large")
    data = json.loads(raw)
    required = {"version","scope","authorization_reference","retention_reference",
                "allowance_reference","allowance_observed_at","expires_at",
                "verified_remaining","tournament_ids","window_days","max_attempts",
                "verified_period_start","verified_period_end"}
    if set(data) != required or data["version"] != VERSION or data["scope"] != "PRIVATE_ENGINEERING_CAPTURE_AND_LEDGER":
        raise ValueError("specific engineering and ledger scope required")
    for key in ("authorization_reference","retention_reference","allowance_reference"):
        if not isinstance(data[key],str) or not data[key].strip():
            raise ValueError("actual approval references required")
    seen, expires = map(parse_clock,(data["allowance_observed_at"],data["expires_at"]))
    if not seen <= now < expires or expires-seen > timedelta(hours=1):
        raise ValueError("stale or invalid allowance")
    period_start, period_end = map(parse_clock,(data["verified_period_start"],data["verified_period_end"]))
    if not period_start <= seen <= now < expires <= period_end:
        raise ValueError("approval must fit verified paid subscription period")
    ids=data["tournament_ids"]
    if not isinstance(ids,list) or not 1<=len(ids)<=5 or len(set(ids))!=len(ids) or any(type(x) is not int or x<=0 for x in ids):
        raise ValueError("one to five explicit provider tournament IDs required")
    if type(data["window_days"]) is not int or not 1<=data["window_days"]<=7:
        raise ValueError("invalid window")
    if type(data["max_attempts"]) is not int or data["max_attempts"]!=4:
        raise ValueError("one discovery plus three board attempts only")
    if type(data["verified_remaining"]) is not int or data["verified_remaining"]<504:
        raise ValueError("insufficient confirmed allowance including reserve")
    return {**data,"expires":expires,"allowance_seen":seen,"period_start":period_start,
            "period_end":period_end,"sha256":hashlib.sha256(raw).hexdigest()}


def shared_budget_status(conn, *, now, attempts=4):
    """Read-only snapshot of ledger capacity; not a provider allowance query."""
    config=OddspapiLedgerConfig(
        monthly_limit=int(os.environ.get("ODDSPAPI_MONTHLY_LIMIT") or "5000"),
        reserve=int(os.environ.get("ODDSPAPI_MONTHLY_RESERVE") or "500"))
    cycle_limit=int(os.environ.get("ODDSPAPI_PER_CYCLE_LIMIT") or "5")
    if config.monthly_limit<=0 or config.reserve<0 or config.reserve>=config.monthly_limit or cycle_limit<0:
        raise ValueError("invalid shared budget configuration")
    month=billing_month(now)
    used=month_to_date_count(conn,month=month)
    remaining=remaining_allowance(used=used,config=config)
    return config,{"billing_month":month,"ledger_used":used,"ledger_remaining":remaining,
        "monthly_limit":config.monthly_limit,"reserve":config.reserve,
        "cycle_limit":cycle_limit,"planned_attempts":attempts,
        "ledger_capacity_sufficient":remaining>=attempts and cycle_limit>=attempts,
        "provider_allowance_independently_verified":False}


def inspect_readiness(conn, *, now, days=3):
    """No approval file, provider calls, claims or writes required for inspection."""
    if conn.execute("SHOW transaction_read_only").fetchone()[0]!="on":
        raise ValueError("read-only connection required")
    if type(days) is not int or not 1<=days<=7:
        raise ValueError("invalid inspection window")
    _,budget=shared_budget_status(conn,now=now)
    result=census(conn,cutoff=now,start=now,end=now+timedelta(days=days))
    return {"status":"READ_ONLY_PREFLIGHT_NOT_EXECUTION_APPROVAL",
        "cutoff":now.isoformat(),"environment":default_environment(),
        "budget":budget,"internal_eligible":result["internal_eligible"],
        "counts":result["counts"],"internal_unissued_count":len(result["unissued_internal"]),
        "provider_calls":0,"database_writes":0,"execution_authorized":False,
        "limitations":["Ledger capacity is not provider entitlement.",
            "Environment value must be reconciled with deployed runner.",
            "Internal unissued count does not establish approved prospective eligibility."]}


def _claim(directory, digest):
    if not directory.is_dir() or (os.name=="posix" and directory.stat().st_mode & 0o077):
        raise ValueError("existing private evidence directory required")
    fd=os.open(directory/f"shadow-claimed-{digest}.txt",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:
        f.write(digest.encode())
        f.flush()
        os.fsync(f.fileno())


def _mapping(value):
    return value if isinstance(value,Mapping) else {}


def _scalar(value):
    # Store only explicitly selected scalar fields, not arbitrary provider bodies.
    if type(value) in (str,bool,int) or value is None:
        return value
    if type(value) is float:
        from math import isfinite
        return value if isfinite(value) else None
    return None


def _in_scope(row, approved_ids):
    value=row.get("tournamentId")
    if type(value) is int:
        return value in approved_ids
    if isinstance(value,str) and value.isascii() and value.isdigit():
        return int(value) in approved_ids
    return False


def _fixture_evidence(row):
    fields=("fixtureId","sportId","tournamentId","participant1Id","participant2Id","startTime","statusId","hasOdds")
    result={key:_scalar(row.get(key)) for key in fields}
    external=_mapping(row.get("externalProviders"))
    result["externalProviders"]={key:_scalar(external[key]) for key in
        ("betradarId","pinnacleId","flashscoreId") if key in external}
    return result


def _board_evidence(row,book,received):
    raw=_mapping(_mapping(row.get("bookmakerOdds")).get(book))
    market=_mapping(_mapping(raw.get("markets")).get("121"))
    outcomes={}
    for side in ("121","122"):
        leg=_mapping(_mapping(_mapping(_mapping(market.get("outcomes")).get(side)).get("players")).get("0"))
        outcomes[side]={"players":{"0":{key:_scalar(leg.get(key)) for key in
            ("active","price","changedAt","bookmakerChangedAt")}}}
    selected={key:_scalar(raw.get(key)) for key in ("bookmakerIsActive","suspended","changedAt","bookmakerChangedAt")}
    selected["markets"]={"121":{"marketActive":_scalar(market.get("marketActive")),"outcomes":outcomes}}
    # Missing/ill-shaped availability fields remain unknown rather than true.
    review=classify_current_pair(book,selected,received_at=received)
    return {"fixture":_fixture_evidence(row),"feed":book,"selected_board":selected,"review":review}


def capture_cycle(source,ledger_conn,approval,directory,api_key,*,clock=utcnow,
                  discover=fetch_oddspapi_tennis_fixtures,board=fetch_oddspapi_tennis_odds_by_tournaments,
                  get_census=census,reconcile=reconcile_oddspapi_event,pace=time.sleep):
    """Caller holds production lock and has independently verified permissions.

    Only ledger_conn is write-enabled, solely for shared request accounting.
    source must enforce PostgreSQL read-only transactions. No forecasts invoked.
    An engineering cohort may contain already-issued or qualifying fixtures;
    they are never counted as a prospective acceptance cohort.
    """
    if source is ledger_conn or source.execute("SHOW transaction_read_only").fetchone()[0]!="on":
        raise ValueError("separate read-only canonical source required")
    if not ledger_conn.autocommit:
        raise ValueError("durable shared ledger connection required")
    cutoff=clock()
    if not approval["period_start"]<=approval["allowance_seen"]<=cutoff<approval["expires"]<=approval["period_end"]:
        raise ValueError("expired or future approval")
    # Prevent reuse even in a different private directory. The actual
    # operational caller holds the shared advisory lock throughout the cycle.
    correlation="isolated-shadow:"+approval["sha256"][:24]
    if ledger_conn.execute(
        "SELECT EXISTS (SELECT 1 FROM oddspapi_request_ledger WHERE correlation_id=%s)",
        (correlation,),
    ).fetchone()[0]:
        raise FileExistsError("approval already used in shared request ledger")
    config,budget=shared_budget_status(ledger_conn,now=cutoff,attempts=approval["max_attempts"])
    if not budget["ledger_capacity_sufficient"] or approval["verified_remaining"]-config.reserve<approval["max_attempts"]:
        raise OddspapiBudgetExceeded("insufficient shared capacity for complete engineering cycle")
    if billing_month(approval["allowance_seen"])!=billing_month(cutoff):
        raise ValueError("allowance snapshot from different billing month")
    def attempts_since_allowance():
        # Conservative: count every reservation since the observed provider balance,
        # including failures and unfinished attempts; never subtract a guessed refund.
        return int(ledger_conn.execute("""SELECT count(*) FROM oddspapi_request_ledger
            WHERE requested_at >= %s""", (approval["allowance_seen"],)).fetchone()[0])
    if approval["verified_remaining"]-config.reserve-attempts_since_allowance()<approval["max_attempts"]:
        raise OddspapiBudgetExceeded("verified subscription allowance depleted since observation")
    _claim(directory,approval["sha256"])
    end=cutoff+timedelta(days=approval["window_days"])
    frozen=get_census(source,cutoff=cutoff,start=cutoff,end=end)
    ids=tuple(row["match_id"] for row in frozen["fixtures"])
    report={"version":VERSION,"approval_sha256":approval["sha256"],"cutoff":cutoff.isoformat(),
            "classification":"ENGINEERING_ONLY","canonical_internal":list(ids),
            "shared_budget_preflight":budget,
            "canonical_census_rows":frozen["fixtures"],
            "canonical_unissued":frozen["unissued_internal"],"approved_tournaments":approval["tournament_ids"],
            "independent_receipt_verified":False,"original_time_qualified":0,"provider_attempt_slots":0,
            "verified_period_start":approval["period_start"].isoformat(),
            "verified_period_end":approval["period_end"].isoformat(), "books":{}}
    # JSON serialization of the actual census includes datetime values.
    report["canonical_census_rows"]=[
        {key:value.isoformat() if isinstance(value,datetime) else value
         for key,value in row.items()} for row in frozen["fixtures"]]
    frozen_path=persist_private_report(directory,{**report,"phase":"FROZEN_BEFORE_DISCOVERY"})
    class ExpiringCap(OddspapiAttemptCap):
        def take(self):
            now=clock()
            if now>=approval["expires"] or now>=approval["period_end"] or billing_month(now)!=budget["billing_month"]:
                raise OddspapiBudgetExceeded("engineering approval expired or billing month changed")
            if approval["verified_remaining"]-config.reserve-attempts_since_allowance()<1:
                raise OddspapiBudgetExceeded("verified allowance exhausted after reserve")
            super().take()
    cap=ExpiringCap(approval["max_attempts"])
    def binding(purpose):
        return OddspapiLedgerBinding(conn=ledger_conn,config=config,request_purpose=purpose,
                classification="SHADOW",correlation_id=correlation,attempt_cap=cap)
    receipts=[{"phase":"FROZEN_BEFORE_DISCOVERY","file":frozen_path.name,
        "sha256":hashlib.sha256(frozen_path.read_bytes()).hexdigest(),
        "verified_local_readback_at":clock().isoformat()}]
    def save(phase, **fields):
        path=persist_private_report(directory,{"version":VERSION,"approval_sha256":approval["sha256"],
            "phase":phase,**fields})
        receipts.append({"phase":phase,"file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                         "verified_local_readback_at":clock().isoformat()})
    try:
        received,rows=discover(api_key,from_at=cutoff,to_at=end,require_odds=False,
              timeout=10,max_attempts=1,ledger=binding("DISCOVERY"),clock=clock)
        if not cutoff<=received<=clock():
            raise ValueError("invalid discovery receipt")
        proposals=[]
        for row in rows:
            if not _in_scope(row,approval["tournament_ids"]):
                continue
            item=_fixture_evidence(row)
            try:
                envelope=parse_oddspapi_tennis_fixture(row)
                if ids:
                    match=reconcile(source,envelope=envelope,candidate_match_ids=ids,as_of=received,persist=False)
                    item.update(resolution=match.status,reason=match.reason,proposed_match_id=match.match_id,
                        proposed_orientation=match.candidate.provider_orientation if match.candidate else None)
                else:
                    item.update(resolution="NO_CANONICAL_COHORT")
            except ValueError:
                item.update(resolution="INVALID_PROVIDER_FIXTURE")
            proposals.append(item)
        # Freeze scoped provider IDs and mapping proposals before collecting prices.
        scoped=proposals
        provider_ids=[p["fixtureId"] for p in scoped if p["fixtureId"] is not None]
        report["discovery_rows"]=len(rows)
        report["scoped_provider_rows"]=len(scoped)
        by_match={i:[] for i in ids}
        for proposal in proposals:
            if proposal.get("proposed_match_id") in by_match:
                by_match[proposal["proposed_match_id"]].append(proposal["fixtureId"])
        report["outside_scope_discovery_rows"]=len(rows)-len(scoped)
        report["canonical_proposal_status"]=[
            {"match_id":i,"proposed_provider_ids":values,
             "status":("NO_PROPOSAL_IN_APPROVED_SCOPE" if not values else
                       "SINGLE_UNAPPROVED_PROPOSAL" if len(values)==1 else "MULTIPLE_UNAPPROVED_PROPOSALS")}
            for i,values in sorted(by_match.items())]
        report["no_proposal_in_approved_scope_ids"]=sorted(i for i,values in by_match.items() if not values)
        # No proposal is an approved identity. Scope omissions are not evidence of
        # provider absence, and duplicate proposals are never resolved implicitly.
        report["unresolved_canonical_ids"]=sorted(ids)
        save("DISCOVERY_RECEIVED",receipt=received.isoformat(),rows=proposals,
             scoped_fixture_ids=provider_ids,canonical_proposal_status=report["canonical_proposal_status"])
        report["books"]={}
        for book in BOOKS:
            pace(1)
            sent=clock()
            receipt,board_rows=board(api_key,tournament_ids=approval["tournament_ids"],bookmaker=book,
                timeout=10,max_attempts=1,ledger=binding("QUALIFICATION"),clock=clock)
            if not sent<=receipt<=clock():
                raise ValueError("invalid board receipt")
            captured=[_board_evidence(row,book,receipt) for row in board_rows
                      if _in_scope(row,approval["tournament_ids"])]
            returned=[item["fixture"]["fixtureId"] for item in captured]
            save("BOARD_RECEIVED",feed=book,request_started_at=sent.isoformat(),receipt=receipt.isoformat(),
                 rows=captured,scoped_missing_fixture_ids=sorted(set(provider_ids)-set(returned),key=str))
            report["books"][book]={"returned_rows":len(board_rows),"captured_rows":len(captured),
                "active_pair_reported":sum(x["review"]["status"]=="ACTIVE_PAIR_REPORTED_AT_RECEIPT" for x in captured)}
        report["status"]="ENGINEERING_CAPTURED_UNQUALIFIED"
    except Exception as exc:
        # Never persist exception messages, headers, query strings or credentials.
        report["status"]="CAPTURE_STOPPED"
        report["error_type"]=type(exc).__name__
        if isinstance(exc,TransportError):
            # Allow only fixed transport labels and numeric HTTP status codes.
            kind=exc.kind
            if kind in {"TIMEOUT","NETWORK","PARSE","PROVIDER_ERROR","HTTP_RETRY_EXHAUSTED"} or (kind.startswith("HTTP_") and len(kind)==8 and kind[5:].isascii() and kind[5:].isdigit()):
                report["transport_failure_kind"]=kind
            if exc.category in {"REQUEST_LIMIT_EXCEEDED","TEMPORARY_RATE_LIMIT","UNKNOWN_429"}:
                report["transport_failure_category"]=exc.category
    report["missing_boards"]=[book for book in BOOKS if book not in report["books"]]
    report["provider_attempt_slots"]=cap.used
    # Read the actual durable shared ledger. Attempt slots may have been
    # consumed before reservation, so never equate them with HTTP calls.
    try:
        ledger_rows=ledger_conn.execute("""SELECT oddspapi_request_ledger_id,requested_at,
            endpoint,bookmaker,attempt_status,http_status,error_kind,request_purpose
            FROM oddspapi_request_ledger WHERE correlation_id=%s
              AND classification='SHADOW' ORDER BY oddspapi_request_ledger_id""",
            (correlation,)).fetchall()
        report["ledger_receipts"]=[{"id":row[0],"requested_at":row[1].isoformat(),
            "endpoint":row[2],"bookmaker":row[3],"status":row[4],
            "http_status":row[5],"error_kind":row[6],"purpose":row[7]} for row in ledger_rows]
        report["ledger_reserved_count"]=len(ledger_rows)
        report["ledger_http_200_count"]=sum(row[4]=="SUCCESS" and row[5]==200 for row in ledger_rows)
        if report["status"]=="ENGINEERING_CAPTURED_UNQUALIFIED" and (
                len(ledger_rows)!=4 or report["ledger_http_200_count"]!=4
                or [(row[2],row[3],row[7]) for row in ledger_rows] !=
                [("oddspapi fixtures",None,"DISCOVERY")]+
                [("oddspapi tournament odds",book,"QUALIFICATION") for book in BOOKS]):
            report["status"]="CAPTURE_LEDGER_RECONCILIATION_FAILED"
    except Exception:
        report["status"]="CAPTURE_LEDGER_RETRIEVAL_FAILED"
    report["completed_at"]=clock().isoformat()
    report["local_readback_receipts"]=receipts
    persist_private_report(directory,{**report,"phase":"FINAL"})
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approval",type=Path)
    parser.add_argument("--private-directory",type=Path)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument("--execute-authorized-engineering-capture",action="store_true")
    modes.add_argument("--inspect-readiness",action="store_true")
    parser.add_argument("--inspection-days",type=int,default=3)
    args=parser.parse_args(argv)
    try:
        if args.inspect_readiness:
            dsn=os.environ.get("TENNIS_DATABASE_URL")
            if not dsn:
                raise ValueError("secure database runtime unavailable")
            with psycopg.connect(dsn,autocommit=True,options="-c default_transaction_read_only=on",connect_timeout=10) as source:
                print(json.dumps(inspect_readiness(source,now=utcnow(),days=args.inspection_days)))
            return 0
        if args.approval is None or args.private_directory is None:
            raise ValueError("approval and private directory required")
        approval=load_approval(args.approval,now=utcnow())
        if not args.execute_authorized_engineering_capture:
            print("MANIFEST_VALIDATION_ONLY_NO_PROVIDER_CALLS")
            return 0
        dsn=os.environ.get("TENNIS_DATABASE_URL")
        key=os.environ.get("ODDSPAPI_API_KEY")
        if not dsn or not key:
            raise ValueError("secure runtime unavailable")
        # Match the live runner lock namespace and environment; operator must
        # verify TENNIS_ENVIRONMENT on both services before activation.
        lock=acquire_production_batch_lock(dsn,owner="isolated-engineering-shadow")
        if lock is None:
            print("SKIPPED_ALREADY_RUNNING")
            return 2
        try:
            with psycopg.connect(dsn,autocommit=True,options="-c default_transaction_read_only=on") as source:
                with psycopg.connect(dsn,autocommit=True) as ledger_conn:
                    result=capture_cycle(source,ledger_conn,approval,args.private_directory,key)
        finally:
            release_production_batch_lock(lock)
        print(json.dumps({"status":result["status"],"provider_attempt_slots":result["provider_attempt_slots"],
                          "original_time_qualified":0}))
        return 0 if result["status"]=="ENGINEERING_CAPTURED_UNQUALIFIED" else 2
    except Exception as exc:
        print("ENGINEERING_CAPTURE_BLOCKED:"+type(exc).__name__)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
