"""Offer lifecycle over real PostgreSQL rows; no provider calls."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from sports_edge_tennis.odds.offer_lifecycle import (
    ADMISSIBLE, MARKET_SUSPENDED, MISSING_PAIR, delayed_receipt_candidates,
    load_match_quotes, prepublication_gate, select_offer,
)

T = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
TTL = 15


def _match(conn, *, start=T + timedelta(hours=6)) -> int:
    player_1 = conn.execute(
        "INSERT INTO players (canonical_name) VALUES ('Offer One') RETURNING player_id"
    ).fetchone()[0]
    player_2 = conn.execute(
        "INSERT INTO players (canonical_name) VALUES ('Offer Two') RETURNING player_id"
    ).fetchone()[0]
    tournament = conn.execute(
        """INSERT INTO tournaments (canonical_name, tour_scope, competition_tier)
           VALUES ('Offer Open', 'ATP_MAIN', 'ATP_250') RETURNING tournament_id"""
    ).fetchone()[0]
    edition = conn.execute(
        """INSERT INTO tournament_editions (tournament_id, season_year, edition_name,
                  surface, start_date, end_date)
           VALUES (%s, 2026, 'Offer Open 2026', 'HARD', '2026-12-01', '2026-12-31')
           RETURNING tournament_edition_id""", (tournament,)
    ).fetchone()[0]
    match_id = conn.execute(
        "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition,)).fetchone()[0]
    version = conn.execute(
        """INSERT INTO match_versions (match_id, player_1_id, player_2_id, match_start_at,
                  tour_scope, competition_tier, surface, round_code, best_of_sets,
                  qualifying_flag, match_status, source_observed_at, as_of)
           VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'ATP_250', 'HARD', 'R32', 3, FALSE,
                   'SCHEDULED', %s, %s) RETURNING match_version_id""",
        (match_id, player_1, player_2, start, start - timedelta(days=1),
         start - timedelta(days=1))).fetchone()[0]
    conn.execute(
        """INSERT INTO match_source_ids (match_id, match_version_id, source_system, source_match_id)
           VALUES (%s, %s, 'API_TENNIS', 'offer-event-1')""", (match_id, version))
    return match_id


def _snapshot(conn, match_id, *, side, price, observed, as_of, status="OPEN",
              book="BET365", snapshot="snap-1"):
    conn.execute(
        """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code, market_type,
                  selection_type, decimal_price, market_status, source_snapshot_id,
                  source_observed_at, as_of)
           VALUES (%s, 'ODDSPAPI', %s, 'MATCH_WINNER', %s, %s, %s, %s, %s, %s)""",
        (match_id, book, side, D(price), status, snapshot, observed, as_of))


def _pair(conn, match_id, *, minute=0, as_of_minute=None, status="OPEN",
          p1="2.10", p2="1.80", snapshot=None):
    observed = T + timedelta(minutes=minute)
    as_of = T + timedelta(minutes=as_of_minute if as_of_minute is not None else minute)
    name = snapshot or f"snap-{minute}-{status}"
    _snapshot(conn, match_id, side="PLAYER_1", price=p1, observed=observed, as_of=as_of,
              status=status, snapshot=name)
    _snapshot(conn, match_id, side="PLAYER_2", price=p2, observed=observed, as_of=as_of,
              status=status, snapshot=name)


def test_loader_returns_persisted_selections_as_quotes(db, migrated_postgres):
    match_id = _match(db)
    _pair(db, match_id)
    quotes = load_match_quotes(db, match_id)
    assert len(quotes) == 2
    assert {q.selection_type for q in quotes} == {"PLAYER_1", "PLAYER_2"}
    assert all(q.match_id == match_id for q in quotes)


def test_persisted_pair_is_admissible_at_the_decision_clock(db):
    match_id = _match(db)
    _pair(db, match_id)
    selection = select_offer(load_match_quotes(db, match_id), match_id=match_id,
                             selected_side=1, decision_as_of=T + timedelta(minutes=1),
                             max_staleness_minutes=TTL)
    assert selection.status == ADMISSIBLE
    assert selection.decimal_price == D("2.10")


def test_persisted_delayed_receipt_is_recovered_but_not_admissible(db):
    match_id = _match(db)
    _pair(db, match_id, minute=0, as_of_minute=5)
    quotes = load_match_quotes(db, match_id)
    assert select_offer(quotes, match_id=match_id, selected_side=1, decision_as_of=T,
                        max_staleness_minutes=TTL).status == MISSING_PAIR
    recovered = delayed_receipt_candidates(quotes, match_id=match_id, decision_as_of=T,
                                          max_staleness_minutes=TTL)
    assert len(recovered) == 1
    assert recovered[0].durable_at == T + timedelta(minutes=5)


def test_persisted_suspension_after_the_decision_blocks_publication(db):
    match_id = _match(db)
    _pair(db, match_id, minute=0, snapshot="open")
    selection = select_offer(load_match_quotes(db, match_id), match_id=match_id,
                             selected_side=1, decision_as_of=T + timedelta(minutes=1),
                             max_staleness_minutes=TTL)
    assert selection.status == ADMISSIBLE

    _pair(db, match_id, minute=2, status="SUSPENDED", snapshot="suspended")
    gate = prepublication_gate(selection, publication_at=T + timedelta(minutes=3),
                               max_staleness_minutes=TTL, latest_market_status="SUSPENDED")
    assert not gate.allowed
    assert gate.reason == MARKET_SUSPENDED

    latest = select_offer(load_match_quotes(db, match_id), match_id=match_id,
                          selected_side=1, decision_as_of=T + timedelta(minutes=3),
                          max_staleness_minutes=TTL)
    assert latest.status == MARKET_SUSPENDED
