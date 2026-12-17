"""Scoped raw-only warm historical quote containment; no supplier calls."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from sports_edge_tennis.live import oddspapi_odds as odds
from sports_edge_tennis.live.oddspapi import merge_oddspapi_odds_books
from sports_edge_tennis.live.oddspapi_identity_cache import OddspapiCachedIdentity
from sports_edge_tennis.live import pending_acquisition_review as review
from sports_edge_tennis.market.inactive_book_guard import raw_suspension_snapshot_ids
from sports_edge_tennis.odds.normalizer import source_snapshot_id
from sports_edge_tennis.odds.providers.oddspapi_tennis import build_oddspapi_tennis_observation

AT = datetime(2026, 12, 17, 1, tzinfo=UTC)
EVENT = "synthetic-warm"
BOOK = "pinnacle+30"


def identity(match=1, event=EVENT, tournament=101):
    return OddspapiCachedIdentity(match, "sr:synthetic", event, None, tournament,
                                  "DIRECT", "EXACT", AT+timedelta(hours=2), AT, AT)


def scope(book=BOOK, tournaments=(101,), receipt=AT, count=1):
    return {"bookmaker": book, "tournament_ids": list(tournaments),
            "received_at": receipt.isoformat(), "row_count": count}


def derive(scopes, *, warm=None, rows=(), requested=(BOOK, "bet365", "1xbet"), at=AT):
    return odds.warm_fixture_omission_holds(
        warm={1: identity()} if warm is None else warm, merged_rows=rows,
        request_metadata={"requested_bookmakers": requested, "successful_requests": scopes},
        received_at=at)


def board(event=EVENT, books=(BOOK,)):
    price = {"active": True, "price": 2.0}
    return {"fixtureId": event, "participant1Id": "p1", "participant2Id": "p2",
            "bookmakerOdds": {book: {
                "bookmakerIsActive": True, "suspended": False, "markets": {
                    "121": {"marketActive": True, "outcomes": {
                        leg: {"players": {"0": price}} for leg in ("121", "122")
                    }}
                }
            } for book in books}}


@pytest.mark.parametrize("book", (BOOK, "bet365", "1xbet"))
def test_all_boards_omit_warm_fixture(book):
    # Old path really produced no row: only the hold can preserve evidence.
    rows = merge_oddspapi_odds_books(
        [], [{"fixtureId": "other-fixture"}],
        trusted_fixture_ids=(EVENT,), requested_bookmakers=(book,),
        successful_requests=[scope(book=book)])
    assert rows == []
    holds = derive([scope(book=book)], rows=rows)
    assert len(holds) == 1
    assert (holds[0].fixture_id, holds[0].bookmaker, holds[0].match_id) == (EVENT, book, 1)


@pytest.mark.parametrize("scopes,requested", [
    ([], (BOOK,)),
    ([scope(count=0)], (BOOK,)),
    ([scope(count=-1)], (BOOK,)),
    ([scope(count=True)], (BOOK,)),
    ([scope(tournaments=(102,))], (BOOK,)),
    ([scope(receipt=AT+timedelta(seconds=1))], (BOOK,)),
    ([scope(receipt=AT.replace(tzinfo=None))], (BOOK,)),
    ([scope()], ("bet365",)),
    ([scope(book="not-entitled")], ("not-entitled",)),
])
def test_unknown_or_outside_scope_is_not_negative_evidence(scopes, requested):
    assert derive(scopes, requested=requested) == ()


def test_present_fixture_is_not_double_processed():
    assert derive([scope()], rows=[{"fixtureId": EVENT}]) == ()


def test_only_exact_warm_identity_and_requested_tournament():
    assert derive([scope()], warm={1: replace(identity(), resolution_status="CONFLICT")}) == ()
    assert derive([scope()], warm={2: identity()}) == ()
    assert derive([scope()], warm={2: identity(2, "deferred", 102)}) == ()


def test_latest_valid_per_book_receipt_is_preserved_without_duplicate_holds():
    earlier = AT-timedelta(seconds=5)
    holds = derive([scope(receipt=earlier), scope(), scope(), scope(book="bet365", receipt=earlier)])
    assert [(h.bookmaker, h.received_at) for h in holds] == [(BOOK, AT), ("bet365", earlier)]


def capture(monkeypatch, holds, *, mapping=("RESOLVED", 1), candidate_ids=(1,), rows=()):
    seen = []
    monkeypatch.setattr(odds, "resolve_provider_event", lambda *a, **k: mapping)
    monkeypatch.setattr(odds, "ingest_provider_observation", lambda c, o: seen.append(o))
    result = odds.ingest_oddspapi_tennis_odds(
        object(), payload_rows=rows, received_at=AT, candidate_match_ids=candidate_ids,
        response_id="synthetic-cycle", warm_omission_holds=holds)
    return result, seen


def test_raw_hold_blocks_only_exact_feed_and_cannot_create_quote(monkeypatch):
    result, seen = capture(monkeypatch, derive([scope()]))
    assert result.normalized_quotes == 0
    assert result.provider_events_seen == 0
    assert result.warm_omission_holds == 1
    observation = seen[0]
    assert not observation.markets
    assert observation.provider_observed_at is None
    assert observation.received_at == AT
    assert observation.payload["_brazzy365_evidence_origin"] == "LOCAL_WARM_CACHE_REQUEST_SCOPE_OMISSION"
    assert observation.payload["_brazzy365_successful_request"] == scope()
    assert "participant1Id" not in observation.payload
    stamp = AT-timedelta(minutes=1)
    lineage = []
    for i, (event, book) in enumerate(((EVENT, BOOK), (EVENT, "bet365"), ("other", BOOK)), 1):
        old = build_oddspapi_tennis_observation(
            event_payload=board(event, (book,)), received_at=stamp,
            response_id=f"old-{i}", allowed_bookmakers=(book,))
        snap = source_snapshot_id(observation=old, market=old.markets[0])
        lineage += [(snap, old.payload, event, old.provider_observation_key,
                     stamp, stamp, i, i*10+j) for j in (1, 2)]
    assert raw_suspension_snapshot_ids(lineage, []) == set()
    assert raw_suspension_snapshot_ids(
        lineage, [(observation.payload, EVENT, AT, 100)]) == {11, 12}


@pytest.mark.parametrize("mapping,ids", [
    (("UNMATCHED", None), (1,)), (("IDENTITY_CONFLICT", None), (1,)),
    (("RESOLVED", 2), (1,)), (("RESOLVED", 1), (2,)),
])
def test_stale_or_out_of_scope_binding_does_not_persist(monkeypatch, mapping, ids):
    result, seen = capture(monkeypatch, derive([scope()]), mapping=mapping, candidate_ids=ids)
    assert result.warm_omission_holds == 0 and seen == []


def test_duplicate_hold_persisted_once(monkeypatch):
    holds = derive([scope()])
    result, seen = capture(monkeypatch, holds+holds)
    assert result.warm_omission_holds == len(seen) == 1


def test_review_writer_rejects_unowned_book(monkeypatch):
    conn = SimpleNamespace(autocommit=True, info=SimpleNamespace(
        transaction_status=SimpleNamespace(name="IDLE")))
    owner = review.ReviewPendingAcquisition(conn, (BOOK,))
    owner._tokens = {BOOK: 1}
    with pytest.raises(review.PendingScopeBusy, match="unowned bookmaker"):
        owner.persist_held_observations(
            payload_rows=[], received_at=AT, candidate_match_ids=(1,),
            response_id="synthetic-review", warm_omission_holds=derive([scope(book="bet365")]))


def test_native_postgres_omission_blocks_cached_odds_at_original_cutoffs(db):
    from tests.test_live_odds_postgres import _insert_match, _insert_mapping
    from sports_edge_tennis.market.persistence import load_match_winner_odds
    from sports_edge_tennis.odds.service import ingest_provider_observation
    start = db.execute("SELECT clock_timestamp()").fetchone()[0]
    fixture = _insert_match(db, provider_code="ODDSPAPI", provider_event_id=EVENT,
                            observed_at=start-timedelta(days=1), match_start_at=start+timedelta(hours=2))
    match_id = fixture["match_id"]
    _insert_mapping(db, provider_code="ODDSPAPI", book_key=BOOK)
    _insert_mapping(db, provider_code="ODDSPAPI", book_key="bet365",
                    bookmaker_code="BET365", class_name="OFFERED")
    old = build_oddspapi_tennis_observation(
        event_payload=board(books=(BOOK,"bet365")), received_at=start,
        response_id="pg-before", allowed_bookmakers=(BOOK,"bet365"))
    assert ingest_provider_observation(db, old).normalized_inserted == 4
    before = db.execute("SELECT clock_timestamp()").fetchone()[0]
    assert {q.market_status for q in load_match_winner_odds(
        db, match_id=match_id, decision_as_of=before)} == {"OPEN"}
    received = db.execute("SELECT clock_timestamp()").fetchone()[0]
    holds = derive([scope(receipt=received)], warm={match_id: identity(match_id)}, at=received)
    result = odds.ingest_oddspapi_tennis_odds(
        db, payload_rows=[], received_at=received, candidate_match_ids=(match_id,),
        response_id="pg-omission", warm_omission_holds=holds)
    assert result.warm_omission_holds == 1 and result.normalized_quotes == 0
    retry = odds.ingest_oddspapi_tennis_odds(
        db, payload_rows=[], received_at=received, candidate_match_ids=(match_id,),
        response_id="pg-omission", warm_omission_holds=holds)
    assert retry.warm_omission_holds == 1 and retry.normalized_quotes == 0
    after = db.execute("SELECT clock_timestamp()").fetchone()[0]
    current = load_match_winner_odds(db, match_id=match_id, decision_as_of=after)
    assert len(current) == 4
    assert {q.market_status for q in current if q.bookmaker_code == "PINNACLE"} == {"SUSPENDED"}
    assert {q.market_status for q in current if q.bookmaker_code == "BET365"} == {"OPEN"}
    original = load_match_winner_odds(db, match_id=match_id, decision_as_of=before)
    assert len(original) == 4 and {q.market_status for q in original} == {"OPEN"}
    assert db.execute("SELECT count(*) FROM odds_snapshots").fetchone()[0] == 4
    assert db.execute("SELECT count(*) FROM raw_odds_observations").fetchone()[0] == 2
