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
from decimal import Decimal, InvalidOperation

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
    if set(data) - required - {"partial_schedule","feed_keys","slot_offset"} or not required <= set(data) or data["version"] != VERSION or data["scope"] != "PRIVATE_ENGINEERING_CAPTURE_AND_LEDGER":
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
    partial=data.get("partial_schedule",False)
    if type(partial) is not bool:
        raise ValueError("partial_schedule must be boolean")
    feeds=data.get("feed_keys",list(BOOKS))
    offset=data.get("slot_offset",0)
    if partial and "feed_keys" not in data:
        raise ValueError("explicit entitled feed keys required for partial scheduling")
    if not isinstance(feeds,list) or not feeds or any(type(feed) is not str or feed not in BOOKS for feed in feeds) or len(set(feeds))!=len(feeds):
        raise ValueError("feed keys must be exact configured slugs")
    if type(offset) is not int or offset<0 or (not partial and ("feed_keys" in data or "slot_offset" in data)):
        raise ValueError("rotation and feed overrides require partial mode")
    ids=data["tournament_ids"]
    if not isinstance(ids,list) or not 1<=len(ids)<=(15 if partial else 5) or len(set(ids))!=len(ids) or any(type(x) is not int or x<=0 for x in ids):
        raise ValueError("one to five explicit provider tournament IDs required (up to 15 in partial mode)")
    if offset >= ((len(ids)+4)//5)*len(feeds):
        raise ValueError("slot offset outside approved plan")
    if type(data["window_days"]) is not int or not 1<=data["window_days"]<=7:
        raise ValueError("invalid window")
    if type(data["max_attempts"]) is not int or data["max_attempts"]!=4:
        raise ValueError("one discovery plus three board attempts only")
    if type(data["verified_remaining"]) is not int or data["verified_remaining"]<(501 if partial else 504):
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
    fields=("fixtureId","sportId","tournamentId","seasonId","participant1Id","participant2Id","startTime","statusId","hasOdds")
    result={key:_scalar(row.get(key)) for key in fields}
    external=_mapping(row.get("externalProviders"))
    result["externalProviders"]={key:_scalar(external[key]) for key in
        ("betradarId","pinnacleId","flashscoreId") if key in external}
    return result


def first_parser_rejection(row, book):
    """Inspect the original shape before sanitization; never infer feed absence."""
    def child(parent, key, missing):
        if not isinstance(parent, Mapping):
            return None, "MALFORMED_RESPONSE"
        if key not in parent or parent[key] is None:
            return None, missing
        value = parent[key]
        return (value, None) if isinstance(value, Mapping) else (None, "MALFORMED_RESPONSE")

    books, error = child(row, "bookmakerOdds", "MISSING_BOOKMAKER")
    if error:
        return error
    raw, error = child(books, book, "MISSING_BOOKMAKER")
    if error:
        return error
    markets, error = child(raw, "markets", "MISSING_MARKET")
    if error:
        return error
    market, error = child(markets, "121", "MISSING_MARKET")
    if error:
        return error
    outcomes, error = child(market, "outcomes", "MISSING_SIDE")
    if error:
        return error
    legs = []
    for side in ("121", "122"):
        leg, error = child(outcomes, side, "MISSING_SIDE")
        if error:
            return error
        players, error = child(leg, "players", "MISSING_SIDE")
        if error:
            return error
        leaf, error = child(players, "0", "MISSING_SIDE")
        if error:
            return error
        legs.append(leaf)
    flags = (raw.get("bookmakerIsActive"), raw.get("suspended"),
             market.get("marketActive"), *(leg.get("active") for leg in legs))
    if any(type(value) is not bool for value in flags):
        return "AVAILABILITY_UNKNOWN"
    if flags != (True, False, True, True, True):
        return "INACTIVE_OR_SUSPENDED"
    try:
        prices = [Decimal(str(leg.get("price"))) for leg in legs]
        if any(not price.is_finite() or price <= 1 for price in prices):
            return "INVALID_PRICE"
    except (InvalidOperation, ValueError):
        return "INVALID_PRICE"
    return None


def _known_clock(value):
    if not isinstance(value, str):
        return None
    try:
        return parse_clock(value)
    except (ValueError, OverflowError):
        return None


def board_identity_status(frozen, returned):
    """Check supplier identity continuity, not canonical mapping approval."""
    if not frozen:
        return "DISCOVERY_IDENTITY_UNKNOWN"
    fields = ("fixtureId", "sportId", "tournamentId", "seasonId",
              "participant1Id", "participant2Id")
    if any(frozen.get(key) in (None, "", 0) or returned.get(key) in (None, "", 0)
           for key in fields):
        return "IDENTITY_FIELDS_UNKNOWN"
    if any(str(frozen[key]) != str(returned[key]) for key in fields[:2]):
        return "EVENT_CHANGED"
    if any(str(frozen[key]) != str(returned[key]) for key in fields[2:4]):
        return "EDITION_CHANGED"
    if any(str(frozen[key]) != str(returned[key]) for key in fields[4:]):
        return "PLAYER_ORDER_OR_ID_CHANGED"
    before, after = (_known_clock(row.get("startTime")) for row in (frozen, returned))
    if before is None or after is None:
        return "SCHEDULE_CLOCK_UNKNOWN"
    if before != after:
        return "SCHEDULE_CHANGED"
    return "SUPPLIER_IDENTITY_CONTINUITY_ONLY"


def plan_board_slots(tournament_ids, books, max_board_attempts, *, offset=0):
    """Chunk-first ordering gives each configured feed a turn before next chunk."""
    slots = []
    for chunk_start in range(0, len(tournament_ids), 5):
        chunk = list(tournament_ids[chunk_start:chunk_start + 5])
        for book in books:
            slots.append({"slot": len(slots) + 1, "feed": book,
                          "tournament_ids": chunk.copy(),
                          "status": "DEFERRED_BUDGET"})
    if not 0<=offset<len(slots):
        raise ValueError("slot offset outside approved plan")
    slots=slots[offset:]+slots[:offset]
    for slot in slots[:max_board_attempts]:
        slot["status"]="NOT_STARTED"
    return slots


def recovery_state(item, previous, receipt):
    """Conservative local evidence state: never authorizes reactivation."""
    previous=previous or {}
    stamp=receipt.isoformat()
    prior_clock=_known_clock(previous.get("receipt"))
    watermark=previous.get("watermark")
    hold=previous.get("review_latched",False)
    identity=item.get("identity_status")
    board=item.get("selected_board",{})
    rejection=item.get("first_parser_rejection")
    before=previous.get("fixture")
    continuity=before is None or board_identity_status(before,item["fixture"])=="SUPPLIER_IDENTITY_CONTINUITY_ONLY"
    if prior_clock is not None and receipt<prior_clock:
        status="RECEIPT_CLOCK_REGRESSED"
        hold=True
        stamp=previous["receipt"]
    elif not continuity or identity!="SUPPLIER_IDENTITY_CONTINUITY_ONLY":
        status=identity if continuity and identity else "IDENTITY_OR_SCHEDULE_REVIEW"
        hold=True
    elif board.get("suspended") is True or board.get("bookmakerIsActive") is False:
        status="SUSPENSION_OR_INACTIVE_REVIEW"
        hold=True
    elif rejection:
        status=rejection
        hold=hold or watermark is not None or rejection not in {"MISSING_BOOKMAKER","MISSING_MARKET","MISSING_SIDE"}
    else:
        legs=[board["markets"]["121"]["outcomes"][side]["players"]["0"] for side in ("121","122")]
        observed=[_known_clock(leg.get("changedAt")) for leg in legs]
        source=[_known_clock(leg.get("bookmakerChangedAt")) for leg in legs]
        if any(x is None or x>receipt for x in observed) or any(
                (leg.get("bookmakerChangedAt") is not None and src is None) or
                (src is not None and src>at)
                for leg,src,at in zip(legs,source,observed)):
            status="PRICE_CLOCK_UNKNOWN_OR_CONFLICT"
            hold=True
        else:
            current=[{"changed_at":at.isoformat(),"book_changed_at":src.isoformat() if src else None,
                      "price":str(Decimal(str(leg["price"])))} for leg,at,src in zip(legs,observed,source)]
            status="PAIR_REOBSERVED" if watermark else ("PAIR_RECOVERED_AFTER_MISSING_REVIEW" if previous else "FIRST_PAIR_OBSERVED")
            if watermark:
                for old,new in zip(watermark,current):
                    old_at,new_at=(_known_clock(x["changed_at"]) for x in (old,new))
                    old_src,new_src=(_known_clock(x["book_changed_at"]) for x in (old,new))
                    if new_at<old_at or (old_src and new_src and new_src<old_src):
                        status="PRICE_WATERMARK_REVERSED"
                        break
                    if new_at==old_at and Decimal(new["price"])!=Decimal(old["price"]):
                        status="CONFLICTING_PRICE_AT_SAME_CLOCK"
                        break
            if status in {"PRICE_WATERMARK_REVERSED","CONFLICTING_PRICE_AT_SAME_CLOCK"}:
                hold=True
            else:
                if watermark:
                    for old,new in zip(watermark,current):
                        if new["book_changed_at"] is None:
                            new["book_changed_at"]=old["book_changed_at"]
                watermark=current
                if hold:
                    status="RETURN_AFTER_BLOCK_REVIEW"
    return {"fixture":before if not continuity else item["fixture"],"feed":item["feed"],
            "receipt":stamp,"status":status,"watermark":watermark,"review_latched":hold}


def _restore_recovery_record(prior, item):
    """Retain the conservative history across successive local checkpoints.

    A later checkpoint is not proof of reopening or independent custody.
    Missing/older/conflicting state cannot erase an earlier watermark or latch.
    """
    def validate_watermark(record):
        marks=record.get("watermark")
        if marks is None:
            return
        if not isinstance(marks,list) or len(marks)!=2:
            raise ValueError("invalid private recovery watermark")
        for leg in marks:
            if not isinstance(leg,dict):
                raise ValueError("invalid private recovery leg")
            at=_known_clock(leg.get("changed_at"))
            source=_known_clock(leg.get("book_changed_at"))
            receipt=_known_clock(record.get("receipt"))
            try:
                price=Decimal(leg["price"])
            except (KeyError,TypeError,ValueError,ArithmeticError):
                raise ValueError("invalid private recovery price") from None
            if (at is None or receipt is None or at>receipt or
                    (leg.get("book_changed_at") is not None and source is None) or
                    (source is not None and source>at) or
                    not price.is_finite() or price<=1):
                raise ValueError("invalid private recovery watermark clocks or price")
    validate_watermark(item)
    if prior is None:
        return item
    validate_watermark(prior)
    previous_clock=_known_clock(prior["receipt"])
    current_clock=_known_clock(item["receipt"])
    if current_clock<previous_clock or (current_clock==previous_clock and item!=prior):
        return {**prior,"review_latched":True,"status":"HISTORY_ORDER_UNKNOWN"}
    if board_identity_status(prior["fixture"],item["fixture"])!="SUPPLIER_IDENTITY_CONTINUITY_ONLY":
        return {**prior,"receipt":item["receipt"],"review_latched":True,
                "status":"HISTORY_IDENTITY_OR_SCHEDULE_REVIEW"}
    old_marks=prior.get("watermark")
    new_marks=item.get("watermark")
    if old_marks:
        if new_marks is None:
            return {**item,"watermark":old_marks,"review_latched":True,
                    "status":"HISTORY_WATERMARK_MISSING"}
        for old,new in zip(old_marks,new_marks):
            old_at,new_at=(_known_clock(x["changed_at"]) for x in (old,new))
            old_src,new_src=(_known_clock(x.get("book_changed_at")) for x in (old,new))
            if new_at<old_at or (old_src is not None and (new_src is None or new_src<old_src)):
                return {**item,"watermark":old_marks,"review_latched":True,
                        "status":"HISTORY_WATERMARK_REGRESSED"}
            if new_at==old_at and Decimal(new["price"])!=Decimal(old["price"]):
                return {**item,"watermark":old_marks,"review_latched":True,
                        "status":"HISTORY_PRICE_CONFLICT"}
    if prior.get("review_latched") and not item.get("review_latched"):
        return {**item,"review_latched":True,"status":"HISTORY_LATCH_RETAINED"}
    return item


def read_local_recovery(directory, *, before):
    """Restore only locally persisted diagnostic state; bounded and fail closed."""
    files=list(directory.glob("preissue-*.json"))
    if len(files)>1024 or any(path.is_symlink() for path in files):
        raise ValueError("private history requires bounded regular files")
    total=0
    phases=[]
    pending={}
    completed=set()
    for path in files:
        size=path.stat().st_size
        total+=size
        if size>16_000_000 or total>64_000_000:
            raise ValueError("private history size limit")
        row=json.loads(path.read_bytes())
        phase=row.get("phase")
        if row.get("version")!=VERSION:
            continue
        key=(row.get("approval_sha256"),row.get("slot"))
        if phase=="REQUEST_INTENT" and row.get("feed"):
            pending[key]=row
        if phase!="BOARD_RECEIVED":
            continue
        completed.add(key)
        stamp=_known_clock(row.get("receipt"))
        if stamp is None or stamp>before:
            raise ValueError("previous board receipt clock invalid")
        phases.append((stamp,path.name,row))
    history={}
    for stamp,_,row in sorted(phases):
        for item in row.get("recovery_rows",[]):
            key=(str(item["fixture"]["fixtureId"]),item["feed"])
            if item["feed"]!=row["feed"] or _known_clock(item["receipt"]) is None or _known_clock(item["receipt"])>stamp:
                raise ValueError("private recovery record mismatch")
            prior=history.get(key)
            history[key]=_restore_recovery_record(prior,item)
        if "recovery_rows" not in row:
            for item in row.get("rows",[]):
                fixture=item["fixture"]
                if fixture.get("fixtureId") is not None:
                    key=(str(fixture["fixtureId"]),row["feed"])
                    item={"fixture":fixture,"feed":row["feed"],"receipt":stamp.isoformat(),
                          "status":"LEGACY_HISTORY_UNKNOWN","watermark":None,"review_latched":True}
                    history[key]=_restore_recovery_record(history.get(key),item)
    unresolved=[row for key,row in pending.items() if key not in completed]
    for row in unresolved:
        for key,item in list(history.items()):
            if item["feed"]==row["feed"] and _in_scope(item["fixture"],row["tournament_ids"]):
                intent=_known_clock(row.get("request_intent_at"))
                last=_known_clock(item["receipt"])
                if intent is None or last is None or intent>=last:
                    history[key]={**item,"review_latched":True,"status":"UNRESOLVED_PRIOR_INTENT"}
    return history,len(unresolved)


def _board_evidence(row,book,received):
    rejection=first_parser_rejection(row,book)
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
    if rejection is None and review["status"]!="ACTIVE_PAIR_REPORTED_AT_RECEIPT":
        rejection=review["status"]
    return {"fixture":_fixture_evidence(row),"feed":book,"selected_board":selected,"review":review,
            "first_parser_rejection":rejection}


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
    partial=approval.get("partial_schedule",False)
    if not partial and (not budget["ledger_capacity_sufficient"] or approval["verified_remaining"]-config.reserve<approval["max_attempts"]):
        raise OddspapiBudgetExceeded("insufficient shared capacity for complete engineering cycle")
    if billing_month(approval["allowance_seen"])!=billing_month(cutoff):
        raise ValueError("allowance snapshot from different billing month")
    def attempts_since_allowance():
        # Conservative: count every reservation since the observed provider balance,
        # including failures and unfinished attempts; never subtract a guessed refund.
        return int(ledger_conn.execute("""SELECT count(*) FROM oddspapi_request_ledger
            WHERE requested_at >= %s""", (approval["allowance_seen"],)).fetchone()[0])
    verified_capacity=approval["verified_remaining"]-config.reserve-attempts_since_allowance()
    cycle_capacity=min(approval["max_attempts"],budget["cycle_limit"],budget["ledger_remaining"],verified_capacity)
    if cycle_capacity < (1 if partial else approval["max_attempts"]):
        raise OddspapiBudgetExceeded("verified subscription allowance depleted since observation")
    feeds=tuple(approval.get("feed_keys",BOOKS))
    slots=plan_board_slots(approval["tournament_ids"],feeds,cycle_capacity-1,offset=approval.get("slot_offset",0))
    history,unresolved_intents=read_local_recovery(directory,before=cutoff)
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
    report.update(partial_schedule=partial,configured_feeds=list(feeds),
        excluded_configured_feeds=[book for book in BOOKS if book not in feeds],
        collection_slots=slots,discovery_slot={"status":"NOT_STARTED"},request_intents=[],
        prior_recovery_keys=len(history),unresolved_prior_intents=unresolved_intents)
    frozen_path=persist_private_report(directory,{**report,"phase":"FROZEN_BEFORE_DISCOVERY"})
    class ExpiringCap(OddspapiAttemptCap):
        def take(self):
            now=clock()
            if now>=approval["expires"] or now>=approval["period_end"] or billing_month(now)!=budget["billing_month"]:
                raise OddspapiBudgetExceeded("engineering approval expired or billing month changed")
            if approval["verified_remaining"]-config.reserve-attempts_since_allowance()<1:
                raise OddspapiBudgetExceeded("verified allowance exhausted after reserve")
            super().take()
    cap=ExpiringCap(cycle_capacity)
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
    active_slot=None
    def start_slot(slot):
        # Intent is persisted before invoking transport. A ledger reservation is
        # separate evidence; neither proves that bytes reached the supplier.
        stamp=clock().isoformat()
        path=persist_private_report(directory,{"version":VERSION,"approval_sha256":approval["sha256"],
            "phase":"REQUEST_INTENT","feed":slot.get("feed"),"slot":slot.get("slot",0),
            "tournament_ids":slot.get("tournament_ids",approval["tournament_ids"]),
            "request_intent_at":stamp})
        report["request_intents"].append({"file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
        slot.update(status="INTENT_RECORDED",request_intent_at=stamp)
    def record_response(status, receipt):
        # The HTTP receipt exists before JSON decoding. Never use a later clock
        # as a substitute when the response timestamp is missing or invalid.
        intent=_known_clock(active_slot.get("request_intent_at"))
        valid=isinstance(receipt,datetime) and receipt.utcoffset() is not None and intent is not None and intent<=receipt<=clock()
        active_slot.update(http_status=status,http_received_at=receipt.isoformat() if valid else None)
        path=persist_private_report(directory,{"version":VERSION,"approval_sha256":approval["sha256"],
            "phase":"HTTP_RESPONSE","feed":active_slot.get("feed"),"slot":active_slot.get("slot",0),
            "http_status":status,"http_received_at":active_slot["http_received_at"]})
        active_slot["http_receipt_ref"]={"file":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
        if not valid:
            raise ValueError("invalid HTTP receipt clock")
    try:
        active_slot=report["discovery_slot"]
        start_slot(active_slot)
        received,rows=discover(api_key,from_at=cutoff,to_at=end,require_odds=False,
              timeout=10,max_attempts=1,ledger=binding("DISCOVERY"),clock=clock,
              strict_fixture_rows=True,response_observer=record_response)
        if not isinstance(received,datetime) or received.utcoffset() is None or not _known_clock(active_slot["request_intent_at"])<=received<=clock():
            active_slot["receipt"]=None
            raise ValueError("invalid discovery receipt")
        active_slot.update(receipt=received.isoformat())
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
                        proposed_orientation=match.candidate.provider_orientation if match.candidate else None,
                        proposed_match_version_id=match.candidate.match_version_id if match.candidate else None,
                        proposed_canonical_player_1_id=match.candidate.canonical_player_1_id if match.candidate else None,
                        proposed_canonical_player_2_id=match.candidate.canonical_player_2_id if match.candidate else None)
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
        active_slot["status"]="RECEIVED"
        active_slot=None
        report["books"]={}
        discovery_by_id={}
        for proposal in proposals:
            event=proposal.get("fixtureId")
            if event is not None:
                discovery_by_id.setdefault(str(event),[]).append(proposal)
        for slot in slots:
            if slot["status"]=="DEFERRED_BUDGET":
                continue
            active_slot=slot
            book=slot["feed"]
            pace(1)
            start_slot(slot)
            sent=clock()
            receipt,board_rows=board(api_key,tournament_ids=slot["tournament_ids"],bookmaker=book,
                timeout=10,max_attempts=1,ledger=binding("QUALIFICATION"),clock=clock,
                strict_fixture_rows=True,response_observer=record_response)
            if not isinstance(receipt,datetime) or receipt.utcoffset() is None or not sent<=receipt<=clock():
                slot["receipt"]=None
                raise ValueError("invalid board receipt")
            captured=[_board_evidence(row,book,receipt) for row in board_rows
                      if _in_scope(row,slot["tournament_ids"])]
            for item in captured:
                candidates=discovery_by_id.get(str(item["fixture"]["fixtureId"]),[])
                item["identity_status"]=("DUPLICATE_DISCOVERY_ID" if len(candidates)>1 else
                    board_identity_status(candidates[0] if candidates else None,item["fixture"]))
            slot.update(receipt=receipt.isoformat())
            returned=[item["fixture"]["fixtureId"] for item in captured]
            missing=sorted({p["fixtureId"] for p in proposals if p["fixtureId"] is not None and _in_scope(p,slot["tournament_ids"])}-set(returned),key=str)
            recovery_rows=[]
            indexed={}
            for item in captured:
                event=item["fixture"]["fixtureId"]
                if event is not None:
                    indexed.setdefault(str(event),[]).append(item)
            for event in missing:
                indexed[str(event)]=[{"fixture":discovery_by_id[str(event)][0],"feed":book,
                    "identity_status":"BOARD_FIXTURE_MISSING","first_parser_rejection":"BOARD_FIXTURE_MISSING","selected_board":{}}]
            for event,items in indexed.items():
                item=items[0]
                if len(items)>1:
                    item={**item,"identity_status":"DUPLICATE_BOARD_FIXTURE"}
                key=(event,book)
                state=recovery_state(item,history.get(key),receipt)
                history[key]=state
                recovery_rows.append(state)
            save("BOARD_RECEIVED",feed=book,slot=slot["slot"],tournament_ids=slot["tournament_ids"],request_started_at=sent.isoformat(),receipt=receipt.isoformat(),
                 rows=captured,scoped_missing_fixture_ids=missing,recovery_rows=recovery_rows)
            slot["status"]="RECEIVED"
            active_slot=None
            counts=report["books"].setdefault(book,{"returned_rows":0,"captured_rows":0,"active_pair_reported":0})
            counts["returned_rows"]+=len(board_rows)
            counts["captured_rows"]+=len(captured)
            counts["active_pair_reported"]+=sum(x["review"]["status"]=="ACTIVE_PAIR_REPORTED_AT_RECEIPT" for x in captured)
        report["status"]=("ENGINEERING_PARTIAL_CAPTURED_UNQUALIFIED" if partial
                          else "ENGINEERING_CAPTURED_UNQUALIFIED")
    except Exception as exc:
        if active_slot is not None:
            active_slot["status"]="FAILED_OR_BLOCKED"
            active_slot["error_type"]=type(exc).__name__
            if isinstance(exc,TransportError) and exc.kind=="PARSE":
                active_slot["first_parser_rejection"]="MALFORMED_RESPONSE"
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
    for slot in slots:
        if slot["status"]=="NOT_STARTED":
            slot["status"]="SKIPPED_AFTER_STOP"
    report["missing_boards"]=[book for book in feeds if book not in report["books"]]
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
        expected_slots=[s for s in slots if s["status"]=="RECEIVED"]
        expected_count=1+len(expected_slots)
        if report["status"] in {"ENGINEERING_CAPTURED_UNQUALIFIED","ENGINEERING_PARTIAL_CAPTURED_UNQUALIFIED"} and (
                len(ledger_rows)!=expected_count or report["ledger_http_200_count"]!=expected_count
                or [(row[2],row[3],row[7]) for row in ledger_rows] !=
                [("oddspapi fixtures",None,"DISCOVERY")]+
                [("oddspapi tournament odds",slot["feed"],"QUALIFICATION") for slot in expected_slots]):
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
