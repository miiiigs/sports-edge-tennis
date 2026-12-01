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
