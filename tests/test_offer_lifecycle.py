"""Two-sided offer recovery and pre-publication gate: no database, no provider."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from sports_edge_tennis.odds.offer_lifecycle import (
    ADMISSIBLE, CROSSED_MARKET, EXPIRED, INCOMPLETE_PAIR, INVALID_PRICE,
    MARKET_SUSPENDED, MISSING_PAIR, OfferLifecycleError, OfferQuote, STALE_MARKET,
    delayed_receipt_candidates, prepublication_gate, select_offer,
)

T = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
TTL = 15


def q(side="PLAYER_1", price="2.10", *, minute=0, as_of_minute=None, status="OPEN",
      book="BOOK_A", snapshot="s1", match=1, system="ODDSPAPI", ident=1):
    observed = T + timedelta(minutes=minute)
    return OfferQuote(
        odds_snapshot_id=ident, match_id=match, source_system=system,
        bookmaker_code=book, market_type="MATCH_WINNER", selection_type=side,
        decimal_price=D(price), market_status=status, source_observed_at=observed,
        as_of=observed if as_of_minute is None else T + timedelta(minutes=as_of_minute),
        source_snapshot_id=snapshot,
    )


def pair(*, minute=0, p1="2.10", p2="1.80", status="OPEN", book="BOOK_A",
         snapshot="s1", as_of_minute=None, ident=1, match=1):
    return (
        q("PLAYER_1", p1, minute=minute, status=status, book=book, snapshot=snapshot,
          as_of_minute=as_of_minute, ident=ident, match=match),
        q("PLAYER_2", p2, minute=minute, status=status, book=book, snapshot=snapshot,
          as_of_minute=as_of_minute, ident=ident + 1, match=match),
    )


def select(quotes, *, side=1, at_minutes=0, ttl=TTL, match_id=1):
    return select_offer(quotes, match_id=match_id, selected_side=side,
                        decision_as_of=T + timedelta(minutes=at_minutes),
                        max_staleness_minutes=ttl)


def test_complete_open_pair_is_admissible_with_the_requested_side():
    one, two = pair()
    assert select([one, two], side=1).decimal_price == D("2.10")
    assert select([one, two], side=2).decimal_price == D("1.80")
    selection = select([one, two])
    assert selection.status == ADMISSIBLE
    assert selection.pair.booksum == D("1") / D("2.10") + D("1") / D("1.80")


def test_single_sided_observation_is_incomplete_not_admissible():
    selection = select([q("PLAYER_1")])
    assert selection.status == INCOMPLETE_PAIR
    assert selection.decimal_price is None


def test_books_are_never_paired_with_each_other():
    selection = select([q("PLAYER_1", book="BOOK_A", snapshot="a"),
                        q("PLAYER_2", book="BOOK_B", snapshot="b")])
    assert selection.status == INCOMPLETE_PAIR


def test_suspended_latest_does_not_fall_back_to_an_earlier_open_quote():
    old = pair(minute=0, snapshot="s0", ident=1)
    suspended = pair(minute=5, snapshot="s1", status="SUSPENDED", ident=3)
    selection = select([*old, *suspended], at_minutes=6)
    assert selection.status == MARKET_SUSPENDED


def test_stale_pair_beyond_ttl_is_rejected():
    one, two = pair(minute=0)
    selection = select([one, two], at_minutes=TTL + 1)
    assert selection.status == STALE_MARKET


def test_pair_exactly_at_ttl_is_still_fresh():
    one, two = pair(minute=0)
    assert select([one, two], at_minutes=TTL).status == ADMISSIBLE


def test_crossed_market_is_rejected():
    one, two = pair(p1="2.20", p2="2.20")  # 0.4545 + 0.4545 < 1
    selection = select([one, two])
    assert selection.status == CROSSED_MARKET


def test_price_at_or_below_one_is_invalid():
    one, two = pair(p1="1.00")
    assert select([one, two]).status == INVALID_PRICE


def test_observation_after_the_decision_is_invisible():
    assert select([*pair(minute=1)], at_minutes=0).status == MISSING_PAIR


def test_receipt_after_the_decision_is_not_visible_even_with_provider_time():
    late = pair(minute=0, as_of_minute=5)
    assert select(late, at_minutes=0).status == MISSING_PAIR
    assert select(late, at_minutes=5).status == ADMISSIBLE


def test_delayed_receipt_is_recoverable_research_evidence_only():
    late = pair(minute=0, as_of_minute=5)
    recovered = delayed_receipt_candidates(late, match_id=1, decision_as_of=T, max_staleness_minutes=TTL)
    assert len(recovered) == 1
    assert recovered[0].offered_at == T
    assert recovered[0].durable_at == T + timedelta(minutes=5)
    # ... and it is still not admissible at the decision clock.
    assert select(late, at_minutes=0).status == MISSING_PAIR


def test_expired_provider_clock_is_not_recovered_late():
    stale = pair(minute=0, as_of_minute=60)
    assert delayed_receipt_candidates(stale, match_id=1,
                                      decision_as_of=T + timedelta(minutes=30),
                                      max_staleness_minutes=TTL) == ()


def test_visible_pairs_are_never_reported_as_delayed():
    assert delayed_receipt_candidates(pair(), match_id=1, decision_as_of=T, max_staleness_minutes=TTL) == ()


def test_best_price_for_the_selected_side_wins_across_books():
    a = pair(p1="2.10", book="BOOK_A", snapshot="a", ident=1)
    b = pair(p1="2.05", book="BOOK_B", snapshot="b", ident=3)
    selection = select([*a, *b], side=1)
    assert selection.pair.bookmaker_code == "BOOK_A"
    assert selection.decimal_price == D("2.10")


def test_other_matches_never_mix():
    other = pair(match=2)
    selection = select([q("PLAYER_1"), other[0], other[1]])
    assert selection.status == INCOMPLETE_PAIR


def test_naive_timestamps_are_refused():
    with pytest.raises(OfferLifecycleError, match="timezone-aware"):
        OfferQuote(1, 1, "S", "B", "MATCH_WINNER", "PLAYER_1", D("2"), "OPEN",
                   datetime(2026, 12, 18), datetime(2026, 12, 18))


def test_receipt_cannot_precede_provider_time():
    with pytest.raises(OfferLifecycleError, match="as_of cannot precede"):
        q("PLAYER_1", as_of_minute=-1)


def test_publication_gate_allows_a_fresh_open_offer():
    selection = select([*pair()])
    gate = prepublication_gate(selection, publication_at=T + timedelta(minutes=1),
                               max_staleness_minutes=TTL)
    assert gate.allowed
    assert gate.reason == "PUBLICATION_ALLOWED"


def test_publication_gate_blocks_when_the_offer_aged_past_ttl():
    selection = select([*pair()])
    gate = prepublication_gate(selection, publication_at=T + timedelta(minutes=TTL + 1),
                               max_staleness_minutes=TTL)
    assert not gate.allowed
    assert gate.reason == STALE_MARKET


def test_publication_gate_blocks_on_a_suspension_discovered_after_the_decision():
    selection = select([*pair()])
    gate = prepublication_gate(selection, publication_at=T + timedelta(minutes=2),
                               max_staleness_minutes=TTL, latest_market_status="SUSPENDED")
    assert not gate.allowed
    assert gate.reason == MARKET_SUSPENDED


def test_publication_gate_blocks_an_expired_offer():
    selection = select([*pair()])
    gate = prepublication_gate(selection, publication_at=T + timedelta(minutes=2),
                               max_staleness_minutes=TTL,
                               expires_at=T + timedelta(minutes=1))
    assert not gate.allowed
    assert gate.reason == EXPIRED


def test_publication_gate_never_allows_an_inadmissible_selection():
    selection = select([q("PLAYER_1")])
    gate = prepublication_gate(selection, publication_at=T, max_staleness_minutes=TTL)
    assert not gate.allowed
    assert gate.reason == INCOMPLETE_PAIR


def test_publication_cannot_precede_the_quote():
    selection = select([*pair(minute=5)], at_minutes=5)
    with pytest.raises(OfferLifecycleError, match="cannot precede"):
        prepublication_gate(selection, publication_at=T + timedelta(minutes=4),
                            max_staleness_minutes=TTL)
