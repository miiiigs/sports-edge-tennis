"""Native PostgreSQL coverage of the actual approved pre-issue executor.

Only the supplier transport is simulated. The collector, ledger, raw-first
persistence, normalizer, durable pending state and all eligibility SQL are the
real implementations.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from sports_edge_tennis.live import acquisition_pending
from sports_edge_tennis.live.approved_preissue_collection import (
    ApprovedFixture,
    _delayed_retry_ready,
    _ready,
    collect_approved_preissue,
)
from sports_edge_tennis.live.oddspapi import ODDSPAPI_PLAN_BOOKMAKERS
from sports_edge_tennis.live.oddspapi_ledger import (
    OddspapiAttemptCap,
    OddspapiLedgerConfig,
)
from sports_edge_tennis.odds.persistence import insert_bookmaker_mapping
from tests.abstention_helpers import insert_run, insert_target


def _seed_fixture(db):
    # Keep every persisted timestamp in the past and the controlled test clock
    # safely between those timestamps and real database time so default-database
    # ``ingested_at`` columns never precede a simulated provider receipt.
    base = datetime.now(UTC) - timedelta(minutes=5)
    start = base + timedelta(hours=3)
    def insert(sql, params=()):
        return db.execute(sql, params).fetchone()[0]
    p1 = insert(
        "INSERT INTO players(canonical_name) VALUES ('Executor One') RETURNING player_id"
    )
    p2 = insert(
        "INSERT INTO players(canonical_name) VALUES ('Executor Two') RETURNING player_id"
    )
    for pid, provider in ((p1, "101"), (p2, "202")):
        db.execute(
            "INSERT INTO player_source_ids"
            "(player_id,source_system,source_player_id,created_at) "
            "VALUES (%s,'ODDSPAPI',%s,%s)",
            (pid, provider, base),
        )
    tour = insert(
        "INSERT INTO tournaments(canonical_name,tour_scope,competition_tier) "
        "VALUES ('Executor Open','ATP_MAIN','ATP_250') RETURNING tournament_id"
    )
    edition = insert(
        """INSERT INTO tournament_editions
               (tournament_id,season_year,edition_name,surface,start_date,end_date,
                created_at,updated_at)
           VALUES (%s,%s,'Executor Open 2026','HARD',%s,%s,%s,%s)
           RETURNING tournament_edition_id""",
        (tour, start.year, (start.date() - timedelta(days=1)),
         (start.date() + timedelta(days=1)), base, base),
    )
    match = insert(
        "INSERT INTO matches(tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition,),
    )
    version = insert(
        """INSERT INTO match_versions(match_id,player_1_id,player_2_id,match_start_at,
               tour_scope,competition_tier,surface,round_code,best_of_sets,
               qualifying_flag,match_status,source_observed_at,as_of,ingested_at)
           VALUES (%s,%s,%s,%s,'ATP_MAIN','ATP_250','HARD','R32',3,FALSE,
                   'SCHEDULED',%s,%s,%s) RETURNING match_version_id""",
        (match, p1, p2, start, base, base, base),
    )
    for system, event in (("API_TENNIS", "api-exec-1"), ("ODDSPAPI", "op-exec-1")):
        db.execute(
            "INSERT INTO match_source_ids"
            "(match_id,match_version_id,source_system,source_match_id,created_at) "
            "VALUES (%s,%s,%s,%s,%s)",
            (match, version, system, event, base),
        )
    db.execute(
        "INSERT INTO tournament_source_ids"
        "(tournament_id,source_system,source_tournament_id,created_at) "
        "VALUES (%s,'ODDSPAPI','303',%s)",
        (tour, base),
    )
    for book, code in zip(
        ODDSPAPI_PLAN_BOOKMAKERS, ("PINNACLE", "1XBET", "BET365")
    ):
        insert_bookmaker_mapping(
            db,
            provider_code="ODDSPAPI",
            provider_bookmaker_key=book,
            mapping_version=1,
            bookmaker_code=code,
            normalization_class="SHARP" if book == "pinnacle+30" else "OFFERED",
            effective_from=base - timedelta(minutes=5),
        )
    fixture = ApprovedFixture(
        match, version, "api-exec-1", "op-exec-1", 303,
        "101", "202", "DIRECT", start, "synthetic official approval",
    )
    now = base + timedelta(minutes=1)
    return fixture, start, now


def _payload(book, start, *, variant="complete"):
    outcome_1 = {"active": True, "price": 2.10}
    outcome_2 = {"active": True, "price": 1.80}
    outcomes = {"121": {"players": {"0": outcome_1}},
                "122": {"players": {"0": outcome_2}}}
    market = {"marketActive": True, "outcomes": outcomes}
    raw_book = {"suspended": False, "bookmakerIsActive": True,
                "markets": {"121": market}}
    if variant == "missing_side":
        del outcomes["122"]
    elif variant == "suspended":
        raw_book["suspended"] = True
    elif variant == "market_inactive":
        market["marketActive"] = False
    elif variant != "complete":
        raise ValueError(variant)
    return {
        "fixtureId": "op-exec-1", "sportId": 12, "tournamentId": 303,
        "participant1Id": "101", "participant2Id": "202",
        "participant1Name": "Executor One", "participant2Name": "Executor Two",
        "startTime": start.isoformat(),
        "bookmakerOdds": {book: raw_book},
    }


def _collect(db, fixture, now, *, fetch_rows, cap=10):
    def fetch(key, **kwargs):
        book = kwargs["bookmaker"]
        ledger = kwargs["ledger"]
        row_id = ledger.reserve(
            endpoint="synthetic-odds", bookmaker=book, chunk_size=1, now=now
        )
        ledger.record(row_id, success=True, http_status=200)
        return now, fetch_rows(book)

    return collect_approved_preissue(
        db, (fixture.match_id,), now, fixtures=[fixture], api_key="synthetic",
        authorization_reference="synthetic", retention_reference="synthetic",
        entitlement_verified=True, verified_remaining=1000,
        ledger_config=OddspapiLedgerConfig(), attempt_cap=OddspapiAttemptCap(cap),
        clock=lambda: now, fetch=fetch,
    )


def test_requested_book_absent_is_not_overwritten_by_missing_or_duplicate(db):
    fixture, start, now = _seed_fixture(db)
    complete = _payload("1xbet", start)

    def rows(book):
        if book == "1xbet":
            return [complete, dict(complete)]
        return []

    report = _collect(db, fixture, now, fetch_rows=rows)
    books = report["fixtures"][fixture.match_id]["books"]
    assert books["pinnacle+30"]["status"] == "REQUESTED_BOOK_ABSENT"
    assert books["1xbet"]["status"] == "MISSING_OR_DUPLICATE_PROVIDER_FIXTURE"
    assert books["bet365"]["status"] == "REQUESTED_BOOK_ABSENT"
    assert report["provider_calls"] == 3
    assert report["qualified"] == 0


def test_delayed_retry_runs_through_actual_executor_and_stays_distinct(db):
    fixture, start, now = _seed_fixture(db)
    first = _collect(db, fixture, now, fetch_rows=lambda book: [])
    item = first["fixtures"][fixture.match_id]
    assert item["status"] == "COLLECTION_ATTEMPTED"
    assert item["acquisition_phase"] == "ORIGINAL_PREISSUE"
    assert item["pending_state"] == "PENDING"
    assert all(b["status"] == "REQUESTED_BOOK_ABSENT" for b in item["books"].values())
    assert _ready(db, fixture, now)
    row = acquisition_pending.pending_for_match(db, fixture.match_id)
    assert row.state == "PENDING" and row.attempt_count == 1

    # The fixture now has an issued forecast target and prediction. Original
    # pre-issue eligibility must remain closed; only the explicit pending retry
    # path may collect the delayed receipt.
    run_id = insert_run(db, as_of=now - timedelta(minutes=5))
    insert_target(db, run_id=run_id, match_id=fixture.match_id)
    assert not _ready(db, fixture, now)
    assert _delayed_retry_ready(db, fixture, now)

    later = now + timedelta(seconds=5)
    second = _collect(
        db, fixture, later,
        fetch_rows=lambda book: [_payload(book, fixture.scheduled_start)],
    )
    item = second["fixtures"][fixture.match_id]
    assert item["acquisition_phase"] == "DELAYED_RETRY"
    assert item["pending_state"] == "CAPTURED"
    assert second["status"] == "COLLECTION_ATTEMPTED_NOT_ORIGINAL_TIME_PROOF"
    assert second["qualified"] == 0
    assert not _ready(db, fixture, later)
    for book in item["books"].values():
        assert book["status"] == "STORED_UNQUALIFIED"
        assert book["two_sided_price_evidence"] is not None
        assert book["two_sided_price_evidence"]["selection_type"] == "OPEN_TWO_SIDED_PAIR"
    row = acquisition_pending.pending_for_match(db, fixture.match_id)
    assert row.state == "CAPTURED"
    assert row.attempt_count == 2
    assert row.last_reason == "DELAYED_CAPTURE_ATTEMPTED"
    assert row.evidence_sha256 and len(row.evidence_sha256) == 64
    assert db.execute("SELECT count(*) FROM decisions").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM odds_snapshots").fetchone()[0] == 6
    assert db.execute(
        "SELECT count(*) FROM prediction_run_targets WHERE match_id=%s",
        (fixture.match_id,),
    ).fetchone()[0] == 1


@pytest.mark.parametrize("variant", ["missing_side", "suspended", "market_inactive"])
def test_stored_unqualified_without_complete_open_pair_never_captures(db, variant):
    fixture, start, now = _seed_fixture(db)
    report = _collect(
        db, fixture, now,
        fetch_rows=lambda book: [_payload(book, start, variant=variant)],
    )
    item = report["fixtures"][fixture.match_id]
    assert item["acquisition_phase"] == "ORIGINAL_PREISSUE"
    assert item["pending_state"] == "PENDING"
    for book in item["books"].values():
        assert book["status"] == "STORED_UNQUALIFIED"
        assert book["two_sided_price_evidence"] is None
        assert book["two_sided_price_evidence_absent_reason"] == (
            "NO_COMPLETE_OPEN_TWO_SIDED_PAIR"
        )
    row = acquisition_pending.pending_for_match(db, fixture.match_id)
    assert row.state == "PENDING"
    assert row.evidence_sha256 is None
    assert row.last_reason == "RAW_STORED_NO_COMPLETE_TWO_SIDED_PRICE"
    assert db.execute("SELECT count(*) FROM raw_odds_observations").fetchone()[0] == 3
    assert db.execute("SELECT count(*) FROM decisions").fetchone()[0] == 0
    assert report["qualified"] == 0


def test_original_preissue_eligibility_remains_closed_for_targeted_fixture(db):
    fixture, start, now = _seed_fixture(db)
    run_id = insert_run(db, as_of=now - timedelta(minutes=5))
    insert_target(db, run_id=run_id, match_id=fixture.match_id)
    assert not _ready(db, fixture, now)
    assert not _delayed_retry_ready(db, fixture, now)

    def forbidden(book):
        raise AssertionError("provider call must not occur without pending retry")

    report = _collect(db, fixture, now, fetch_rows=forbidden)
    assert report["provider_calls"] == 0
    assert report["fixtures"][fixture.match_id]["status"] == (
        "QUARANTINED_OR_ALREADY_TARGETED"
    )
    assert acquisition_pending.pending_for_match(db, fixture.match_id) is None


@pytest.mark.parametrize("terminal", ["INVALIDATED", "EXPIRED", "ABANDONED"])
def test_invalidated_or_expired_pending_offer_is_not_reopened(db, terminal):
    fixture, start, now = _seed_fixture(db)
    deadline = start - timedelta(minutes=30)
    acquisition_pending.record_pending(
        db, match_id=fixture.match_id, deadline=deadline,
        reason="PRICE_UNAVAILABLE", clock=lambda: now,
    )
    acquisition_pending.mark_terminal(
        db, match_id=fixture.match_id, deadline=deadline,
        state=terminal, reason="FIXTURE_REVISION", clock=lambda: now,
    )
    run_id = insert_run(db, as_of=now - timedelta(minutes=5))
    insert_target(db, run_id=run_id, match_id=fixture.match_id)
    assert not _delayed_retry_ready(db, fixture, now)

    def forbidden(book):
        raise AssertionError("invalidated pending row must not be reopened")

    report = _collect(db, fixture, now, fetch_rows=forbidden)
    assert report["provider_calls"] == 0
    assert report["fixtures"][fixture.match_id]["status"] == (
        "QUARANTINED_OR_ALREADY_TARGETED"
    )
    row = acquisition_pending.pending_for_match(db, fixture.match_id)
    assert row.state == terminal and row.evidence_sha256 is None
    assert db.execute("SELECT count(*) FROM odds_snapshots").fetchone()[0] == 0
