"""Brian's two archived dashboard cases, with synthetic exact decision lineage."""
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal as D

from sports_edge_tennis.dashboard.market_overlay import MarketDecisionView
from sports_edge_tennis.dashboard.picks import build_today_picks
from sports_edge_tennis.dashboard.read_model import MatchView
from sports_edge_tennis.dashboard.app import _pick_payload

NOW=datetime(2026,12,1,12,tzinfo=UTC)

def match():
    return MatchView(match_id=10,player_1="Alex",player_2="Daniel",
        tournament="Synthetic Open",competition_tier="ATP_250",
        scheduled_start=NOW.replace(hour=14),agents={},manager_status="CONSENSUS",
        selected_side=1,consensus_probability=D(".65"),reason_code="NONE",
        active_agent_count=2,abstaining_agent_count=1,player_1_price=D("2.00"),
        player_2_price=D("2.00"),sharp_source_observed_at=NOW)

def bet():
    return MarketDecisionView(match_id=10,decision_status="BET",reason_code="NONE",
        selected_side=2,market_decimal_price=D("1.90"),sharp_reference_price=D("2.00"),
        price_bookmaker_code="BET365",edge_pct=D(".12"),min_acceptable_odds=D("1.60"),
        suggested_stake_fraction=D(".01"),published_at=NOW,decision_id=20,
        prediction_run_id=30,consensus_probability=D(".70"),price_source_system="OFFERED",
        current_offer_available=True,issued_player="Daniel",issued_opponent="Alex")

def test_later_issued_daniel_not_earlier_alex():
    card=build_today_picks([match()],{10:bet()}).picks[0]
    assert card.player=="Daniel" and card.opponent=="Alex"
    assert card.win_probability==D(".70") and card.offered_price==D("1.90")
    assert _pick_payload(card)["player"]=="Daniel"
    assert _pick_payload(card)["original_model_player"]=="Alex"
    assert _pick_payload(card)["offered_price"]=="1.90"

def test_unpublished_bet_does_not_become_current_offer():
    unissued=replace(bet(),published_at=None,market_decimal_price=D("2.10"))
    card=build_today_picks([match()],{10:unissued}).picks[0]
    assert not card.is_actionable_bet and card.offered_price is None
    assert card.issued_price is None

def test_suspension_removes_current_but_keeps_timestamped_issued_price():
    card=build_today_picks([match()],{10:replace(bet(),current_offer_available=False)}).picks[0]
    payload=_pick_payload(card)
    assert card.player=="Daniel" and not card.is_actionable_bet
    assert payload["offered_price"] is None and payload["guide_odds"] is None
    assert payload["issued_price"]=="1.90" and payload["issued_at"]==NOW.isoformat()
    assert payload["stake"] is None

def test_mismatched_side_without_exact_lineage_fails_closed():
    card=build_today_picks([match()],{10:replace(bet(),decision_id=None,issued_player=None)}).picks[0]
    assert card.player=="Alex" and not card.is_actionable_bet
    assert card.offered_price is None


def test_current_offer_guard_checks_same_feed_receipt_price_and_suspension(monkeypatch):
    from datetime import timedelta
    from types import SimpleNamespace
    from copy import deepcopy
    from sports_edge_tennis.dashboard import current_offer as guard
    from sports_edge_tennis.odds.normalizer import source_snapshot_id
    from sports_edge_tennis.odds.providers.oddspapi_tennis import build_oddspapi_tennis_observation
    from test_oddspapi_tennis_provider import _event

    original=_event()
    original["bookmakerOdds"]["bet365"]["bookmakerIsActive"]=True
    original["bookmakerOdds"]["bet365"]["markets"]["121"]["outcomes"]["122"]["players"]["0"]["price"]="1.90"
    observed=NOW-timedelta(minutes=2)
    obs=build_oddspapi_tennis_observation(event_payload=original,received_at=observed,
        response_id="original:BOOK:bet365",allowed_bookmakers=("bet365",))
    snap=source_snapshot_id(observation=obs,market=obs.markets[0])
    newest=deepcopy(original)
    received=NOW-timedelta(minutes=1)
    newer=build_oddspapi_tennis_observation(event_payload=newest,received_at=received,
        response_id="newer:BOOK:bet365",allowed_bookmakers=("bet365",))
    current_snap=source_snapshot_id(observation=newer,market=newer.markets[0])
    # Mock only the database rows. The exact hashed feed, raw extraction and
    # fresh availability logic execute normally.
    class Connection:
        def __init__(self, payload):
            self.payload=payload
        def execute(self, sql, params):
            if "FROM decisions d" in sql:
                return SimpleNamespace(fetchall=lambda:[(snap,obs.payload,obs.provider_event_id,
                    obs.provider_observation_key,obs.observation_time,15,1,2,1,2,
                    NOW+timedelta(hours=1),"SCHEDULED")])
            if "FROM raw_odds_observations" in sql:
                return SimpleNamespace(fetchone=lambda:(self.payload,received,99,
                    newer.provider_observation_key,newer.observation_time))
            if "FROM player_source_ids" in sql:
                return SimpleNamespace(fetchall=lambda:[("101",1),("202",2)])
            if "FROM decision_odds_snapshots l" in sql:
                return SimpleNamespace(fetchall=lambda:[("REFERENCE_PLAYER_1",57,"SHARP","PINNACLE","PLAYER_1","ref"),("REFERENCE_PLAYER_2",58,"SHARP","PINNACLE","PLAYER_2","ref")])
            if "FROM odds_snapshots" in sql:
                return SimpleNamespace(fetchall=lambda:[(55,),(56,)])
            raise AssertionError("unexpected query")

    monkeypatch.setattr(guard,"load_publication_control_state",lambda conn:SimpleNamespace(enabled=True))
    quote=SimpleNamespace(source_system="OFFERED",bookmaker_code="BET365",selection_type="PLAYER_2",
        source_observed_at=received,as_of=received,odds_snapshot_id=55,
        market_status="OPEN",decimal_price=D("1.90"),source_snapshot_id=current_snap)
    opponent=SimpleNamespace(**{**vars(quote),"selection_type":"PLAYER_1",
                              "decimal_price":D("1.83"),"odds_snapshot_id":56})
    references=[SimpleNamespace(**{**vars(quote),"source_system":"SHARP","bookmaker_code":"PINNACLE",
                  "selection_type":f"PLAYER_{side}","decimal_price":D("2.00"),"odds_snapshot_id":56+side,
                  "source_snapshot_id":"ref"}) for side in (1,2)]
    quotes=[*references,quote,opponent]
    monkeypatch.setattr(guard,"load_match_winner_odds",lambda *a,**k:quotes)
    d=replace(bet(),published_at=observed)
    assert guard.current_offer_available(Connection(newer.payload),d,now=NOW)
    references[0].source_observed_at=NOW-timedelta(minutes=15)+timedelta(seconds=2)
    assert guard.current_offer_deadline(Connection(newer.payload),d,now=NOW)==NOW+timedelta(seconds=2)
    references[0].source_observed_at=received
    references[0].market_status="SUSPENDED"
    assert not guard.current_offer_available(Connection(newer.payload),d,now=NOW)
    references[0].market_status="OPEN"
    references[0].odds_snapshot_id=59
    assert not guard.current_offer_available(Connection(newer.payload),d,now=NOW)
    references[0].odds_snapshot_id=57
    references[0].source_observed_at=NOW-timedelta(minutes=16)
    assert not guard.current_offer_available(Connection(newer.payload),d,now=NOW)
    references[0].source_observed_at=received
    quotes.pop()
    assert not guard.current_offer_available(Connection(newer.payload),d,now=NOW)
    quotes.append(opponent)
    opponent.decimal_price=D("1.90")
    assert not guard.current_offer_available(Connection(newer.payload),d,now=NOW)
    opponent.decimal_price=D("1.83")
    # Old issued 1.90 must not be presented at 1.90 after a new lower price.
    quote.decimal_price=D("1.85")
    assert not guard.current_offer_available(Connection(newer.payload),d,now=NOW)
    quote.decimal_price=D("1.90")
    suspended=deepcopy(newer.payload)
    suspended["bookmakerOdds"]["bet365"]["suspended"]=True
    assert not guard.current_offer_available(Connection(suspended),d,now=NOW)
    monkeypatch.setattr(guard,"load_publication_control_state",lambda conn:SimpleNamespace(enabled=False))
    assert not guard.current_offer_available(Connection(newer.payload),d,now=NOW)


def test_persisted_issued_decision_with_unknown_availability_is_history_only():
    card=build_today_picks([match()],{10:replace(bet(),current_offer_available=None)}).picks[0]
    payload=_pick_payload(card)
    assert not card.is_actionable_bet
    assert payload["current_offer_available"] is False
    assert payload["offered_price"] is None and payload["stake"] is None
    assert payload["guide_odds"] is None
    assert payload["issued_price"]=="1.90" and payload["issued_at"]==NOW.isoformat()


def test_page_budget_uses_earliest_deadline_and_fails_closed():
    from datetime import timedelta
    from types import SimpleNamespace
    from sports_edge_tennis.dashboard.app import offer_budget_ms
    def card(seconds):
        return SimpleNamespace(is_actionable_bet=True,
            current_offer_deadline=NOW+timedelta(seconds=seconds) if seconds is not None else None)
    assert offer_budget_ms([card(2),card(11)],now=NOW)==2000
    assert offer_budget_ms([card(60)],now=NOW)==30000
    assert offer_budget_ms([card(0)],now=NOW)==0
    assert offer_budget_ms([card(None)],now=NOW)==0


def test_api_route_expiry_preserves_original_and_withdraws_current(monkeypatch):
    from datetime import timedelta
    from fastapi.testclient import TestClient
    from sports_edge_tennis.dashboard import app as dashboard
    from sports_edge_tennis.dashboard.read_model import RunState
    # Exercise both real JSON routes with an offer valid at the initial read
    # but already expired by the final payload preparation clock.
    issued = replace(bet(), selected_side=1, issued_player="Alex",
        issued_opponent="Daniel", current_offer_deadline=NOW+timedelta(seconds=2))
    state = RunState(kind="POPULATED",run_date=NOW.date(),as_of=NOW,
        prediction_run_id=30,run_status="COMPLETED",matches=[match()])
    monkeypatch.setattr(dashboard,"DEMO_MODE",False)
    monkeypatch.setattr(dashboard,"_load_state",lambda *a:state)
    monkeypatch.setattr(dashboard,"_load_issued_market_overlay",lambda *a:{10:issued})
    monkeypatch.setattr(dashboard,"_load_upcoming",lambda:[])
    monkeypatch.setattr(dashboard,"_load_live_health",lambda:None)
    monkeypatch.setattr(dashboard,"_load_guide_odds",lambda *a:{})
    monkeypatch.setattr(dashboard,"_load_issued_model_pick_results",lambda *a:{})
    monkeypatch.setattr(dashboard,"_load_aligned_day_summary",lambda *a:None)
    monkeypatch.setattr(dashboard,"_now_utc",lambda:NOW+timedelta(seconds=2))
    client=TestClient(dashboard.app)
    today=client.get("/api/dashboard/today",params={"date":NOW.date().isoformat()})
    assert today.status_code==200
    assert "no-store" in today.headers["cache-control"]
    pick=today.json()["picks"][0]
    assert not pick["is_actionable_bet"]
    assert pick["offered_price"] is None and pick["stake"] is None
    assert pick["issued_price"]=="1.90" and pick["issued_at"]==NOW.isoformat()
    assert today.json()["matches"][0]["offered_price"] is None
    value=client.get("/api/dashboard/value",params={"date":NOW.date().isoformat()})
    assert value.status_code==200
    assert value.json()["value_bets"]==[]
    historical=value.json()["issued_history"][0]
    assert historical["issued_price"]=="1.90"
    assert historical["offered_price"] is None and historical["stake"] is None


def test_overlay_expiry_is_strict_and_does_not_modify_input(monkeypatch):
    from datetime import timedelta
    from sports_edge_tennis.dashboard import app as dashboard
    monkeypatch.setattr(dashboard,"DEMO_MODE",False)
    for deadline in (None,NOW,NOW-timedelta(seconds=1),NOW.replace(tzinfo=None)):
        issued=replace(bet(),current_offer_deadline=deadline)
        result=dashboard._expire_current_overlays({10:issued},now=NOW)[10]
        assert result.current_offer_available is False
        assert result.current_offer_deadline is None
        assert result.market_decimal_price==issued.market_decimal_price
        assert result.published_at==issued.published_at
        assert issued.current_offer_available is True
    fresh=replace(bet(),current_offer_deadline=NOW+timedelta(seconds=1))
    assert dashboard._expire_current_overlays({10:fresh},now=NOW)[10] is fresh
