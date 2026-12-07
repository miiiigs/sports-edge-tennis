"""Verify a local shadow capture without DB, credentials or provider calls.

A successful verification demonstrates local file integrity/consistency only.
It cannot authenticate provider origin, independent archival or first possession.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from datetime import datetime
from pathlib import Path

VERSIONS={"ISOLATED_REST_ENGINEERING_CAPTURE_V1","ISOLATED_REST_ENGINEERING_CAPTURE_V2"}
BOOKS={"pinnacle+30","1xbet","bet365"}

def _time(value):
    stamp=datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("naive timestamp")
    return stamp

def verify_capture(final_path: Path):
    final=json.loads(final_path.read_bytes())
    if final["version"] not in VERSIONS or final["phase"]!="FINAL" or final["classification"]!="ENGINEERING_ONLY":
        raise ValueError("unexpected final report")
    if "collection_slots" in final:
        return _verify_planned_capture(final_path,final)
    if final["status"]!="ENGINEERING_CAPTURED_UNQUALIFIED" or final["provider_attempt_slots"]!=4:
        raise ValueError("incomplete capture")
    if final["original_time_qualified"]!=0 or final["independent_receipt_verified"] is not False:
        raise ValueError("unsupported qualification")
    cutoff,completed=map(_time,(final["cutoff"],final["completed_at"]))
    if final["version"]=="ISOLATED_REST_ENGINEERING_CAPTURE_V2":
        if not _time(final["verified_period_start"])<=cutoff<=completed<_time(final["verified_period_end"]) or final["missing_boards"]:
            raise ValueError("subscription period or missing board evidence inconsistent")
    ledger=final["ledger_receipts"]
    if (len(ledger)!=4 or len({row["id"] for row in ledger})!=4
        or final["ledger_reserved_count"]!=4 or final["ledger_http_200_count"]!=4
        or any(row["status"]!="SUCCESS" or row["http_status"]!=200
               or not cutoff<=_time(row["requested_at"])<=completed for row in ledger)):
        raise ValueError("ledger evidence inconsistent")
    if (ledger[0]["endpoint"],ledger[0]["bookmaker"],ledger[0]["purpose"])!=("oddspapi fixtures",None,"DISCOVERY"):
        raise ValueError("wrong discovery ledger entry")
    if len(ledger[1:])!=3 or {row["bookmaker"] for row in ledger[1:]}!=BOOKS or any(
            row["endpoint"]!="oddspapi tournament odds" or row["purpose"]!="QUALIFICATION"
            for row in ledger[1:]):
        raise ValueError("wrong board ledger entries")
    receipts=final["local_readback_receipts"]
    if len(receipts)!=5:
        raise ValueError("missing phase receipt")
    expected=["FROZEN_BEFORE_DISCOVERY","DISCOVERY_RECEIVED"]+["BOARD_RECEIVED"]*3
    if [r["phase"] for r in receipts]!=expected:
        raise ValueError("incorrect phase order")
    seen=set()
    feeds=set()
    last=cutoff
    frozen=None
    discovery=None
    boards={}
    for receipt in receipts:
        name=receipt["file"]
        if Path(name).name!=name or not name.startswith("preissue-") or not name.endswith(".json") or name in seen or name==final_path.name:
            raise ValueError("invalid receipt path")
        seen.add(name)
        path=final_path.parent/name
        if path.is_symlink():
            raise ValueError("symlink evidence not accepted")
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=receipt["sha256"]:
            raise ValueError("receipt hash mismatch")
        row=json.loads(raw)
        if row["version"]!=final["version"] or row["approval_sha256"]!=final["approval_sha256"] or row["phase"]!=receipt["phase"]:
            raise ValueError("receipt scope mismatch")
        readback=_time(receipt["verified_local_readback_at"])
        if not last<=readback<=completed:
            raise ValueError("readback clock out of order")
        if row["phase"]=="FROZEN_BEFORE_DISCOVERY":
            frozen=row["canonical_internal"]
            if (frozen!=final["canonical_internal"] or row["canonical_unissued"]!=final["canonical_unissued"]
                    or row["canonical_census_rows"]!=final["canonical_census_rows"]
                    or [r["match_id"] for r in row["canonical_census_rows"]]!=frozen):
                raise ValueError("denominator changed")
        else:
            actual=_time(row["receipt"])
            if not last<=actual<=readback:
                raise ValueError("receipt clock out of order")
            if row["phase"]=="DISCOVERY_RECEIVED":
                discovery=row
            if row["phase"]=="BOARD_RECEIVED":
                if not last<=_time(row["request_started_at"])<=actual:
                    raise ValueError("request chronology invalid")
                feed=row["feed"]
                if feed not in BOOKS or feed in feeds:
                    raise ValueError("unexpected or duplicate feed")
                feeds.add(feed)
                boards[feed]=row["rows"]
                if any(item["feed"]!=feed or item["review"]["original_time_qualified"] is not False for item in row["rows"]):
                    raise ValueError("feed or qualification mismatch")
                if final["books"][feed]["captured_rows"]!=len(row["rows"]):
                    raise ValueError("board count mismatch")
        last=readback
    if feeds!=BOOKS or set(final["books"])!=BOOKS:
        raise ValueError("missing bookmaker phase")
    if len(set(frozen))!=len(frozen) or sorted(frozen)!=sorted(final["unresolved_canonical_ids"]):
        raise ValueError("canonical denominator not preserved")
    coverage=diagnose_coverage(frozen,discovery,boards)
    return {"coverage":coverage,"local_integrity_verified":True,"independent_receipt_verified":False,
        "original_time_qualified":0,"verified_phase_files":len(seen),
        "canonical_internal":len(frozen),"final_sha256":hashlib.sha256(final_path.read_bytes()).hexdigest()}

def _verify_planned_capture(final_path,final):
    """Verify local partial/stopped evidence, not provider delivery or acceptance."""
    if final["status"] not in {"ENGINEERING_CAPTURED_UNQUALIFIED",
            "ENGINEERING_PARTIAL_CAPTURED_UNQUALIFIED","CAPTURE_STOPPED"}:
        raise ValueError("unreconciled capture")
    if final["original_time_qualified"]!=0 or final["independent_receipt_verified"] is not False:
        raise ValueError("unsupported qualification")
    cutoff,completed=map(_time,(final["cutoff"],final["completed_at"]))
    if not _time(final["verified_period_start"])<=cutoff<=completed:
        raise ValueError("invalid capture chronology")
    if cutoff>=_time(final["verified_period_end"]):
        raise ValueError("invalid subscription window")
    seen=set()
    def load(ref,phase):
        name=ref["file"]
        path=final_path.parent/name
        if Path(name).name!=name or not name.startswith("preissue-") or not name.endswith(".json") or name in seen or name==final_path.name or path.is_symlink():
            raise ValueError("invalid receipt path")
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=ref["sha256"]:
            raise ValueError("receipt hash mismatch")
        row=json.loads(raw)
        if (row["version"],row["approval_sha256"],row["phase"])!=(final["version"],final["approval_sha256"],phase):
            raise ValueError("receipt scope mismatch")
        seen.add(name)
        return row
    phases=final["local_readback_receipts"]
    if not phases or phases[0]["phase"]!="FROZEN_BEFORE_DISCOVERY":
        raise ValueError("missing frozen plan")
    frozen=load(phases[0],"FROZEN_BEFORE_DISCOVERY")
    for field in ("canonical_internal","canonical_unissued","canonical_census_rows",
                  "approved_tournaments","configured_feeds","partial_schedule"):
        if frozen[field]!=final[field]:
            raise ValueError("frozen plan or denominator changed")
    ids=frozen["canonical_internal"]
    if len(set(ids))!=len(ids) or [r["match_id"] for r in frozen["canonical_census_rows"]]!=ids:
        raise ValueError("invalid frozen denominator")
    feeds=final["configured_feeds"]
    tournaments=final["approved_tournaments"]
    if not feeds or len(set(feeds))!=len(feeds) or not set(feeds)<=BOOKS:
        raise ValueError("invalid configured feed keys")
    if not tournaments or len(set(tournaments))!=len(tournaments) or len(tournaments)>15:
        raise ValueError("invalid tournaments")
    before=frozen["collection_slots"]
    after=final["collection_slots"]
    def key(slot):
        return (slot["slot"],slot["feed"],tuple(slot["tournament_ids"]))
    expected={(i+1,book,tuple(tournaments[start:start+5]))
              for i,(start,book) in enumerate((s,b) for s in range(0,len(tournaments),5) for b in feeds)}
    if len(before)!=len(expected) or {key(s) for s in before}!=expected or [key(s) for s in before]!=[key(s) for s in after]:
        raise ValueError("frozen slot plan changed")
    enabled=[s for s in before if s["status"]=="NOT_STARTED"]
    if len(enabled)>3 or [s["status"] for s in before]!=["NOT_STARTED"]*len(enabled)+["DEFERRED_BUDGET"]*(len(before)-len(enabled)):
        raise ValueError("invalid frozen slot budget")
    for old,new in zip(before,after):
        allowed={"DEFERRED_BUDGET"} if old["status"]=="DEFERRED_BUDGET" else {"RECEIVED","FAILED_OR_BLOCKED","SKIPPED_AFTER_STOP"}
        if new["status"] not in allowed:
            raise ValueError("invalid slot transition")
    discovery_slot=final["discovery_slot"]
    if discovery_slot["status"] not in {"RECEIVED","FAILED_OR_BLOCKED"}:
        raise ValueError("invalid discovery state")
    planned=[{"slot":0,"feed":None,"tournament_ids":tournaments,**discovery_slot}]+after
    started=[s for s in planned if s.get("request_intent_at") is not None]
    if started!=planned[:len(started)] or len(started)>4:
        raise ValueError("non-prefix request intentions")
    if any(s["status"]=="RECEIVED" and s not in started for s in planned):
        raise ValueError("received slot missing request intent")
    if len(final["request_intents"])!=len(started):
        raise ValueError("missing request intent evidence")
    intents={}
    last=cutoff
    for slot,ref in zip(started,final["request_intents"]):
        row=load(ref,"REQUEST_INTENT")
        if key(row)!=key(slot) or row["request_intent_at"]!=slot["request_intent_at"]:
            raise ValueError("request intent scope mismatch")
        stamp=_time(row["request_intent_at"])
        if not last<=stamp<=completed:
            raise ValueError("request intent clock out of order")
        intents[slot["slot"]]=stamp
        last=stamp
    # Actual HTTP receipts are optional for older injected/legacy transports.
    # Their absence is UNKNOWN, never a fabricated successful dispatch.
    http_count=0
    for slot in started:
        ref=slot.get("http_receipt_ref")
        if ref is None:
            if "http_status" in slot or "http_received_at" in slot:
                raise ValueError("missing HTTP receipt file")
            continue
        row=load(ref,"HTTP_RESPONSE")
        if (row["slot"],row["feed"],row["http_status"],row["http_received_at"])!=(slot["slot"],slot["feed"],slot["http_status"],slot["http_received_at"]):
            raise ValueError("HTTP receipt mismatch")
        if row["http_received_at"] is not None:
            stamp=_time(row["http_received_at"])
            if not intents[slot["slot"]]<=stamp<=completed:
                raise ValueError("HTTP receipt clock out of order")
        elif slot["status"]=="RECEIVED":
            raise ValueError("received slot has unknown HTTP clock")
        http_count+=1
    ledger=final["ledger_receipts"]
    if (len(ledger)>len(started) or len(ledger)>final["provider_attempt_slots"] or
        not 0<=final["provider_attempt_slots"]<=1+len(enabled) or len({r["id"] for r in ledger})!=len(ledger)
        or final["ledger_reserved_count"]!=len(ledger) or
        final["ledger_http_200_count"]!=sum(r["status"]=="SUCCESS" and r["http_status"]==200 for r in ledger)):
        raise ValueError("ledger evidence inconsistent")
    for slot,row in zip(started,ledger):
        endpoint,purpose=("oddspapi fixtures","DISCOVERY") if slot["slot"]==0 else ("oddspapi tournament odds","QUALIFICATION")
        if (row["endpoint"],row["bookmaker"],row["purpose"])!=(endpoint,slot["feed"],purpose):
            raise ValueError("ledger slot scope mismatch")
        if not intents[slot["slot"]]<=_time(row["requested_at"])<=completed:
            raise ValueError("ledger clock out of order")
        if slot["status"]=="RECEIVED" and (row["status"],row["http_status"])!=("SUCCESS",200):
            raise ValueError("received slot lacks successful ledger receipt")
        if slot.get("http_receipt_ref") and row["http_status"] is not None and row["http_status"]!=slot["http_status"]:
            raise ValueError("HTTP ledger disagreement")
    received=[s for s in planned if s["status"]=="RECEIVED"]
    if len(received)>len(ledger) or received!=planned[:len(received)]:
        raise ValueError("received slots not reconciled")
    if final["status"]!="CAPTURE_STOPPED" and (len(received)!=len(enabled)+1 or len(ledger)!=len(received)):
        raise ValueError("incomplete successful capture")
    if len(phases)!=1+len(received):
        raise ValueError("missing phase receipt")
    last=_time(phases[0]["verified_local_readback_at"])
    if not cutoff<=last<=completed:
        raise ValueError("frozen readback clock invalid")
    discovery=None
    boards=defaultdict(list)
    scopes=defaultdict(set)
    for slot,ref in zip(received,phases[1:]):
        phase="DISCOVERY_RECEIVED" if slot["slot"]==0 else "BOARD_RECEIVED"
        if ref["phase"]!=phase:
            raise ValueError("incorrect phase order")
        row=load(ref,phase)
        actual=_time(row["receipt"])
        readback=_time(ref["verified_local_readback_at"])
        if row["receipt"]!=slot["receipt"] or not last<=intents[slot["slot"]]<=actual<=readback<=completed:
            raise ValueError("phase receipt clock out of order")
        if slot.get("http_received_at") and _time(slot["http_received_at"])!=actual:
            raise ValueError("parsed receipt differs from HTTP receipt")
        if phase=="DISCOVERY_RECEIVED":
            discovery=row
        else:
            if key(row)!=key(slot) or not intents[slot["slot"]]<=_time(row["request_started_at"])<=actual:
                raise ValueError("board scope or request chronology invalid")
            feed=slot["feed"]
            if any(item["feed"]!=feed or item["review"]["original_time_qualified"] is not False for item in row["rows"]):
                raise ValueError("feed or qualification mismatch")
            boards[feed].extend(row["rows"])
            scopes[feed].update(str(t) for t in slot["tournament_ids"])
        last=readback
    if set(boards)!=set(final["books"]) or any(len(rows)!=final["books"][feed]["captured_rows"] for feed,rows in boards.items()):
        raise ValueError("board count mismatch")
    if discovery and sorted(ids)!=sorted(final["unresolved_canonical_ids"]):
        raise ValueError("canonical denominator not preserved")
    return {"coverage":diagnose_coverage(ids,discovery,boards,scopes=scopes) if discovery else None,
            "local_integrity_verified":True,"independent_receipt_verified":False,
            "original_time_qualified":0,"verified_phase_files":len(phases),
            "verified_intent_files":len(started),"verified_http_receipt_files":http_count,
            "capture_status":final["status"],"slot_status_counts":dict(Counter(s["status"] for s in after)),
            "canonical_internal":len(ids),"final_sha256":hashlib.sha256(final_path.read_bytes()).hexdigest()}


def diagnose_coverage(canonical, discovery, boards, *, scopes=None):
    """Report observed stages, never infer provider absence from scoped gaps."""
    proposals=defaultdict(list)
    provider_rows=defaultdict(list)
    for row in discovery["rows"]:
        event=row.get("fixtureId")
        if event is not None:
            provider_rows[str(event)].append(row)
        if row.get("proposed_match_id") in canonical:
            proposals[row["proposed_match_id"]].append(row)
    board_index={}
    for feed,rows in boards.items():
        index=defaultdict(list)
        for row in rows:
            event=row["fixture"].get("fixtureId")
            if event is not None:
                index[str(event)].append(row)
        board_index[feed]=index
    details=[]
    for match_id in canonical:
        candidates=proposals[match_id]
        item={"match_id":match_id,"mapping_approved":False,"provider_absence_proven":False,"feeds":{}}
        if not candidates:
            item["stage"]="NO_PROPOSAL_IN_CAPTURE_SCOPE"
        elif len(candidates)!=1:
            item["stage"]="MULTIPLE_UNAPPROVED_PROPOSALS"
        else:
            candidate=candidates[0]
            event=candidate.get("fixtureId")
            item["proposed_provider_id"]=event
            if event is None or len(provider_rows[str(event)])!=1 or candidate.get("resolution")!="EXACT":
                item["stage"]="IDENTITY_EVIDENCE_UNRESOLVED"
            else:
                item["stage"]="SINGLE_UNAPPROVED_PROPOSAL"
                for feed,index in sorted(board_index.items()):
                    if scopes is not None and str(candidate.get("tournamentId")) not in scopes[feed]:
                        item["feeds"][feed]="NOT_CHECKED_IN_CAPTURE"
                        continue
                    rows=index[str(event)]
                    item["feeds"][feed]=("BOARD_FIXTURE_MISSING" if not rows else
                        "DUPLICATE_BOARD_FIXTURE" if len(rows)!=1 else
                        rows[0].get("first_parser_rejection") or rows[0]["review"]["status"])
        details.append(item)
    return {"canonical_count":len(canonical),"mapping_stage_counts":dict(Counter(x["stage"] for x in details)),
        "provider_resolution_reason_counts":dict(Counter(str(r.get("reason") or r.get("resolution") or "UNKNOWN") for r in discovery["rows"])),
        "fixtures":details,"approved_mappings":0,"original_time_qualified":0,
        "limitations":"Scope and mapping gaps are not proof of provider absence; feed flags are provider-reported, not independent freshness proof."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("final_report",type=Path)
    args=parser.parse_args()
    try:
        print(json.dumps(verify_capture(args.final_report),sort_keys=True))
        return 0
    except (OSError,ValueError,TypeError,KeyError) as exc:
        print("LOCAL_CAPTURE_VERIFICATION_FAILED:"+type(exc).__name__)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
