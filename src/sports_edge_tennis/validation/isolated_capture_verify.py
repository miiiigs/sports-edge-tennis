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

def diagnose_coverage(canonical, discovery, boards):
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
                    rows=index[str(event)]
                    item["feeds"][feed]=("BOARD_FIXTURE_MISSING" if not rows else
                        "DUPLICATE_BOARD_FIXTURE" if len(rows)!=1 else
                        rows[0]["review"]["status"])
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
