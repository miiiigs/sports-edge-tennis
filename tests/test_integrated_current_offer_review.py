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
