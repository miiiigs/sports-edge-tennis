"""Synthetic PostgreSQL integration of real merge, identity, writer and readers.

The pending-transaction assertion deliberately documents a remaining gap,
not acceptance of customer protection while an observation is uncommitted.
No supplier, production database or graphical browser is used.
"""
from copy import deepcopy
from pathlib import Path
from sports_edge_tennis.live.pending_acquisition_review import begin_broad_many, lock_issued_pair, resolve_issued_pair
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import psycopg
import pytest

from sports_edge_tennis.live.oddspapi import merge_oddspapi_odds_books
from sports_edge_tennis.live.oddspapi_odds import ingest_oddspapi_tennis_odds
from sports_edge_tennis.market import ensure_market_policy_version_v1, evaluate_and_persist_market_slate
from sports_edge_tennis.market.persistence import load_match_winner_odds
from sports_edge_tennis.publication import PublicationError, publish_new_bet_decision
from sports_edge_tennis.veto import integration
from sports_edge_tennis.dashboard.read_model import get_issued_market_decisions
from sports_edge_tennis.dashboard.current_offer import current_offer_available
from test_api_tennis_oddspapi_pairing import _canonical_match
from test_dec02_runner_dashboard_trace import _seed_trace_run, _seed_trace_manager
from test_dashboard_issued_picks_postgres import _seed_configs, SHARP
from test_oddspapi_tennis_provider import _event

@pytest.fixture
def review_tables(db):
    sql = Path(__file__).resolve().parents[1] / "ops/validation/proposals/pending_market_gate.sql"
    db.execute(sql.read_text(encoding="utf-8"))
    try:
        yield
    finally:
        db.execute("DROP TABLE pending_market_gate_prototype")
        db.execute("DROP TABLE pending_book_scope_prototype")


@pytest.mark.parametrize("withdrawn",["bet365","pinnacle+30"])
@pytest.mark.parametrize("protected",[False,True])
def test_real_writer_withdrawal_and_pending_visibility_gap(db,postgres_dsn,withdrawn,protected,review_tables,monkeypatch,tmp_path):
    start=datetime.now(UTC)+timedelta(hours=3)
    mid,_,_=_canonical_match(db,start=start,observed_at=datetime.now(UTC)-timedelta(minutes=1))
    configs=_seed_configs(db)
    policy=ensure_market_policy_version_v1(db)
    payload=_event()
    payload.update(participant1Name="Novak Djokovic",participant2Name="Daniil Medvedev",
                   startTime=start.isoformat(),statusId=0)
    for slug,prices in (("bet365",("1.83","1.90")),("pinnacle+30",("1.90","1.90"))):
        b=payload["bookmakerOdds"][slug]
        b["bookmakerIsActive"]=True
        for side,price in zip(("121","122"),prices):
            b["markets"]["121"]["outcomes"][side]["players"]["0"]["price"]=price
        db.execute("""INSERT INTO provider_bookmaker_mappings
            (provider_code,provider_bookmaker_key,mapping_version,bookmaker_code,normalization_class,effective_from)
            VALUES ('ODDSPAPI',%s,1,%s,%s,%s)""",
            (slug,"BET365" if slug=="bet365" else "PINNACLE",
             "OFFERED" if slug=="bet365" else "SHARP",start-timedelta(days=1)))
    discovery=deepcopy(payload)
    discovery.pop("bookmakerOdds")
    def ingest(conn,book_rows,response,received=None):
        return ingest_oddspapi_tennis_odds(conn,
            payload_rows=merge_oddspapi_odds_books([discovery],book_rows),
            received_at=received or datetime.now(UTC),candidate_match_ids=(mid,),response_id=response)
    first_receipt=datetime.now(UTC)
    first=ingest(db,[payload],"initial",first_receipt)
    assert first.exact_events==1 and first.normalized_quotes==4
    cutoff=datetime.now(UTC)
    quotes=load_match_winner_odds(db,match_id=mid,decision_as_of=cutoff)
    assert len(quotes)==4 and all(q.market_status=="OPEN" for q in quotes)
    # Resolve the real persisted source/book and mapping IDs, not fixture aliases.
    fence = lock_issued_pair
    def guarded():
        with db.transaction():
            return current_offer_available(db,decision,now=datetime.now(UTC),
                                           pending_review_fence=fence)
    if protected:
        def guarded_publish(conn, **kwargs):
            return publish_new_bet_decision(conn,pending_review_fence=fence,**kwargs)
        monkeypatch.setattr(integration,"publish_new_bet_decision",guarded_publish)
        for slug in ("bet365","pinnacle+30"):
            db.execute("""INSERT INTO pending_book_scope_prototype
                (bookmaker,generation,state) VALUES (%s,1,'IDLE')""",(slug,))
            db.execute("""INSERT INTO pending_market_gate_prototype
                (match_id,bookmaker,generation,state,evidence_ref)
                VALUES (%s,%s,1,'VERIFIED','synthetic-control')""",(mid,slug))
    run=_seed_trace_run(db,cutoff,[(mid,2,"0.72",2,"0.70")],configs)
    _seed_trace_manager(db,run,mid,cutoff,status="CONSENSUS",side=2,prob="0.71")
    evaluate_and_persist_market_slate(db,prediction_run_id=run,
        market_policy_version_id=policy.market_policy_version_id,decision_as_of=cutoff,
        market_execution_now=datetime.now(UTC),sharp_reference=SHARP)
    # The public Market entrypoint applies real Veto and publication. A
    # fresh synthetic fixture is necessary; never bypass the kill-only guard.
    decision_row=db.execute("SELECT decision_id,decision_status::text,reason_code::text FROM decisions WHERE prediction_run_id=%s",(run,)).fetchone()
    veto=db.execute("SELECT vetoed,triggered_codes FROM decision_veto_audits WHERE decision_id=%s",(decision_row[0],)).fetchone()
    assert veto is not None
    assert decision_row[1]=="BET", (decision_row[2],veto)
    assert veto==(False,[])
    issued=db.execute("SELECT decision_id,published_at FROM decisions WHERE prediction_run_id=%s",(run,)).fetchone()
    assert issued[1] is not None
    # Repeating the publication boundary is an immutable no-op.
    assert publish_new_bet_decision(db,decision_id=issued[0],published_at=datetime.now(UTC))==issued[1]
    # Use exact issued row and its current read model, not an injected UI flag.
    day=start.date()
    decision=get_issued_market_decisions(db,day,current_at=datetime.now(UTC))[mid]
    assert current_offer_available(db,decision,now=datetime.now(UTC))
    if protected:
        assert guarded()
        params=dict(decision_id=issued[0],match_id=mid,
            offered_identity=("OFFERED","BET365"),reference_identity=("SHARP","PINNACLE"),
            cutoff=datetime.now(UTC))
        assert resolve_issued_pair(db,**params)==("bet365","pinnacle+30")
        assert resolve_issued_pair(db,**{**params,"offered_identity":("OFFERED","1XBET")}) is None
        assert resolve_issued_pair(db,**{**params,"match_id":mid+1000000}) is None
        assert resolve_issued_pair(db,**{**params,"cutoff":first_receipt-timedelta(seconds=1)}) is None
    if protected:
        from fastapi.testclient import TestClient
        from sports_edge_tennis.dashboard import app as dashboard, basic_access
        from sports_edge_tennis.dashboard.read_model import RunState, load_run_matches
        model_state=RunState(kind="POPULATED",run_date=day,as_of=cutoff,
            prediction_run_id=run,run_status="COMPLETED",matches=load_run_matches(db,run))
        monkeypatch.setattr(dashboard,"DEMO_MODE",False)
        monkeypatch.setattr(basic_access,"_is_railway",lambda:False)
        monkeypatch.setattr(dashboard.app.state,"isolated_pending_review_books",
                           ("bet365","pinnacle+30"),raising=False)
        monkeypatch.setattr(dashboard,"_connect",lambda:psycopg.connect(postgres_dsn,autocommit=True))
        monkeypatch.setattr(dashboard,"_load_state",lambda *a:model_state)
        monkeypatch.setattr(dashboard,"_load_upcoming",lambda:[])
        monkeypatch.setattr(dashboard,"_load_live_health",lambda:None)
        monkeypatch.setattr(dashboard,"_load_guide_odds",lambda *a:{})
        monkeypatch.setattr(dashboard,"_load_issued_model_pick_results",lambda *a:{})
        monkeypatch.setattr(dashboard,"_load_aligned_day_summary",lambda *a:None)
        client=TestClient(dashboard.app)
        def check_routes(available):
            params={"date":day.isoformat()}
            today=client.get("/api/dashboard/today",params=params)
            assert today.status_code==200, today.text
            pick=today.json()["picks"][0]
            assert pick["is_actionable_bet"] is available
            assert Decimal(pick["issued_price"])==Decimal("1.90")
            assert pick["issued_at"]==issued[1].isoformat()
            value=client.get("/api/dashboard/value",params=params)
            assert value.status_code==200, value.text
            assert bool(value.json()["value_bets"]) is available
            historical=value.json()["issued_history"][0]
            if not available:
                assert pick["offered_price"] is None and pick["stake"] is None
                assert historical["offered_price"] is None and historical["stake"] is None
        check_routes(True)
        # The actual HTML templates must also suppress withdrawn action fields.
        monkeypatch.setattr(dashboard,"_latest_activity",lambda:None)
        def check_html(available):
            params={"date":day.isoformat()}
            today=client.get("/today",params=params)
            value=client.get("/value",params=params)
            assert today.status_code==value.status_code==200
            assert "no-store" in today.headers["cache-control"]
            assert "Original issued price" in today.text
            if available:
                assert "Offered odds" in value.text
                assert 'metric-label">Stake' in value.text
            else:
                assert "Historical only, no current offer" in today.text
                assert 'metric-label">Offered odds' not in value.text
                assert 'metric-label">Stake' not in value.text
        check_html(True)
        # Attempt an actual competing acquisition while the API payload is
        # being serialized. Separate database connection; real scope lock.
        original_payload=dashboard._pick_payload
        attempted=[]
        def concurrent_payload(pick):
            if not attempted:
                with psycopg.connect(postgres_dsn,autocommit=True) as competing:
                    competing.execute("SET lock_timeout='200ms'")
                    with pytest.raises(psycopg.errors.LockNotAvailable):
                        begin_broad_many(competing,[withdrawn])
                attempted.append(withdrawn)
            return original_payload(pick)
        with monkeypatch.context() as patch:
            patch.setattr(dashboard,"_pick_payload",concurrent_payload)
            check_routes(True)
        assert attempted==[withdrawn]
        assert db.execute("""SELECT state FROM pending_book_scope_prototype
            WHERE bookmaker=%s""",(withdrawn,)).fetchone()==("IDLE",)
    negative=deepcopy(payload)
    book=negative["bookmakerOdds"][withdrawn]
    book["suspended"]=True
    book["bookmakerIsActive"]=False
    book["markets"]={}
    negative["bookmakerOdds"]={withdrawn:book}
    with psycopg.connect(postgres_dsn,autocommit=True) as writer:
        if protected:
            begin_broad_many(writer,[withdrawn])
            assert not guarded()
            check_routes(False)
            check_html(False)
            # At this point the raw odds are unchanged. The actual market
            # transaction must still refuse a new publication and roll back.
            second_cutoff=datetime.now(UTC)
            second_run=_seed_trace_run(db,second_cutoff,[(mid,2,"0.72",2,"0.70")],configs)
            _seed_trace_manager(db,second_run,mid,second_cutoff,status="CONSENSUS",side=2,prob="0.71")
            with pytest.raises(PublicationError,match="pending review market pair unavailable"):
                evaluate_and_persist_market_slate(db,prediction_run_id=second_run,
                    market_policy_version_id=policy.market_policy_version_id,decision_as_of=second_cutoff,
                    market_execution_now=datetime.now(UTC),sharp_reference=SHARP)
            assert db.execute("SELECT count(*) FROM decisions WHERE prediction_run_id=%s",(second_run,)).fetchone()[0]==0
            assert db.execute("SELECT count(*) FROM predictions WHERE prediction_run_id=%s",(second_run,)).fetchone()[0]>0
        if protected:
            # Simulate interrupted ingestion: commit the pending barrier, then
            # roll back the actual writer transaction and close that session.
            # This is not a process-kill test; that remains a separate gate.
            class InterruptedWrite(Exception):
                pass
            with pytest.raises(InterruptedWrite):
                with writer.transaction():
                    assert ingest(writer,[negative],"interrupted-negative").normalized_quotes==0
                    check_routes(False)
                    raise InterruptedWrite()
            assert current_offer_available(db,decision,now=datetime.now(UTC))
            assert not guarded()
            check_routes(False)
            check_html(False)
            # Kill a real isolated writer process with its negative observation
            # still uncommitted. Keep the prior durable broad hold intact.
            import json, os, subprocess, sys, time
            ready=tmp_path/"writer-uncommitted"
            data=tmp_path/"synthetic-input.json"
            data.write_text(json.dumps({"discovery":discovery,"negative":negative,"mid":mid}))
            code="""import json, os, time
from datetime import UTC, datetime
from pathlib import Path
import psycopg
from sports_edge_tennis.live.oddspapi import merge_oddspapi_odds_books
from sports_edge_tennis.live.oddspapi_odds import ingest_oddspapi_tennis_odds
d=json.loads(Path(os.environ["TRACE_INPUT"]).read_text())
with psycopg.connect(os.environ["TRACE_TEST_DSN"],autocommit=True) as c:
    with c.transaction():
        out=ingest_oddspapi_tennis_odds(c,
            payload_rows=merge_oddspapi_odds_books([d["discovery"]],[d["negative"]]),
            received_at=datetime.now(UTC),candidate_match_ids=(d["mid"],),
            response_id="killed-negative")
        assert out.normalized_quotes==0
        Path(os.environ["TRACE_READY"]).write_text("uncommitted")
        time.sleep(60)
"""
            env={**os.environ,"TRACE_INPUT":str(data),"TRACE_READY":str(ready),
                 "TRACE_TEST_DSN":postgres_dsn}
            child=subprocess.Popen([sys.executable,"-c",code],env=env,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                deadline=time.monotonic()+15
                while not ready.exists() and child.poll() is None and time.monotonic()<deadline:
                    time.sleep(.025)
                assert ready.exists(), "isolated real writer did not reach uncommitted observation"
                assert current_offer_available(db,decision,now=datetime.now(UTC))
                check_routes(False)
                check_html(False)
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=10)
            assert child.returncode!=0
            assert current_offer_available(db,decision,now=datetime.now(UTC))
            check_routes(False)
            check_html(False)
            with psycopg.connect(postgres_dsn,autocommit=True) as restarted:
                assert restarted.execute("""SELECT state FROM pending_book_scope_prototype
                    WHERE bookmaker=%s""",(withdrawn,)).fetchone()==("PENDING",)
                with restarted.transaction():
                    assert not current_offer_available(restarted,decision,now=datetime.now(UTC),
                        pending_review_fence=fence)
        with writer.transaction():
            result=ingest(writer,[negative],"negative")
            assert result.normalized_quotes==0
            # MVCC cannot see uncommitted raw rows. This is a known failure
            # of the current acceptance requirement, not a passing safety test.
            assert current_offer_available(db,decision,now=datetime.now(UTC)), "unfenced control changed"
            if protected:
                assert not guarded()
                check_routes(False)
        assert not current_offer_available(db,decision,now=datetime.now(UTC))
        if protected:
            assert not guarded()
    state=load_match_winner_odds(db,match_id=mid,decision_as_of=datetime.now(UTC))
    target="BET365" if withdrawn=="bet365" else "PINNACLE"
    target_quotes=[q for q in state if q.bookmaker_code==target]
    other_quotes=[q for q in state if q.bookmaker_code!=target]
    assert len(target_quotes)==len(other_quotes)==2
    assert all(q.market_status=="SUSPENDED" for q in target_quotes)
    assert all(q.market_status=="OPEN" for q in other_quotes)
    # Replaying an exact duplicate must not create another quote.
    duplicate=ingest(db,[payload],"initial",first_receipt)
    assert duplicate.normalized_quotes==4
    assert db.execute("SELECT count(*) FROM odds_snapshots WHERE match_id=%s",(mid,)).fetchone()[0]==4
    delayed=deepcopy(payload)
    delayed["bookmakerOdds"]={withdrawn:delayed["bookmakerOdds"][withdrawn]}
    assert ingest(db,[delayed],"delayed-open").normalized_quotes==2
    assert not current_offer_available(db,decision,now=datetime.now(UTC))
    # Same prices and a later response ID are NOT proof of a genuine reopen.
    # Even a later-looking outcome change timestamp remains unverified here.
    newer=deepcopy(delayed)
    for outcome in newer["bookmakerOdds"][withdrawn]["markets"]["121"]["outcomes"].values():
        outcome["players"]["0"]["changedAt"]=datetime.now(UTC).isoformat()
    assert ingest(db,[newer],"same-price-unverified-reopen").normalized_quotes==2
    assert not current_offer_available(db,decision,now=datetime.now(UTC))
    assert db.execute("SELECT published_at FROM decisions WHERE decision_id=%s",(issued[0],)).fetchone()[0]==issued[1]
