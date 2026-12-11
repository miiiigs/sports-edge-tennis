"""Real three-book merge/ingestion, Market/Veto, publication and actual dashboard routes.

Synthetic isolated PostgreSQL only. No supplier, production database, browser
recording or approval to reopen. Synthetic VERIFIED seed is not supplier proof.
"""
from copy import deepcopy
from pathlib import Path
from datetime import UTC,datetime,timedelta
from decimal import Decimal as D
import json
import os
import subprocess
import sys
import time

import psycopg
import pytest
from fastapi.testclient import TestClient
from sports_edge_tennis.agents.contracts import AGENT_PROBABILITY_REPRESENTATIONS
from sports_edge_tennis.live.oddspapi import ODDSPAPI_PLAN_BOOKMAKERS,merge_oddspapi_odds_books
from sports_edge_tennis.live.oddspapi_odds import ingest_oddspapi_tennis_odds
from sports_edge_tennis.live.pending_acquisition_review import begin_broad_many,lock_issued_pair
from sports_edge_tennis.market import ensure_market_policy_version_v1,evaluate_and_persist_market_slate
from sports_edge_tennis.market.persistence import load_match_winner_odds
from sports_edge_tennis.publication import PublicationError,publish_new_bet_decision
from sports_edge_tennis.veto import integration
from sports_edge_tennis.dashboard import app as dashboard,basic_access
from sports_edge_tennis.dashboard.read_model import RunState,load_run_matches,get_current_offer_review
from test_api_tennis_oddspapi_pairing import _canonical_match
from test_dashboard_issued_picks_postgres import _seed_configs,SHARP,A1,A2,A3,_fv
from test_oddspapi_tennis_provider import _event


@pytest.fixture(autouse=True)
def _publication_enabled_for_isolated_tests(db):
    """Publication is fail-closed; authorise this isolated end-to-end test."""
    from sports_edge_tennis.publication_control import enable_publication

    enable_publication(
        db,
        actor="test-harness",
        reason="isolated end-to-end writer acceptance",
        created_at=datetime(2000, 1, 1, tzinfo=UTC),
    )


def _seed_trace_run(conn, as_of, targets, configs):
    """targets: list of (match_id, a1_side, a1_prob, a2_side, a2_prob); A3 abstains."""
    run_id = _fv(conn, "INSERT INTO prediction_runs (run_status, as_of, started_at, prediction_contract_version) VALUES ('RUNNING',%s,%s,'predictive_agent_result_v1') RETURNING prediction_run_id", (as_of, as_of))
    with conn.transaction():
        conn.execute("SET CONSTRAINTS fk_predictions_prediction_run_finalization DEFERRED")
        for mid, a1s, a1p, a2s, a2p in targets:
            conn.execute("INSERT INTO prediction_run_targets (prediction_run_id, match_id) VALUES (%s,%s)", (run_id, mid))
            for code, side, prob in ((A1, a1s, a1p), (A2, a2s, a2p)):
                cfg = configs[code]
                conn.execute(
                    """
                    INSERT INTO predictions (match_id, prediction_run_id, agent_config_version_id, agent_code,
                        prediction_status, selection_side, win_probability, probability_representation,
                        model_version, feature_version, as_of, prediction_locked_at, created_at)
                    VALUES (%s,%s,%s,%s,'PREDICTED',%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (mid, run_id, cfg["id"], code, side, D(prob), AGENT_PROBABILITY_REPRESENTATIONS[code], cfg["model"], cfg["feature"], as_of, as_of, as_of),
                )
            cfg = configs[A3]
            conn.execute(
                """
                INSERT INTO predictions (match_id, prediction_run_id, agent_config_version_id, agent_code,
                    prediction_status, selection_side, win_probability, probability_representation,
                    model_version, feature_version, as_of, prediction_locked_at, created_at)
                VALUES (%s,%s,%s,%s,'ABSTAINED',NULL,NULL,NULL,%s,%s,%s,%s,%s)
                """,
                (mid, run_id, cfg["id"], A3, cfg["model"], cfg["feature"], as_of, as_of, as_of),
            )
        conn.execute("UPDATE prediction_runs SET run_status='COMPLETED', prediction_finalized_at=%s, ended_at=%s WHERE prediction_run_id=%s", (as_of, as_of, run_id))
    return run_id


def _seed_trace_manager(conn, run_id, match_id, as_of, *, status, side=None, prob=None, reason="NONE", spread="0.02"):
    policy_id = _fv(conn, "SELECT manager_policy_version_id FROM manager_policy_versions ORDER BY manager_policy_version_id LIMIT 1")
    conn.execute(
        """
        INSERT INTO manager_consensus_results (prediction_run_id, match_id, manager_policy_version_id,
            manager_status, selected_side, consensus_probability, active_agent_count,
            abstaining_agent_count, probability_spread, reason_code, as_of, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,2,1,%s,%s,%s,%s)
        """,
        (run_id, match_id, policy_id, status, side, D(prob) if prob else None, D(spread), reason, as_of, as_of),
    )





@pytest.fixture
def review_tables(db):
    sql=Path(__file__).resolve().parents[1]/"ops/validation/proposals/pending_market_gate.sql"
    db.execute(sql.read_text(encoding="utf-8"))
    try:
        yield
    finally:
        db.execute("DELETE FROM oddspapi_request_ledger WHERE correlation_id=%s",("synthetic-combined-writer-routes",))
        db.execute("DROP TABLE pending_market_gate_prototype")
        db.execute("DROP TABLE pending_book_scope_prototype")


@pytest.fixture
def integrated_browser():
    """Explicit CI lane: Chromium consumes the actual FastAPI route bodies.

    The browser's network is intercepted into TestClient: no outside HTTP,
    production endpoint, or substitute rendered HTML. Ordinary PG CI does
    not require Playwright; the dedicated browser lane must run this fixture.
    """
    if os.getenv("RUN_INTEGRATED_BROWSER")!="1":
        yield None
        return
    from playwright.sync_api import sync_playwright,expect
    from urllib.parse import urlparse
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch()
        context=browser.new_context(service_workers="block")
        class ReviewBrowser:
            def __init__(self):
                self.client=None
                self.url=None
                self.fail_next=False
                self.page=context.new_page()
                context.route("**/*",self.dispatch)
            def dispatch(self,route):
                u=urlparse(route.request.url)
                if u.hostname!="acceptance.invalid":
                    route.abort()
                    return
                if self.fail_next and u.path=="/value":
                    self.fail_next=False
                    route.abort("failed")
                    return
                response=self.client.get(u.path+("?"+u.query if u.query else ""))
                headers={k:v for k,v in response.headers.items()
                         if k.lower() not in ("content-length","content-encoding","transfer-encoding")}
                route.fulfill(status=response.status_code,headers=headers,body=response.content)
            def initial(self,client,day):
                self.client=client
                self.url="http://acceptance.invalid/value?date="+day.isoformat()
                self.page.goto(self.url,wait_until="load")
                expect(self.page.get_by_text("Offered odds",exact=True)).to_be_visible(timeout=5000)
                expect(self.page.get_by_text("Stake",exact=True)).to_be_visible(timeout=5000)
                # Browser offline event hides the actual route body.
                context.set_offline(True)
                self.page.evaluate("window.dispatchEvent(new Event('offline'))")
                expect(self.page.locator("#main")).to_be_hidden()
                assert self.page.locator("#main").get_attribute("inert") is not None
                context.set_offline(False)
                self.page.goto(self.url,wait_until="load")
                expect(self.page.get_by_text("Offered odds",exact=True)).to_be_visible(timeout=5000)
                # Failed online reload must conceal old actionable content.
                self.fail_next=True
                assert self.page.evaluate("""() => {
                    const main=document.getElementById('main');
                    window.dispatchEvent(new Event('focus'));
                    return main.hidden && main.hasAttribute('inert');
                }""")
                expect(self.page.get_by_text("Offered odds",exact=True)).to_be_hidden(timeout=5000)
                self.page.goto(self.url,wait_until="load")
                expect(self.page.get_by_text("Offered odds",exact=True)).to_be_visible(timeout=5000)
            def held(self):
                # The same browser tab was left open before acquisition.
                assert self.page.evaluate("""() => {
                    const main=document.getElementById('main');
                    window.dispatchEvent(new Event('focus'));
                    return main.hidden && main.hasAttribute('inert');
                }""")
                expect(self.page.get_by_text("Previously issued selections — historical only")).to_be_visible(timeout=5000)
                expect(self.page.get_by_text("Original issued price (historical):",exact=False)).to_be_visible()
                expect(self.page.get_by_text("Offered odds",exact=True)).to_have_count(0)
                expect(self.page.get_by_text("Stake",exact=True)).to_have_count(0)
                # Fresh visit, ordinary refresh and Back navigation use actual routes.
                self.page.reload(wait_until="load")
                expect(self.page.get_by_text("Previously issued selections — historical only")).to_be_visible(timeout=5000)
                self.page.goto(self.url.replace("/value?","/today?"),wait_until="load")
                expect(self.page.get_by_text("Original issued price (historical):",exact=False)).to_be_visible(timeout=5000)
                self.page.go_back(wait_until="load")
                expect(self.page.get_by_text("Previously issued selections — historical only")).to_be_visible(timeout=5000)
                expect(self.page.get_by_text("Offered odds",exact=True)).to_have_count(0)
                fresh=context.new_page()
                try:
                    fresh.goto(self.url,wait_until="load")
                    expect(fresh.get_by_text("Previously issued selections — historical only")).to_be_visible(timeout=5000)
                    expect(fresh.get_by_text("Stake",exact=True)).to_have_count(0)
                finally:
                    fresh.close()
        try:
            yield ReviewBrowser()
        finally:
            context.close()
            browser.close()


@pytest.fixture
def acquisition_owner(postgres_dsn):
    with psycopg.connect(postgres_dsn,autocommit=True) as conn:
        yield conn


@pytest.mark.parametrize("withdrawn",["bet365","pinnacle+30","schedule_revision"])
def test_combined_real_writer_and_customer_routes(db,postgres_dsn,review_tables,monkeypatch,tmp_path,withdrawn,integrated_browser,acquisition_owner):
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
    def ingest(conn,rows,response,received=None):
        return ingest_oddspapi_tennis_odds(conn,payload_rows=merge_oddspapi_odds_books([discovery],rows),
            received_at=received or datetime.now(UTC),candidate_match_ids=(mid,),response_id=response)
    first_receipt=datetime.now(UTC)
    # Both mapping rows must predate their individual receipts. Use the
    # earlier observed timestamp from the mapping registry as a bound.
    earliest=db.execute("SELECT max(created_at) FROM provider_bookmaker_mappings WHERE provider_code='ODDSPAPI'").fetchone()[0]
    # Local clock separation without fabricating a receipt before registry creation.
    if first_receipt-earliest<timedelta(milliseconds=10):
        time.sleep(.02)
        first_receipt=datetime.now(UTC)
    # Per-request receipt metadata: intentionally distinct clocks, retained by
    # the current three-book merge and actual normalization writer.
    board=[]
    clocks={"pinnacle+30":first_receipt-timedelta(milliseconds=5),"bet365":first_receipt}
    for slug in ("pinnacle+30","bet365"):
        row=deepcopy(payload)
        row["bookmakerOdds"]={slug:row["bookmakerOdds"][slug]}
        row["_brazzy365_request_receipts"]={slug:clocks[slug].isoformat()}
        board.append(row)
    first=ingest(db,board,"combined-initial",first_receipt)
    assert first.exact_events==1 and first.normalized_quotes==4,first
    raw=db.execute("""SELECT payload_json,received_at FROM raw_odds_observations
        WHERE provider_code='ODDSPAPI'""").fetchall()
    observed={slug:receipt for p,receipt in raw for slug in p.get("bookmakerOdds",{})}
    assert observed==clocks
    for slug in ODDSPAPI_PLAN_BOOKMAKERS:
        db.execute("""INSERT INTO pending_book_scope_prototype
            (bookmaker,generation,state) VALUES (%s,1,'IDLE')""",(slug,))
        if slug in clocks:
            db.execute("""INSERT INTO pending_market_gate_prototype
                (match_id,bookmaker,generation,state,evidence_ref)
                VALUES (%s,%s,1,'VERIFIED','synthetic-control')""",(mid,slug))
    def guarded_publish(conn,**kwargs):
        return publish_new_bet_decision(conn,pending_review_fence=lock_issued_pair,**kwargs)
    monkeypatch.setattr(integration,"publish_new_bet_decision",guarded_publish)
    cutoff=datetime.now(UTC)
    run=_seed_trace_run(db,cutoff,[(mid,2,"0.72",2,"0.70")],configs)
    _seed_trace_manager(db,run,mid,cutoff,status="CONSENSUS",side=2,prob="0.71")
    evaluate_and_persist_market_slate(db,prediction_run_id=run,
        market_policy_version_id=policy.market_policy_version_id,decision_as_of=cutoff,
        market_execution_now=datetime.now(UTC),sharp_reference=SHARP)
    issued=db.execute("""SELECT decision_id,published_at,decision_status::text,reason_code::text
        FROM decisions WHERE prediction_run_id=%s""",(run,)).fetchone()
    veto=db.execute("SELECT vetoed,triggered_codes FROM decision_veto_audits WHERE decision_id=%s",(issued[0],)).fetchone()
    assert issued and issued[1] is not None and issued[2]=="BET",(issued,veto)
    assert veto==(False,[])
    assert publish_new_bet_decision(db,decision_id=issued[0],published_at=datetime.now(UTC))==issued[1]
    day=start.date()
    with db.transaction():
        decision=get_current_offer_review(db,day,current_at=datetime.now(UTC),
            pending_review_fence=lock_issued_pair)[mid]
        assert decision.current_offer_available is True,decision
        assert decision.current_offer_deadline<=clocks["pinnacle+30"]+timedelta(minutes=15)
    model_state=RunState("POPULATED",day,cutoff,run,"COMPLETED",load_run_matches(db,run))
    monkeypatch.setattr(dashboard,"DEMO_MODE",False)
    monkeypatch.setattr(basic_access,"_is_railway",lambda:False)
    monkeypatch.setattr(dashboard.app.state,"isolated_pending_review_books",ODDSPAPI_PLAN_BOOKMAKERS,raising=False)
    monkeypatch.setattr(dashboard,"_connect",lambda:psycopg.connect(postgres_dsn,autocommit=True))
    monkeypatch.setattr(dashboard,"_load_state",lambda *a:model_state)
    monkeypatch.setattr(dashboard,"_load_upcoming",lambda:[])
    monkeypatch.setattr(dashboard,"_load_live_health",lambda:None)
    monkeypatch.setattr(dashboard,"_latest_activity",lambda:None)
    client=TestClient(dashboard.app)
    def check_routes(available):
        for path in ("/api/dashboard/today","/api/dashboard/value","/today","/value"):
            response=client.get(path,params={"date":day.isoformat()})
            assert response.status_code==200,(path,response.text[:600])
            assert "no-store" in response.headers["cache-control"]
            if path.startswith("/api"):
                body=response.json()
                if "value_bets" in body:
                    assert bool(body["value_bets"]) is available
                    assert bool(body["issued_history"]) is (not available)
                else:
                    assert body["pick_counts"]["value_bets"]==int(available)
                pick=(body["picks"] if "picks" in body else body["value_bets"] if available else body["issued_history"])[0]
                assert pick["is_actionable_bet"] is available
                assert D(pick["issued_price"])==D("1.90")
                assert pick["issued_at"]==issued[1].isoformat()
                assert (pick["offered_price"] is not None) is available
                if not available:
                    assert pick["stake"] is None
            else:
                assert "Original issued price (historical)" in response.text
                assert "offer-freshness.js" in response.text
                if not available:
                    assert "No verified current price or stake" in response.text
                    assert 'metric-label">Offered odds' not in response.text
                    assert 'metric-label">Stake' not in response.text
    check_routes(True)
    if integrated_browser is not None:
        integrated_browser.initial(client,day)
    if withdrawn == "schedule_revision":
        # Change only canonical fixture versions, not odds or pending state.
        # An unchanged revision is harmless; a material revision is permanent
        # for this issued binding, even if the fixture is later restored.
        def append_schedule(new_start):
            observed = datetime.now(UTC)
            db.execute("""INSERT INTO match_versions (
                match_id,player_1_id,player_2_id,match_start_at,tour_scope,
                competition_tier,surface,round_code,best_of_sets,qualifying_flag,
                match_status,source_observed_at,as_of,ingested_at)
                SELECT match_id,player_1_id,player_2_id,%s,tour_scope,
                    competition_tier,surface,round_code,best_of_sets,qualifying_flag,
                    match_status,%s,%s,%s FROM match_versions WHERE match_id=%s
                ORDER BY as_of DESC,match_version_id DESC LIMIT 1""",
                # Pin ingested_at to the recorded observation clock. The default
                # CURRENT_TIMESTAMP is the database server transaction clock and
                # can sit microseconds behind the Python host clock, which made
                # this append-only historical version intermittently violate
                # ``ingested_at >= source_observed_at`` on a shared test machine.
                (new_start,observed,observed,observed,mid))
        append_schedule(start)
        check_routes(True)
        append_schedule(start+timedelta(minutes=30))
        check_routes(False)
        if integrated_browser is not None:
            integrated_browser.held()
        append_schedule(start)
        check_routes(False)
        assert db.execute("SELECT published_at FROM decisions WHERE decision_id=%s",
                          (issued[0],)).fetchone()[0] == issued[1]
        assert db.execute("SELECT count(*) FROM pending_book_scope_prototype WHERE state='PENDING'").fetchone()[0]==0
        return
    original_payload=dashboard._pick_payload
    attempted=[]
    def competing_payload(pick):
        if not attempted:
            with psycopg.connect(postgres_dsn,autocommit=True) as competitor:
                competitor.execute("SET lock_timeout='200ms'")
                with pytest.raises(psycopg.errors.LockNotAvailable):
                    begin_broad_many(competitor,[withdrawn])
            attempted.append(withdrawn)
        return original_payload(pick)
    with monkeypatch.context() as patch:
        patch.setattr(dashboard,"_pick_payload",competing_payload)
        check_routes(True)
    assert attempted==[withdrawn]

    negative=deepcopy(payload)
    b=negative["bookmakerOdds"][withdrawn]
    b.update(suspended=True,bookmakerIsActive=False,markets={})
    negative["bookmakerOdds"]={withdrawn:b}
    # Exercise the actual ledger and transport entrypoints before the
    # negative observation exists. Only the HTTP response is synthetic.
    from types import SimpleNamespace
    from sports_edge_tennis.live import oddspapi
    from sports_edge_tennis.live.oddspapi_ledger import OddspapiLedgerBinding,OddspapiLedgerConfig
    from sports_edge_tennis.live.pending_acquisition_review import ReviewPendingAcquisition
    physical=[]
    with psycopg.connect(postgres_dsn,autocommit=True) as writer:
        review=ReviewPendingAcquisition(acquisition_owner,ODDSPAPI_PLAN_BOOKMAKERS)
        def fake_get(url,*,params,timeout):
            check_routes(False)
            assert len(review.tokens)==3
            assert db.execute("SELECT count(*) FROM pending_book_scope_prototype WHERE state='PENDING'").fetchone()[0]==3
            physical.append((url.rsplit("/",1)[-1],params.get("bookmaker")))
            if url.endswith("/fixtures"):
                return SimpleNamespace(status_code=200,json=lambda:[discovery])
            return SimpleNamespace(status_code=200,json=lambda:[negative] if params.get("bookmaker")==withdrawn else [])
        def binding(purpose):
            return OddspapiLedgerBinding(conn=writer,config=OddspapiLedgerConfig(),
                before_attempt=review.before_attempt,request_purpose=purpose,classification="DIAGNOSTIC",
                correlation_id="synthetic-combined-writer-routes")
        with monkeypatch.context() as patch:
            patch.setattr(oddspapi.requests,"get",fake_get)
            patch.setattr(oddspapi.time,"sleep",lambda _:None)
            now=datetime.now(UTC)
            _,discovered=oddspapi.fetch_oddspapi_tennis_fixtures("synthetic",from_at=now,
                to_at=now+timedelta(days=1),ledger=binding("DISCOVERY"))
            _,board_rows,attempts=oddspapi.fetch_oddspapi_tennis_odds_for_books("synthetic",
                tournament_ids=(303,),bookmakers=ODDSPAPI_PLAN_BOOKMAKERS,ledger=binding("QUALIFICATION"))
        assert len(physical)==4 and attempts==3 and len(discovered)==len(board_rows)==1
        assert db.execute("SELECT count(*) FROM oddspapi_request_ledger WHERE correlation_id=%s",
            ("synthetic-combined-writer-routes",)).fetchone()[0]==4
        negative=board_rows[0]
    check_routes(False)
    if integrated_browser is not None:
        integrated_browser.held()
    # A second real evaluation must not publish while acquisition is pending.
    later=datetime.now(UTC)
    run2=_seed_trace_run(db,later,[(mid,2,"0.72",2,"0.70")],configs)
    _seed_trace_manager(db,run2,mid,later,status="CONSENSUS",side=2,prob="0.71")
    with pytest.raises(PublicationError,match="pending review market pair unavailable"):
        evaluate_and_persist_market_slate(db,prediction_run_id=run2,
            market_policy_version_id=policy.market_policy_version_id,decision_as_of=later,
            market_execution_now=datetime.now(UTC),sharp_reference=SHARP)
    assert db.execute("SELECT count(*) FROM decisions WHERE prediction_run_id=%s",(run2,)).fetchone()[0]==0
    assert db.execute("SELECT count(*) FROM predictions WHERE prediction_run_id=%s",(run2,)).fetchone()[0]>0

    ready=tmp_path/"uncommitted"
    data=tmp_path/"input.json"
    data.write_text(json.dumps({"discovery":discovery,"negative":negative,"mid":mid}))
    code="""import json,os,time
from pathlib import Path
from datetime import UTC,datetime
import psycopg
from sports_edge_tennis.live.oddspapi import merge_oddspapi_odds_books
from sports_edge_tennis.live.oddspapi_odds import ingest_oddspapi_tennis_odds
d=json.loads(Path(os.environ["TRACE_INPUT"]).read_text())
with psycopg.connect(os.environ["TRACE_DSN"],autocommit=True) as c:
    with c.transaction():
        result=ingest_oddspapi_tennis_odds(c,payload_rows=merge_oddspapi_odds_books([d["discovery"]],[d["negative"]]),
            received_at=datetime.now(UTC),candidate_match_ids=(d["mid"],),response_id="combined-killed")
        assert result.normalized_quotes==0
        Path(os.environ["TRACE_READY"]).write_text("uncommitted")
        time.sleep(60)
"""
    child=subprocess.Popen([sys.executable,"-c",code],env={**os.environ,"TRACE_INPUT":str(data),
        "TRACE_DSN":postgres_dsn,"TRACE_READY":str(ready)},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        deadline=time.monotonic()+15
        while not ready.exists() and child.poll() is None and time.monotonic()<deadline:
            time.sleep(.025)
        assert ready.exists(),"real writer did not reach uncommitted state"
        check_routes(False)
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)
    assert child.returncode!=0
    check_routes(False)
    with psycopg.connect(postgres_dsn,autocommit=True) as restarted:
        assert restarted.execute("SELECT state FROM pending_book_scope_prototype WHERE bookmaker=%s",(withdrawn,)).fetchone()==("PENDING",)
    # The joined HTTP owner remains alive after the interrupted writer has
    # been killed and joined. Persist the response through its exact token.
    merged=merge_oddspapi_odds_books([discovery],[negative])
    from sports_edge_tennis.live.pending_acquisition_review import PendingScopeBusy
    with pytest.raises(PendingScopeBusy,match="unowned bookmaker"):
        review.persist_held_observations(payload_rows=[{"bookmakerOdds":{"unknown":{}}}],
            received_at=datetime.now(UTC),candidate_match_ids=(mid,),response_id="unowned")
    result=review.persist_held_observations(payload_rows=merged,
        received_at=datetime.now(UTC),candidate_match_ids=(mid,),response_id="combined-negative")
    assert result.normalized_quotes==0
    check_routes(False)
    quotes=load_match_winner_odds(db,match_id=mid,decision_as_of=datetime.now(UTC))
    target="BET365" if withdrawn=="bet365" else "PINNACLE"
    assert len(quotes)==4
    assert all(q.market_status==("SUSPENDED" if q.bookmaker_code==target else "OPEN") for q in quotes)
    assert ingest(db,board,"combined-initial",first_receipt).normalized_quotes==4
    delayed=deepcopy(payload)
    delayed["bookmakerOdds"]={withdrawn:delayed["bookmakerOdds"][withdrawn]}
    assert ingest(db,[delayed],"combined-delayed").normalized_quotes==2
    check_routes(False)
    # Terminal disposition is not a positive completion. A later cycle can
    # start, but the old owner cannot persist a delayed response.
    disposition=review.close_as_held(transport_joined=True,evidence_ref="synthetic-joined-negative")
    assert disposition["reopened_markets"]==0
    check_routes(False)
    next_review=ReviewPendingAcquisition(acquisition_owner,ODDSPAPI_PLAN_BOOKMAKERS)
    next_review.before_attempt()
    assert next_review.tokens=={book:g+1 for book,g in review.tokens.items()}
    with pytest.raises(PendingScopeBusy,match="no active review ownership"):
        review.persist_held_observations(payload_rows=merged,received_at=datetime.now(UTC),
            candidate_match_ids=(mid,),response_id="stale-owner")
    check_routes(False)
    assert db.execute("SELECT published_at FROM decisions WHERE decision_id=%s",(issued[0],)).fetchone()[0]==issued[1]
