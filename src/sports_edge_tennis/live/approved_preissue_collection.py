"""Explicitly approved, selection-independent pre-issue collection.

Uses existing provider transport, atomic shared ledger and raw-first persistence.
No default runner activation, new credentials, inferred crosswalks or automatic
commercial permission. A stored pair is NOT a qualified original-time forecast.
The caller must hold the environment-wide production batch lock and share its
attempt cap with every other provider call in that cycle.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Callable

from sports_edge_tennis.live.oddspapi import (
    ODDSPAPI_PLAN_BOOKMAKERS, fetch_oddspapi_tennis_odds_by_tournaments,
    parse_oddspapi_tennis_fixture,
)
from sports_edge_tennis.live.oddspapi_ledger import OddspapiAttemptCap, OddspapiLedgerBinding
from sports_edge_tennis.odds.providers.oddspapi_tennis import (
    build_oddspapi_tennis_observation, new_oddspapi_response_id,
)
from sports_edge_tennis.odds.service import ingest_provider_observation

@dataclass(frozen=True)
class ApprovedFixture:
    match_id: int
    match_version_id: int
    api_tennis_id: str
    oddspapi_id: str
    tournament_id: int
    provider_player_1: str
    provider_player_2: str
    orientation: str
    scheduled_start: datetime
    approval_reference: str

    def __post_init__(self):
        if self.orientation not in ("DIRECT", "REVERSED"):
            raise ValueError("verified orientation required")
        if self.scheduled_start.utcoffset() is None:
            raise ValueError("aware start required")
        if any(not isinstance(x,str) or not x.strip() for x in (
            self.api_tennis_id,self.oddspapi_id,self.provider_player_1,
            self.provider_player_2,self.approval_reference)):
            raise ValueError("explicit fixture and approval references required")
        if self.provider_player_1 == self.provider_player_2:
            raise ValueError("distinct participants required")

_READY = """
SELECT EXISTS (
 SELECT 1 FROM matches m
 JOIN tournament_editions te USING (tournament_edition_id)
 JOIN LATERAL (
   SELECT * FROM match_versions v
   WHERE v.match_id=m.match_id AND v.as_of<=%(now)s
     AND v.source_observed_at<=%(now)s AND v.ingested_at<=%(now)s
   ORDER BY v.as_of DESC,v.source_observed_at DESC,v.match_version_id DESC LIMIT 1
 ) v ON TRUE
 WHERE m.match_id=%(match)s AND v.match_version_id=%(version)s
 AND v.match_status='SCHEDULED' AND NOT v.qualifying_flag
 AND v.tour_scope IN ('ATP_MAIN','CHALLENGER')
 AND v.match_start_at=%(start)s AND v.match_start_at>%(deadline)s
 AND te.start_date IS NOT NULL AND te.end_date IS NOT NULL
 AND (v.match_start_at AT TIME ZONE 'UTC')::date BETWEEN te.start_date AND te.end_date
 AND te.updated_at<=%(now)s
 AND EXISTS (SELECT 1 FROM tournament_source_ids t WHERE t.tournament_id=te.tournament_id
   AND t.source_system='ODDSPAPI' AND t.source_tournament_id=%(tournament)s AND t.created_at<=%(now)s)
 AND EXISTS (SELECT 1 FROM match_source_ids s WHERE s.match_id=m.match_id
   AND s.source_system='API_TENNIS' AND s.source_match_id=%(api)s AND s.created_at<=%(now)s)
 AND EXISTS (SELECT 1 FROM match_source_ids s WHERE s.match_id=m.match_id
   AND s.source_system='ODDSPAPI' AND s.source_match_id=%(event)s AND s.created_at<=%(now)s)
 AND EXISTS (SELECT 1 FROM player_source_ids s WHERE s.source_system='ODDSPAPI'
   AND s.source_player_id=%(p1)s AND s.created_at<=%(now)s
   AND s.player_id=CASE WHEN %(orientation)s='DIRECT' THEN v.player_1_id ELSE v.player_2_id END)
 AND EXISTS (SELECT 1 FROM player_source_ids s WHERE s.source_system='ODDSPAPI'
   AND s.source_player_id=%(p2)s AND s.created_at<=%(now)s
   AND s.player_id=CASE WHEN %(orientation)s='DIRECT' THEN v.player_2_id ELSE v.player_1_id END)
 AND NOT EXISTS (SELECT 1 FROM predictions p WHERE p.match_id=m.match_id)
 AND NOT EXISTS (SELECT 1 FROM prediction_run_targets p WHERE p.match_id=m.match_id)
)
"""

def _ready(conn, f: ApprovedFixture, now: datetime) -> bool:
    return bool(conn.execute(_READY, {
        "now":now, "match":f.match_id, "version":f.match_version_id,
        "start":f.scheduled_start, "deadline":now+timedelta(hours=1),
        "tournament":str(f.tournament_id), "api":f.api_tennis_id,
        "event":f.oddspapi_id, "p1":f.provider_player_1,
        "p2":f.provider_player_2,"orientation":f.orientation,
    }).fetchone()[0])

def collect_approved_preissue(
    conn, match_ids, cutoff, *, fixtures, api_key, authorization_reference,
    retention_reference, entitlement_verified, verified_remaining, ledger_config,
    attempt_cap: OddspapiAttemptCap, clock: Callable = lambda: datetime.now(UTC),
    fetch=fetch_oddspapi_tennis_odds_by_tournaments,
    persist=ingest_provider_observation,
):
    """Callable for the optional runner boundary. Retains the frozen denominator.

    Caller must independently verify fixture approvals and rights, own the shared
    production lock, and persist this report privately. Only existing exact
    fixture/player/tournament links are used; never creates a crosswalk.
    """
    fixtures = tuple(fixtures)
    if len(fixtures)>10 or len({f.match_id for f in fixtures})!=len(fixtures) or len({f.oddspapi_id for f in fixtures})!=len(fixtures):
        raise ValueError("unique frozen cohort of at most ten fixtures required")
    result = {"frozen":len(fixtures),"provider_calls":0,"qualified":0,
              "status":"BLOCKED","fixtures":{f.match_id:{"books":{}} for f in fixtures}}
    if not (isinstance(authorization_reference,str) and authorization_reference.strip()
            and isinstance(retention_reference,str) and retention_reference.strip()
            and entitlement_verified is True and type(verified_remaining) is int
            and verified_remaining > ledger_config.reserve and conn.autocommit):
        result["reason"]="AUTHORIZATION_RETENTION_ALLOWANCE_OR_DURABILITY_UNVERIFIED"
        return result
    if cutoff.utcoffset() is None:
        raise ValueError("aware cutoff required")
    now=clock()
    if now < cutoff:
        raise ValueError("clock before collection cutoff")
    selected=set(match_ids)
    ready=[]
    for f in fixtures:
        item=result["fixtures"][f.match_id]
        if f.match_id not in selected:
            item["status"]="NOT_IN_CURRENT_TARGETS"
        elif not _ready(conn,f,now):
            item["status"]="QUARANTINED_OR_ALREADY_TARGETED"
        else:
            item["status"]="AWAITING_PRICE"
            ready.append(f)
    if not ready:
        result["reason"]="NO_APPROVED_UNISSUED_FIXTURES"
        return result
    tournaments=sorted({f.tournament_id for f in ready})
    chunks=[tuple(tournaments[i:i+5]) for i in range(0,len(tournaments),5)]
    budget=min(attempt_cap.remaining, verified_remaining-ledger_config.reserve)
    if len(chunks)*len(ODDSPAPI_PLAN_BOOKMAKERS)>budget:
        result["reason"]="INSUFFICIENT_SHARED_BUDGET_FOR_FROZEN_COHORT"
        return result
    starting_attempts=attempt_cap.used
    ledger=OddspapiLedgerBinding(conn=conn,config=ledger_config,
        request_purpose="QUALIFICATION",classification="SHADOW",
        correlation_id="preissue:"+cutoff.isoformat(),attempt_cap=attempt_cap)
    for book in ODDSPAPI_PLAN_BOOKMAKERS:
        for chunk in chunks:
            now=clock()
            members=[f for f in ready if f.tournament_id in chunk and _ready(conn,f,now)]
            if not members:
                continue
            if now-cutoff>=timedelta(seconds=90):
                result["reason"]="BOUNDED_COLLECTION_WINDOW_EXHAUSTED"
                return result
            if result["provider_calls"]:
                # Respect the documented existing transport pacing.
                import time
                time.sleep(1)
            if clock()-cutoff>=timedelta(seconds=90):
                result["reason"]="BOUNDED_COLLECTION_WINDOW_EXHAUSTED"
                return result
            try:
                received,rows=fetch(api_key,tournament_ids=chunk,bookmaker=book,
                    timeout=10,max_attempts=1,ledger=ledger,clock=clock)
            except Exception:
                result["provider_calls"]=attempt_cap.used-starting_attempts
                result["reason"]="PROVIDER_OR_LEDGER_FAILURE_STOPPED"
                return result
            result["provider_calls"]=attempt_cap.used-starting_attempts
            if received.utcoffset() is None or received < now or received > clock():
                result["reason"]="INVALID_RESPONSE_CLOCK"
                return result
            if clock()-cutoff>=timedelta(seconds=90):
                result["reason"]="LATE_RESPONSE_NOT_PERSISTED"
                return result
            response_id=new_oddspapi_response_id(received_at=received)
            for f in members:
                item=result["fixtures"][f.match_id]
                matches=[row for row in rows if str(row.get("fixtureId"))==f.oddspapi_id]
                if not matches:
                    # Negative evidence must be explicit: a requested book that
                    # returned nothing is recorded, never left as silence.
                    item["books"][book]={"status":"REQUESTED_BOOK_ABSENT"}
                if len(matches)!=1:
                    item["books"][book]={"status":"MISSING_OR_DUPLICATE_PROVIDER_FIXTURE"}
                    continue
                row=matches[0]
                try:
                    envelope=parse_oddspapi_tennis_fixture(row)
                except ValueError:
                    item["books"][book]={"status":"INVALID_PROVIDER_IDENTITY"}
                    continue
                if (envelope.tournament_id!=f.tournament_id or
                        envelope.participant_1_id!=f.provider_player_1 or
                        envelope.participant_2_id!=f.provider_player_2 or
                        envelope.match_start_at!=f.scheduled_start or
                        not _ready(conn,f,clock())):
                    item["books"][book]={"status":"IDENTITY_OR_DEADLINE_CHANGED"}
                    continue
                observation=build_oddspapi_tennis_observation(
                    event_payload=row,received_at=received,response_id=response_id,
                    allowed_bookmakers=(book,))
                try:
                    persisted=persist(conn,observation)
                except Exception:
                    item["books"][book]={"status":"PERSISTENCE_FAILED"}
                    result["reason"]="PERSISTENCE_FAILURE_STOPPED"
                    return result
                # Raw-first writer and an autocommit connection acknowledge actual
                # storage; reread the exact response lineage, not a prefix.
                raw=conn.execute(
                    "SELECT raw_odds_observation_id FROM raw_odds_observations "
                    "WHERE provider_code='ODDSPAPI' AND provider_event_id=%s "
                    "AND provider_response_id=%s",(f.oddspapi_id,response_id)).fetchall()
                item["books"][book]={
                    "status":"STORED_UNQUALIFIED" if len(raw)==1 else "RAW_RETRIEVAL_FAILED",
                    "raw_ids":[r[0] for r in raw],
                    "normalized":persisted.normalized_inserted+persisted.normalized_existing,
                    "received_at":received.isoformat(),
                }
    for f in ready:
        item=result["fixtures"][f.match_id]
        item["status"]="COLLECTION_ATTEMPTED" if item["books"] else "NO_REQUEST_COMPLETED"
    # Durable pending-acquisition projection, shared with the runtime seam. A
    # stored pair links its evidence digest; no captured book leaves the fixture
    # pending so the next cycle can retry from durable state. Neither branch can
    # create an actionable selection: only the odds pipeline does that, and a
    # stored pair is explicitly not original-time forecast evidence.
    import hashlib as _hashlib, json as _json
    from datetime import timedelta as _timedelta
    from sports_edge_tennis.live import acquisition_pending
    for f in ready:
        item=result["fixtures"][f.match_id]
        deadline=f.scheduled_start-_timedelta(minutes=30)
        stored=[b for b in item["books"].values()
                if isinstance(b,dict) and b.get("status")=="STORED_UNQUALIFIED"]
        try:
            if stored:
                digest=_hashlib.sha256(_json.dumps(item["books"],sort_keys=True,
                    default=str).encode()).hexdigest()
                acquisition_pending.record_pending(conn,match_id=f.match_id,
                    deadline=deadline,reason="CAPTURE_ATTEMPTED",clock=clock)
                acquisition_pending.mark_captured(conn,match_id=f.match_id,
                    deadline=deadline,evidence_sha256=digest,clock=clock)
                item["pending_state"]="CAPTURED"
            else:
                acquisition_pending.record_pending(conn,match_id=f.match_id,
                    deadline=deadline,reason="PRICE_UNAVAILABLE",clock=clock)
                item["pending_state"]="PENDING"
        except Exception:
            item["pending_state"]="PENDING_STATE_WRITE_FAILED"
    result["status"]="COLLECTION_ATTEMPTED_NOT_ORIGINAL_TIME_PROOF"
    return result
