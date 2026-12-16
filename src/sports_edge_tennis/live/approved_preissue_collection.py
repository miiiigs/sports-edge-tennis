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
from decimal import Decimal
from typing import Callable
import hashlib
import json

from sports_edge_tennis.live.oddspapi import (
    ODDSPAPI_PLAN_BOOKMAKERS, fetch_oddspapi_tennis_odds_by_tournaments,
    parse_oddspapi_tennis_fixture,
)
from sports_edge_tennis.live.oddspapi_ledger import OddspapiAttemptCap, OddspapiLedgerBinding
from sports_edge_tennis.odds.providers.oddspapi_tennis import (
    build_oddspapi_tennis_observation, new_oddspapi_response_id,
)
from sports_edge_tennis.odds.service import ingest_provider_observation
from sports_edge_tennis.live import acquisition_pending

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

_READY_CORE = """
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
"""

# Original pre-issue eligibility: the fixture must not yet have any forecast or
# forecast target. Do not relax this query to admit retries; delayed receipts
# are a separate, explicitly labelled acquisition phase below.
_READY = "SELECT EXISTS (" + _READY_CORE + """
 AND NOT EXISTS (SELECT 1 FROM predictions p WHERE p.match_id=%(match)s)
 AND NOT EXISTS (SELECT 1 FROM prediction_run_targets p WHERE p.match_id=%(match)s)
)"""

# Delayed acquisition retry: only a fixture that already has an issued forecast
# or target AND an explicit, still-live PENDING durable acquisition row may be
# retried. INVALIDATED, EXPIRED, CAPTURED and abandoned rows never reopen.
_DELAYED_RETRY = "SELECT EXISTS (" + _READY_CORE + """
 AND (EXISTS (SELECT 1 FROM predictions p WHERE p.match_id=%(match)s)
      OR EXISTS (SELECT 1 FROM prediction_run_targets p WHERE p.match_id=%(match)s))
 AND EXISTS (SELECT 1 FROM acquisition_pending ap
   WHERE ap.match_id=%(match)s AND ap.state='PENDING'
     AND ap.deadline=%(pending_deadline)s AND ap.deadline>%(now)s)
)"""

_PENDING_LEAD = timedelta(minutes=30)


def _params(f: ApprovedFixture, now: datetime) -> dict:
    return {
        "now":now, "match":f.match_id, "version":f.match_version_id,
        "start":f.scheduled_start, "deadline":now+timedelta(hours=1),
        "tournament":str(f.tournament_id), "api":f.api_tennis_id,
        "event":f.oddspapi_id, "p1":f.provider_player_1,
        "p2":f.provider_player_2,"orientation":f.orientation,
        "pending_deadline":f.scheduled_start-_PENDING_LEAD,
    }

def _ready(conn, f: ApprovedFixture, now: datetime) -> bool:
    return bool(conn.execute(_READY, _params(f, now)).fetchone()[0])

def _delayed_retry_ready(conn, f: ApprovedFixture, now: datetime) -> bool:
    return bool(conn.execute(_DELAYED_RETRY, _params(f, now)).fetchone()[0])

def _collection_phase(conn, f: ApprovedFixture, now: datetime) -> str | None:
    if _ready(conn, f, now):
        return "ORIGINAL_PREISSUE"
    if _delayed_retry_ready(conn, f, now):
        return "DELAYED_RETRY"
    return None

def _complete_two_sided_price_evidence(conn, *, match_id: int,
                                        raw_id: int) -> dict | None:
    """Explicit OPEN PLAYER_1/PLAYER_2 pair from the exact raw observation."""
    rows = conn.execute(
        """SELECT o.bookmaker_code, o.source_snapshot_id,
                  max(o.decimal_price) FILTER (
                    WHERE o.selection_type='PLAYER_1' AND o.market_status='OPEN') AS p1,
                  max(o.decimal_price) FILTER (
                    WHERE o.selection_type='PLAYER_2' AND o.market_status='OPEN') AS p2,
                  count(*) FILTER (
                    WHERE o.selection_type='PLAYER_1' AND o.market_status='OPEN'
                      AND o.decimal_price>1) AS p1_n,
                  count(*) FILTER (
                    WHERE o.selection_type='PLAYER_2' AND o.market_status='OPEN'
                      AND o.decimal_price>1) AS p2_n,
                  count(*) AS total_rows
           FROM odds_snapshots o
           WHERE o.raw_odds_observation_id=%(raw_id)s
             AND o.match_id=%(match_id)s
             AND o.market_type='MATCH_WINNER'
             AND o.selection_type IN ('PLAYER_1','PLAYER_2')
           GROUP BY o.bookmaker_code, o.source_snapshot_id
           ORDER BY o.bookmaker_code, o.source_snapshot_id""",
        {"raw_id": raw_id, "match_id": match_id},
    ).fetchall()
    for code, snapshot, p1, p2, p1_n, p2_n, total in rows:
        if p1 is None or p2 is None:
            continue
        if int(p1_n) != 1 or int(p2_n) != 1 or int(total) != 2:
            continue
        price_1, price_2 = Decimal(p1), Decimal(p2)
        booksum = Decimal("1") / price_1 + Decimal("1") / price_2
        if price_1 <= 1 or price_2 <= 1 or booksum < 1:
            continue
        return {
            "raw_odds_observation_id": raw_id,
            "bookmaker_code": str(code),
            "source_snapshot_id": str(snapshot) if snapshot is not None else None,
            "selection_type": "OPEN_TWO_SIDED_PAIR",
            "player_1_price": str(price_1),
            "player_2_price": str(price_2),
            "booksum": str(booksum),
        }
    return None

def _request_member(f: ApprovedFixture) -> dict:
    """Existing approved identifiers, before price outcomes; namespaces explicit."""
    return {
        "match_id": f.match_id, "match_version_id": f.match_version_id,
        "api_tennis_match_id": f.api_tennis_id,
        "oddspapi_fixture_id": f.oddspapi_id,
        "oddspapi_tournament_id": f.tournament_id,
        "oddspapi_player_1_id": f.provider_player_1,
        "oddspapi_player_2_id": f.provider_player_2,
        "provider_orientation": f.orientation,
        "scheduled_start_at_utc": f.scheduled_start.astimezone(UTC).isoformat(),
        "approval_reference_sha256": hashlib.sha256(f.approval_reference.encode()).hexdigest(),
    }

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
    phases={}
    for f in fixtures:
        item=result["fixtures"][f.match_id]
        if f.match_id not in selected:
            item["status"]="NOT_IN_CURRENT_TARGETS"
        else:
            phase=_collection_phase(conn,f,now)
            if phase is None:
                item["status"]="QUARANTINED_OR_ALREADY_TARGETED"
            else:
                item["status"]="AWAITING_PRICE"
                item["acquisition_phase"]=phase
                phases[f.match_id]=phase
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
    # Establish the recovery row before any billable attempt. Every early
    # transport or raw/normalization failure must leave a durable retry window.
    # This is one attempt per collector invocation, not one per requested book.
    active=[]
    for f in ready:
        item=result["fixtures"][f.match_id]
        try:
            state=acquisition_pending.record_pending(conn,match_id=f.match_id,
                match_version_id=f.match_version_id,
                deadline=f.scheduled_start-_PENDING_LEAD,
                reason=("DELAYED_PRICE_UNAVAILABLE"
                        if phases[f.match_id]=="DELAYED_RETRY" else
                        "PRICE_UNAVAILABLE"),clock=clock)
        except Exception:
            item["pending_state"]="PENDING_STATE_WRITE_FAILED"
            result["reason"]="PENDING_STATE_FAILURE_STOPPED"
            return result
        item["pending_state"]=state.state
        item["pending_reason"]=state.last_reason
        item["pending_evidence_sha256"]=state.evidence_sha256
        item["pending_match_version_id"]=state.match_version_id
        if (state.state==acquisition_pending.CAPTURED
                and state.match_version_id not in (None,f.match_version_id)):
            # Keep the older captured record intact. A fresh approved version
            # cannot silently reuse its terminal window or evidence digest.
            item["status"]="CAPTURED_WINDOW_VERSION_CONFLICT"
            continue
        if state.state in (acquisition_pending.PENDING,acquisition_pending.CAPTURED):
            active.append(f)
        else:
            item["status"]="TERMINAL_ACQUISITION_WINDOW"
    ready=active
    if not ready:
        result["reason"]="NO_ACTIVE_APPROVED_ACQUISITION_WINDOWS"
        return result
    starting_attempts=attempt_cap.used
    cohort = {
        "collection_cutoff_at_utc": cutoff.astimezone(UTC).isoformat(),
        "fixtures": [_request_member(f) for f in sorted(fixtures, key=lambda x: x.match_id)],
    }
    cohort_sha256 = hashlib.sha256(json.dumps(
        cohort, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    ledger=OddspapiLedgerBinding(conn=conn,config=ledger_config,
        request_purpose="QUALIFICATION",classification="SHADOW",
        correlation_id="preissue:"+cutoff.isoformat(),attempt_cap=attempt_cap)
    for book in ODDSPAPI_PLAN_BOOKMAKERS:
        for chunk in chunks:
            now=clock()
            members=[f for f in ready if f.tournament_id in chunk
                     and _collection_phase(conn,f,now)==phases[f.match_id]]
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
            membership = {
                "schema": "APPROVED_PREISSUE_REQUEST_MEMBERS_V1",
                "fixture_id_scope": "COLLECTOR_DATABASE_LOCAL",
                "ledger_id_scope": "EXISTING_REPORT_DATABASE_AND_CORRELATION",
                "source_production_fixture_binding": "NOT_ASSERTED_JOIN_EXISTING_MANIFEST",
                "cohort_sha256": cohort_sha256,
                "cohort_match_versions": [[f.match_id, f.match_version_id]
                    for f in sorted(fixtures, key=lambda x: x.match_id)],
                "collection_cutoff_at_utc": cohort["collection_cutoff_at_utc"],
                "membership_as_of_utc": now.astimezone(UTC).isoformat(),
                "bookmaker": book, "oddspapi_tournament_ids": list(chunk),
                "request_members": [dict(_request_member(f), acquisition_phase=phases[f.match_id])
                    for f in sorted(members, key=lambda x: x.match_id)],
            }
            try:
                with ledger.request_membership(membership):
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
                    # returned nothing is recorded, never overwritten by the
                    # missing/duplicate classification below.
                    item["books"][book]={"status":"REQUESTED_BOOK_ABSENT"}
                    continue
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
                        _collection_phase(conn,f,clock())!=phases[f.match_id]):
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
                raw_ids=[r[0] for r in raw]
                normalized_total=(persisted.normalized_inserted
                                  +persisted.normalized_existing)
                evidence=None
                if len(raw)==1 and normalized_total>=2:
                    evidence=_complete_two_sided_price_evidence(
                        conn,match_id=f.match_id,raw_id=raw_ids[0])
                item["books"][book]={
                    "status":"STORED_UNQUALIFIED" if len(raw)==1 else "RAW_RETRIEVAL_FAILED",
                    "raw_ids":raw_ids,
                    "normalized":normalized_total,
                    "received_at":received.isoformat(),
                    "two_sided_price_evidence":evidence,
                    "two_sided_price_evidence_absent_reason":(
                        None if evidence is not None else
                        "NO_COMPLETE_OPEN_TWO_SIDED_PAIR"),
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
    for f in ready:
        item=result["fixtures"][f.match_id]
        phase=phases[f.match_id]
        deadline=f.scheduled_start-_PENDING_LEAD
        stored_raw=[b for b in item["books"].values()
                    if isinstance(b,dict) and b.get("status")=="STORED_UNQUALIFIED"]
        complete=[b for b in stored_raw
                  if isinstance(b.get("two_sided_price_evidence"),dict)]
        try:
            if complete and _collection_phase(conn,f,clock())!=phase:
                acquisition_pending.mark_terminal(conn,match_id=f.match_id,
                    deadline=deadline,state=acquisition_pending.INVALIDATED,
                    reason="FIXTURE_OR_TARGET_CHANGED",clock=clock)
            elif complete:
                digest_payload={"acquisition_phase":phase,"match_id":f.match_id,
                                "books":item["books"]}
                digest=_hashlib.sha256(_json.dumps(digest_payload,sort_keys=True,
                    default=str).encode()).hexdigest()
                acquisition_pending.mark_captured(conn,match_id=f.match_id,
                    match_version_id=f.match_version_id,deadline=deadline,
                    evidence_sha256=digest,
                    reason=("DELAYED_CAPTURE_ATTEMPTED"
                            if phase=="DELAYED_RETRY" else "CAPTURE_ATTEMPTED"),
                    clock=clock)
            else:
                reason=("DELAYED_PRICE_UNAVAILABLE"
                        if phase=="DELAYED_RETRY" and not stored_raw else
                        ("RAW_STORED_NO_COMPLETE_TWO_SIDED_PRICE"
                         if stored_raw else "PRICE_UNAVAILABLE"))
                conn.execute(
                    """UPDATE acquisition_pending SET last_reason=%(reason)s,
                              updated_at=%(now)s
                       WHERE match_id=%(match)s AND deadline=%(deadline)s
                         AND state='PENDING' AND match_version_id=%(version)s
                         AND last_attempt_at<=%(now)s""",
                    {"reason":reason,"now":clock(),"match":f.match_id,
                     "deadline":deadline,"version":f.match_version_id})
            state=acquisition_pending.pending_for_window(conn,
                match_id=f.match_id,deadline=deadline)
            if state is None:
                raise RuntimeError("pending window missing after collection")
            item["pending_state"]=state.state
            item["pending_reason"]=state.last_reason
            item["pending_evidence_sha256"]=state.evidence_sha256
            item["pending_match_version_id"]=state.match_version_id
        except Exception:
            item["pending_state"]="PENDING_STATE_WRITE_FAILED"
    result["status"]="COLLECTION_ATTEMPTED_NOT_ORIGINAL_TIME_PROOF"
    return result
