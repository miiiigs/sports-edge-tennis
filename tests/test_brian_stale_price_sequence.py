"""Controlled Brian 2 Dec stale-price regression: no database/provider calls."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from sports_edge_tennis.market.contracts import (
    MarketPolicyV1, OddsSnapshotV1, SharpReferenceSpec,
    PersistedManagerConsensusRow,
)
from sports_edge_tennis.market.evaluator import _resolve_offered, evaluate_market_match

T = datetime(2026, 12, 1, 12, tzinfo=UTC)
POLICY = MarketPolicyV1(1, "tennis_market_value", "v2", D(".05"), D(".08"),
                        D("4"), D(".08"), "POWER", "PINNACLE_SHARP", 15, False)
SHARP = SharpReferenceSpec("SHARP", "PINNACLE")
MANAGER = PersistedManagerConsensusRow(1, 1, 1, 1, "CONSENSUS", 1, D(".70"),
                                      2, 1, D(".01"), "NONE", T)

def quote(i, minute, price, status="OPEN", book="BOOK_A", source="ODDSPAPI", side="PLAYER_1",
          snapshot=None, as_of=None):
    observed = T + timedelta(minutes=minute)
    return OddsSnapshotV1(i, 1, source, book, "MATCH_WINNER", side, D(price),
                          status, None, snapshot or str(i), observed, as_of or observed)

def select(rows, minute=3):
    return _resolve_offered(rows, 1, T + timedelta(minutes=minute), POLICY, SHARP)

def decision(rows, minute=3):
    ref = [quote(90, 0, "2.00", book="PINNACLE", source="SHARP", snapshot="sharp"),
           quote(91, 0, "2.00", book="PINNACLE", source="SHARP",
                 side="PLAYER_2", snapshot="sharp")]
    return evaluate_market_match(manager_row=MANAGER, policy=POLICY,
        competition_tier="ATP_250", sharp_reference=SHARP,
        odds_snapshots=ref + rows, decision_as_of=T+timedelta(minutes=minute))

def test_brian_price_reduction_and_suspension():
    a, b, c = quote(1,0,"2.10"), quote(2,1,"1.90"), quote(3,2,"1.90","SUSPENDED")
    for rows, expected in [([a], D("2.10")), ([a,b],D("1.90")), ([a,b,c],None)]:
        picked = select(rows)
        result = decision(rows)
        assert (picked.decimal_price if picked else None) == expected
        assert result.market_decimal_price == expected
        assert result.decision_status == ("BET" if expected is not None else "NO_BET")
    assert decision([a,b,c]).reason_code == "MISSING_MARKET"

def test_other_book_and_reactivation():
    rows = [quote(1,0,"2.10"), quote(2,1,"1.90","SUSPENDED"),
            quote(3,2,"1.85",book="BOOK_B")]
    assert select(rows).bookmaker_code == "BOOK_B"
    assert select(rows+[quote(4,3,"1.95")]).decimal_price == D("1.95")

def test_future_observation_and_future_availability_excluded():
    rows = [quote(1,0,"2.10"), quote(2,4,"9.00"),
            quote(3,1,"9.00",as_of=T+timedelta(minutes=4))]
    assert select(rows).odds_snapshot_id == 1

def test_out_of_order_and_latest_invalid_cannot_restore_older_price():
    rows = [quote(3,2,"1.00"),quote(1,0,"2.10"),quote(2,1,"1.90")]
    assert select(rows) is None


def test_type_b_cannot_fall_back_to_superseded_or_suspended_price():
    from sports_edge_tennis.market.type_b import _best_offered
    a, b, c = quote(1,0,"2.10"), quote(2,1,"1.90"), quote(3,2,"1.90","SUSPENDED")
    for rows, expected in [([a], D("2.10")), ([a,b], D("1.90")), ([a,b,c], None)]:
        picked = _best_offered(rows, selection_side=1, decision_as_of=T+timedelta(minutes=3),
                               policy=POLICY, sharp_reference=SHARP)
        assert (picked.decimal_price if picked else None) == expected
