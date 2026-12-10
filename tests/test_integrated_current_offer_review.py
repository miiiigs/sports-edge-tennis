"""Integrated three-book review regressions; synthetic rows, no live service."""
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from sports_edge_tennis.dashboard import current_offer as guard, read_model
from sports_edge_tennis.dashboard.market_overlay import MarketDecisionView
from sports_edge_tennis.odds.normalizer import source_snapshot_id
from sports_edge_tennis.odds.providers.oddspapi_tennis import build_oddspapi_tennis_observation
from test_oddspapi_tennis_provider import _event

NOW=datetime(2026,12,5,12,tzinfo=UTC)


class Result:
    def __init__(self, rows):
        self.rows=rows
    def fetchall(self):
        return self.rows
    def fetchone(self):
        return self.rows[0] if self.rows else None


def reference_case():
    payload=_event()
    payload["bookmakerOdds"]["pinnacle+30"]["bookmakerIsActive"]=True
    received=NOW-timedelta(minutes=14)
    obs=build_oddspapi_tennis_observation(event_payload=payload,received_at=received,
        response_id="synthetic:BOOK:pinnacle+30",allowed_bookmakers=("pinnacle+30",))
    snap=source_snapshot_id(observation=obs,market=obs.markets[0])
    refs=[SimpleNamespace(odds_snapshot_id=10+i,selection_type=f"PLAYER_{i}",
         source_snapshot_id=snap,decimal_price=price)
         for i,price in [(1,Decimal("1.8")),(2,Decimal("2.1"))]]
    rows=[(q.odds_snapshot_id,99,deepcopy(obs.payload),obs.provider_event_id,
          obs.provider_observation_key,obs.observation_time,received,"pinnacle+30") for q in refs]
    class Conn:
        def __init__(self):
            self.rows=rows
            self.newest=99
            self.players=[("101",1),("202",2)]
        def execute(self,sql,params):
            if "FROM odds_snapshots o JOIN raw_odds_observations" in sql:
                return Result(self.rows)
            if "FROM raw_odds_observations" in sql:
                assert params[-1]=="pinnacle+30"
                return Result([(self.newest,)] if self.newest is not None else [])
            if "FROM player_source_ids" in sql:
                return Result(self.players)
            raise AssertionError(sql)
    return Conn(),refs,obs


@pytest.mark.parametrize("case",["valid","stale_receipt","newer_raw_only","missing_raw",
    "different_event","split_receipt","wrong_book","suspended","participant_swap",
    "changed_price","missing_participant","unknown_activity"])
def test_reference_receipt_is_independent_and_exact(case):
    conn,refs,obs=reference_case()
    if case=="stale_receipt":
        conn.rows=[(*r[:6],NOW-timedelta(minutes=16),r[7]) for r in conn.rows]
    elif case=="newer_raw_only":
        conn.newest=100
    elif case=="missing_raw":
        conn.newest=None
    elif case=="different_event":
        conn.rows=[(*r[:3],"different",*r[4:]) for r in conn.rows]
    elif case=="split_receipt":
        conn.rows[1]=(conn.rows[1][0],100,*conn.rows[1][2:])
    elif case=="wrong_book":
        conn.rows=[(*r[:7],"bet365") for r in conn.rows]
    elif case=="suspended":
        conn.rows[0][2]["bookmakerOdds"]["pinnacle+30"]["suspended"]=True
    elif case=="participant_swap":
        conn.players=[("101",2),("202",1)]
    elif case=="changed_price":
        refs[0].decimal_price=Decimal("1.9")
    elif case=="missing_participant":
        conn.players=[("101",1)]
    elif case=="unknown_activity":
        conn.rows[0][2]["bookmakerOdds"]["pinnacle+30"].pop("bookmakerIsActive")
    receipt=guard._verified_reference_receipt(conn,refs,event=obs.provider_event_id,
        canonical_ids=(1,2),now=NOW,ttl=15)
    assert receipt==(NOW-timedelta(minutes=14) if case=="valid" else None)


def test_review_reader_requires_transaction_and_explicit_fence():
    conn=SimpleNamespace(info=SimpleNamespace(transaction_status=SimpleNamespace(name="IDLE")))
    with pytest.raises(ValueError,match="active transaction"):
        read_model.get_current_offer_review(conn,NOW.date(),current_at=NOW,pending_review_fence=lambda **k:True)
    conn.info.transaction_status.name="INTRANS"
    with pytest.raises(ValueError,match="explicit pending fence"):
        read_model.get_current_offer_review(conn,NOW.date(),current_at=NOW,pending_review_fence=None)


def test_review_reader_retains_original_issued_fields_when_unavailable(monkeypatch):
    row=(1,"BET","NONE",2,Decimal("1.90"),Decimal("2"),"BET365",Decimal(".12"),
        Decimal("1.60"),Decimal(".01"),NOW-timedelta(minutes=2),20,30,Decimal(".70"),
        "OFFERED","Daniel","Alex")
    class Conn:
        info=SimpleNamespace(transaction_status=SimpleNamespace(name="INTRANS"))
        def execute(self,sql,params):
            assert "d.published_at<=%s" in sql
            assert "d.published_at DESC,d.decision_id DESC" in sql
            return Result([row])
    monkeypatch.setattr(read_model,"completed_day_run_rows",lambda *a:[(30,NOW)])
    fence=lambda *a,**k:False
    def check(conn,decision,*,now,pending_review_fence):
        assert decision.decision_id==20 and decision.issued_player=="Daniel"
        assert pending_review_fence is fence
        return None
    monkeypatch.setattr(guard,"current_offer_deadline",check)
    result=read_model.get_current_offer_review(Conn(),NOW.date(),current_at=NOW,pending_review_fence=fence)[1]
    assert isinstance(result,MarketDecisionView)
    assert result.current_offer_available is False and result.current_offer_deadline is None
    assert result.market_decimal_price==Decimal("1.90") and result.published_at==row[10]


@pytest.mark.parametrize("path",["/today","/value","/api/dashboard/today","/api/dashboard/value"])
@pytest.mark.parametrize("available",[True,False])
def test_actual_review_routes_hold_transaction_and_separate_history(monkeypatch,path,available):
    from contextlib import contextmanager
    from fastapi.testclient import TestClient
    import sports_edge_tennis.dashboard.app as appmod
    from sports_edge_tennis.dashboard import basic_access
    from sports_edge_tennis.dashboard.read_model import MatchView,RunState
    from sports_edge_tennis.live.oddspapi import ODDSPAPI_PLAN_BOOKMAKERS
    from sports_edge_tennis import publication_control

    state={"in_tx":False,"rendered":False,"locks":[]}
    match=MatchView(match_id=1,player_1="Alex",player_2="Daniel",tournament="Synthetic Open",
        competition_tier="ATP_250",scheduled_start=NOW+timedelta(hours=1),
        agents={},manager_status="CONSENSUS",selected_side=1,consensus_probability=Decimal(".65"),
        reason_code="NONE",active_agent_count=2,abstaining_agent_count=1,
        player_1_price=Decimal("2"),player_2_price=Decimal("2"),sharp_source_observed_at=NOW)
    decision=MarketDecisionView(match_id=1,decision_status="BET",reason_code="NONE",selected_side=2,
        market_decimal_price=Decimal("1.90"),sharp_reference_price=Decimal("2"),price_bookmaker_code="BET365",
        edge_pct=Decimal(".12"),min_acceptable_odds=Decimal("1.60"),suggested_stake_fraction=Decimal(".01"),
        published_at=NOW-timedelta(minutes=2),decision_id=20,prediction_run_id=30,
        consensus_probability=Decimal(".70"),price_source_system="OFFERED",issued_player="Daniel",
        issued_opponent="Alex",current_offer_available=available,
        current_offer_deadline=NOW+timedelta(seconds=5) if available else None)
    class Conn:
        @contextmanager
        def transaction(self):
            state["in_tx"]=True
            try:
                yield
                assert state["rendered"]
            finally:
                state["in_tx"]=False
        def execute(self,sql,params=()):
            assert state["in_tx"]
            if "FOR UPDATE" in sql:
                state["locks"].append(params[0])
                return Result([("IDLE",)])
            return Result([])
        def close(self):
            assert not state["in_tx"]
    def overlay(conn,*args,**kwargs):
        assert state["in_tx"] and callable(kwargs["pending_review_fence"])
        assert state["locks"]==sorted(ODDSPAPI_PLAN_BOOKMAKERS)
        return {1:decision}
    monkeypatch.setattr(appmod.app.state,"isolated_pending_review_books",ODDSPAPI_PLAN_BOOKMAKERS,raising=False)
    monkeypatch.setattr(basic_access,"_is_railway",lambda:False)
    monkeypatch.setattr(appmod,"DEMO_MODE",False)
    monkeypatch.setattr(appmod,"_connect",lambda:Conn())
    monkeypatch.setattr(appmod,"_now_utc",lambda:NOW)
    monkeypatch.setattr(appmod,"_load_state",lambda *a:RunState("POPULATED",NOW.date(),NOW,30,"COMPLETED",[match]))
    monkeypatch.setattr(appmod,"_load_upcoming",lambda:[])
    monkeypatch.setattr(appmod,"_latest_activity",lambda:NOW)
    monkeypatch.setattr(appmod,"_load_live_health",lambda:None)
    monkeypatch.setattr(appmod,"get_current_offer_review",overlay)
    monkeypatch.setattr(publication_control,"load_publication_control_state",lambda conn:SimpleNamespace(enabled=True))
    old_payload=appmod._pick_payload
    old_template=appmod.templates.TemplateResponse
    def payload(pick):
        assert state["in_tx"]
        state["rendered"]=True
        return old_payload(pick)
    def render(*a,**k):
        assert state["in_tx"]
        result=old_template(*a,**k)
        state["rendered"]=True
        return result
    monkeypatch.setattr(appmod,"_pick_payload",payload)
    monkeypatch.setattr(appmod.templates,"TemplateResponse",render)
    response=TestClient(appmod.app).get(path+"?date="+NOW.date().isoformat())
    assert response.status_code==200,response.text[:500]
    assert "no-store" in response.headers["cache-control"]
    assert state["rendered"] and not state["in_tx"]
    if path.startswith("/api/"):
        body=response.json()
        if "value_bets" in body:
            assert bool(body["value_bets"]) is available
            assert bool(body["issued_history"]) is (not available)
        else:
            assert body["pick_counts"]["value_bets"]==int(available)
        pick=(body["picks"] if "picks" in body else body["value_bets"] if available else body["issued_history"])[0]
        assert pick["player"]=="Daniel" and pick["issued_price"]=="1.90"
        assert pick["is_actionable_bet"] is available
        assert pick["offered_price"]==("1.90" if available else None)
        if not available:
            assert pick["stake"] is None
        if "matches" in body:
            assert body["matches"][0]["offered_price"] is None
            assert body["matches"][0]["player_1_price"] is None
    else:
        assert "Original issued price (historical)" in response.text
        assert "offer-freshness.js" in response.text
        assert 'hidden inert data-offer-budget-ms=' in response.text
        if not available:
            assert ("ISSUED VALUE BET" if path=="/today" else "Previously issued selections") in response.text
            assert "No verified current price or stake" in response.text


def test_review_route_rejects_production_and_incomplete_scope(monkeypatch):
    from fastapi.testclient import TestClient
    import sports_edge_tennis.dashboard.app as appmod
    from sports_edge_tennis.dashboard import basic_access
    from sports_edge_tennis.dashboard.read_model import RunState
    monkeypatch.setattr(appmod,"DEMO_MODE",False)
    monkeypatch.setattr(appmod,"_load_state",lambda *a:RunState("NO_RUN",NOW.date(),None,None,None))
    monkeypatch.setattr(appmod.app.state,"isolated_pending_review_books",("bet365",),raising=False)
    monkeypatch.setattr(basic_access,"_is_railway",lambda:False)
    assert TestClient(appmod.app).get("/api/dashboard/value").status_code==503
    monkeypatch.setattr(basic_access,"_is_railway",lambda:True)
    assert TestClient(appmod.app).get("/api/dashboard/value").status_code==503
