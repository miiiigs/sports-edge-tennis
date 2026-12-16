"""Current-head delayed retries joined to the earlier durable pending proposal.

Every transport response and every fault in this file is invented. SQL, request
ledger, raw-first persistence, normalization, collector and pending transitions
execute natively in the disposable database supplied by the parent reviewer.
No provider, hosted service, publication or security-role path is used.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
import hashlib
import importlib
import json
from pathlib import Path

import psycopg
import pytest

from sports_edge_tennis.live import acquisition_pending as pending
from sports_edge_tennis.live import approved_preissue_collection as collector
from sports_edge_tennis.live.oddspapi_ledger import OddspapiAttemptCap, OddspapiLedgerConfig
from sports_edge_tennis.odds import service
from tests.abstention_helpers import insert_run, insert_target
from tests.test_approved_preissue_collection_postgres import _seed_fixture, _payload


@pytest.fixture(autouse=True)
def _no_pacing(monkeypatch, record_property):
    monkeypatch.setattr("time.sleep", lambda *a: None)
    modules={}
    for suffix in ("live.approved_preissue_collection", "live.acquisition_pending",
                   "odds.service", "odds.persistence"):
        module=importlib.import_module("sports_edge_tennis."+suffix)
        path=Path(module.__file__).resolve()
        modules[suffix]={"path":str(path),"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
    record_property("actual_imports",json.dumps(modules,sort_keys=True))


def _row(postgres_dsn, fixture):
    # Separate committed reader: the assertion is about persisted recovery,
    # not a returned Python object or a borrowed transaction.
    with psycopg.connect(postgres_dsn,autocommit=True) as reader:
        row=reader.execute(
            "SELECT state,match_version_id,attempt_count,last_reason,evidence_sha256 "
            "FROM acquisition_pending WHERE match_id=%s AND deadline=%s",
            (fixture.match_id,fixture.scheduled_start-timedelta(minutes=30))).fetchone()
        counts=reader.execute("""SELECT
            (SELECT count(*) FROM raw_odds_observations),
            (SELECT count(*) FROM odds_snapshots),
            (SELECT count(*) FROM oddspapi_request_ledger),
            (SELECT count(*) FROM decisions)""").fetchone()
    return row,counts


def _target(db,fixture,now):
    run=insert_run(db,as_of=now-timedelta(minutes=1))
    insert_target(db,run_id=run,match_id=fixture.match_id)


def _collect(db,fixture,now,*,fail_book=None,variant="complete",persist=None,
             after_persist=None):
    cap=OddspapiAttemptCap(5)
    def fetch(key,**kwargs):
        book=kwargs["bookmaker"]
        ledger=kwargs["ledger"]
        attempt=ledger.reserve(endpoint="synthetic-review-odds",bookmaker=book,
                               chunk_size=1,now=now)
        if book==fail_book:
            ledger.record(attempt,success=False,http_status=503)
            raise RuntimeError("invented transport interruption")
        ledger.record(attempt,success=True,http_status=200)
        return now,[_payload(book,fixture.scheduled_start,variant=variant)]
    writer=persist or service.ingest_provider_observation
    def write(conn,observation):
        result=writer(conn,observation)
        if after_persist is not None:
            after_persist(conn,observation)
        return result
    return collector.collect_approved_preissue(
        db,(fixture.match_id,),now,fixtures=[fixture],api_key="synthetic-no-network",
        authorization_reference="synthetic-local-review",retention_reference="synthetic",
        entitlement_verified=True,verified_remaining=1000,
        ledger_config=OddspapiLedgerConfig(),attempt_cap=cap,clock=lambda:now,
        fetch=fetch,persist=write)


def _note(record_property,**values):
    record_property("observed",json.dumps(values,sort_keys=True,default=str))


@pytest.mark.parametrize("fail_book",["pinnacle+30","1xbet"])
def test_original_transport_failure_leaves_durable_state_for_later_delayed_retry(
        db,postgres_dsn,record_property,fail_book):
    f,start,now=_seed_fixture(db)
    first=_collect(db,f,now,fail_book=fail_book)
    first_row,first_counts=_row(postgres_dsn,f)
    _target(db,f,now)
    second=_collect(db,f,now+timedelta(seconds=5))
    second_row,second_counts=_row(postgres_dsn,f)
    _note(record_property,failure_book=fail_book,first=first,first_row=first_row,
          first_counts=first_counts,second=second,second_row=second_row,
          second_counts=second_counts)
    assert first["reason"]=="PROVIDER_OR_LEDGER_FAILURE_STOPPED"
    assert first_row is not None and first_row[0]=="PENDING"
    assert first_row[1]==f.match_version_id
    assert second["fixtures"][f.match_id]["acquisition_phase"]=="DELAYED_RETRY"
    assert second_row[:3]==("CAPTURED",f.match_version_id,2)
    assert second_row[3]=="DELAYED_CAPTURE_ATTEMPTED"
    assert second_row[4] and len(second_row[4])==64
    assert second_counts[3]==0 and second["qualified"]==0


def test_raw_first_normalization_interruption_leaves_delayed_recovery(
        db,postgres_dsn,monkeypatch,record_property):
    f,start,now=_seed_fixture(db)
    original=service._normalize_observation
    def fail_normalization(*args,**kwargs):
        raise RuntimeError("invented post-raw normalization interruption")
    monkeypatch.setattr(service,"_normalize_observation",fail_normalization)
    first=_collect(db,f,now)
    monkeypatch.setattr(service,"_normalize_observation",original)
    first_row,first_counts=_row(postgres_dsn,f)
    _target(db,f,now)
    second=_collect(db,f,now+timedelta(seconds=5))
    second_row,second_counts=_row(postgres_dsn,f)
    _note(record_property,first=first,first_row=first_row,first_counts=first_counts,
          second=second,second_row=second_row,second_counts=second_counts)
    assert first["reason"]=="PERSISTENCE_FAILURE_STOPPED"
    assert first_counts==(1,0,1,0)
    assert first_row is not None and first_row[0]=="PENDING"
    assert second["fixtures"][f.match_id]["acquisition_phase"]=="DELAYED_RETRY"
    assert second_row[:3]==("CAPTURED",f.match_version_id,2)
    assert second_counts==(4,6,4,0)
    assert second["qualified"]==0


@pytest.mark.parametrize("terminal",["INVALIDATED","EXPIRED","BUDGET_EXHAUSTED","ABANDONED"])
def test_original_route_does_not_reopen_existing_terminal_window(
        db,postgres_dsn,record_property,terminal):
    f,start,now=_seed_fixture(db)
    deadline=start-timedelta(minutes=30)
    pending.record_pending(db,match_id=f.match_id,match_version_id=f.match_version_id,
                           deadline=deadline,reason="seed",clock=lambda:now)
    pending.mark_terminal(db,match_id=f.match_id,deadline=deadline,
                          state=terminal,reason="explicit terminal",clock=lambda:now)
    report=_collect(db,f,now+timedelta(seconds=1))
    row,counts=_row(postgres_dsn,f)
    _note(record_property,terminal=terminal,report=report,row=row,counts=counts)
    assert row[0]==terminal and row[3]=="explicit terminal"
    assert report["provider_calls"]==0 and counts==(0,0,0,0)
    assert report["fixtures"][f.match_id]["pending_state"]==terminal


def test_delayed_invalidation_after_raw_write_is_preserved_in_report_and_storage(
        db,postgres_dsn,record_property):
    f,start,now=_seed_fixture(db)
    deadline=start-timedelta(minutes=30)
    pending.record_pending(db,match_id=f.match_id,match_version_id=f.match_version_id,
                           deadline=deadline,reason="seed",clock=lambda:now)
    _target(db,f,now)
    def invalidate(conn,observation):
        with psycopg.connect(postgres_dsn,autocommit=True) as other:
            pending.mark_terminal(other,match_id=f.match_id,deadline=deadline,
                state="INVALIDATED",reason="synthetic committed revision",
                clock=lambda:now+timedelta(seconds=1))
    report=_collect(db,f,now,after_persist=invalidate)
    row,counts=_row(postgres_dsn,f)
    _note(record_property,report=report,row=row,counts=counts)
    assert report["fixtures"][f.match_id]["acquisition_phase"]=="DELAYED_RETRY"
    assert counts==(1,2,1,0)
    assert row[0]=="INVALIDATED" and row[4] is None
    assert row[3]=="synthetic committed revision"
    assert report["fixtures"][f.match_id]["pending_state"]==row[0]
    assert report["qualified"]==0


def test_pending_old_version_cannot_be_relabelled_by_delayed_retry(
        db,postgres_dsn,record_property):
    f,start,now=_seed_fixture(db)
    pending.record_pending(db,match_id=f.match_id,match_version_id=f.match_version_id,
        deadline=start-timedelta(minutes=30),reason="seed",clock=lambda:now)
    _target(db,f,now)
    stamp=now+timedelta(seconds=1)
    new_version=db.execute("""INSERT INTO match_versions
        (match_id,player_1_id,player_2_id,match_start_at,tour_scope,competition_tier,
         surface,round_code,best_of_sets,qualifying_flag,match_status,
         source_observed_at,as_of,ingested_at)
        SELECT match_id,player_1_id,player_2_id,match_start_at,tour_scope,competition_tier,
         surface,round_code,best_of_sets,qualifying_flag,match_status,%s,%s,%s
        FROM match_versions WHERE match_version_id=%s RETURNING match_version_id""",
        (stamp,stamp,stamp,f.match_version_id)).fetchone()[0]
    revised=replace(f,match_version_id=new_version)
    report=_collect(db,revised,stamp+timedelta(seconds=1))
    row,counts=_row(postgres_dsn,f)
    _note(record_property,old=f.match_version_id,revised=new_version,
          report=report,row=row,counts=counts)
    assert report["provider_calls"]==0 and counts==(0,0,0,0)
    assert row[:2]==("INVALIDATED",f.match_version_id)
    assert row[3]=="FIXTURE_VERSION_CHANGED" and row[4] is None


@pytest.mark.parametrize("variant",["suspended","market_inactive","missing_side"])
def test_latest_open_pair_contract_is_preserved_during_delayed_retry(
        db,postgres_dsn,record_property,variant):
    f,start,now=_seed_fixture(db)
    pending.record_pending(db,match_id=f.match_id,match_version_id=f.match_version_id,
        deadline=start-timedelta(minutes=30),reason="seed",clock=lambda:now)
    _target(db,f,now)
    report=_collect(db,f,now+timedelta(seconds=1),variant=variant)
    row,counts=_row(postgres_dsn,f)
    _note(record_property,variant=variant,report=report,row=row,counts=counts)
    item=report["fixtures"][f.match_id]
    assert item["acquisition_phase"]=="DELAYED_RETRY"
    assert item["pending_state"]==row[0]=="PENDING"
    assert row[4] is None and row[2]==2
    assert row[3]=="RAW_STORED_NO_COMPLETE_TWO_SIDED_PRICE"
    assert all(v["two_sided_price_evidence"] is None for v in item["books"].values())
    assert report["qualified"]==0 and counts[3]==0


def test_captured_old_version_is_preserved_and_cannot_be_reused_for_new_version_refresh(
        db,postgres_dsn,record_property):
    f,start,now=_seed_fixture(db)
    deadline=start-timedelta(minutes=30)
    pending.record_pending(db,match_id=f.match_id,match_version_id=f.match_version_id,
        deadline=deadline,reason="prior captured window",clock=lambda:now)
    pending.mark_captured(db,match_id=f.match_id,deadline=deadline,
        evidence_sha256="c"*64,clock=lambda:now)
    stamp=now+timedelta(seconds=1)
    new_version=db.execute("""INSERT INTO match_versions
        (match_id,player_1_id,player_2_id,match_start_at,tour_scope,competition_tier,
         surface,round_code,best_of_sets,qualifying_flag,match_status,
         source_observed_at,as_of,ingested_at)
        SELECT match_id,player_1_id,player_2_id,match_start_at,tour_scope,competition_tier,
         surface,round_code,best_of_sets,qualifying_flag,match_status,%s,%s,%s
        FROM match_versions WHERE match_version_id=%s RETURNING match_version_id""",
        (stamp,stamp,stamp,f.match_version_id)).fetchone()[0]
    report=_collect(db,replace(f,match_version_id=new_version),stamp+timedelta(seconds=1))
    row,counts=_row(postgres_dsn,f)
    _note(record_property,old=f.match_version_id,revised=new_version,
          report=report,row=row,counts=counts)
    assert report["provider_calls"]==0 and counts==(0,0,0,0)
    assert row[:3]==("CAPTURED",f.match_version_id,1)
    assert row[3:]==("prior captured window","c"*64)
    assert report["fixtures"][f.match_id]["status"]=="CAPTURED_WINDOW_VERSION_CONFLICT"
    assert report["fixtures"][f.match_id]["pending_match_version_id"]==f.match_version_id


def test_same_version_captured_window_still_allows_explicit_original_refresh(
        db,postgres_dsn,record_property):
    f,start,now=_seed_fixture(db)
    deadline=start-timedelta(minutes=30)
    pending.record_pending(db,match_id=f.match_id,match_version_id=f.match_version_id,
        deadline=deadline,reason="prior captured window",clock=lambda:now)
    pending.mark_captured(db,match_id=f.match_id,deadline=deadline,
        evidence_sha256="c"*64,clock=lambda:now)
    report=_collect(db,f,now+timedelta(seconds=1))
    row,counts=_row(postgres_dsn,f)
    _note(record_property,report=report,row=row,counts=counts)
    assert report["provider_calls"]==3 and counts==(3,6,3,0)
    item=report["fixtures"][f.match_id]
    assert item["acquisition_phase"]=="ORIGINAL_PREISSUE"
    assert item["pending_state"]==row[0]=="CAPTURED"
    assert all(v["two_sided_price_evidence"] is not None for v in item["books"].values())
    assert report["qualified"]==0
