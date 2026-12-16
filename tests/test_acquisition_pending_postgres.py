"""Durable pending-acquisition projection on real PostgreSQL."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from sports_edge_tennis.live import acquisition_pending as pending
from tests.abstention_helpers import insert_match

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
DEADLINE = NOW + timedelta(hours=2)


def _match(db) -> int:
    return insert_match(db)


def test_pending_is_recorded_and_retries_increment_the_same_row(db):
    match_id = _match(db)
    first = pending.record_pending(db, match_id=match_id, deadline=DEADLINE,
                                   reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    second = pending.record_pending(db, match_id=match_id, deadline=DEADLINE,
                                    reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    assert first.state == "PENDING" and second.state == "PENDING"
    assert second.attempt_count == 2
    assert db.execute("SELECT count(*) FROM acquisition_pending").fetchone()[0] == 1


def test_unavailable_price_creates_no_actionable_selection(db):
    match_id = _match(db)
    pending.record_pending(db, match_id=match_id, deadline=DEADLINE,
                           reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    assert db.execute("SELECT count(*) FROM decisions").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM odds_snapshots").fetchone()[0] == 0


def test_capture_requires_an_evidence_digest(db):
    match_id = _match(db)
    pending.record_pending(db, match_id=match_id, deadline=DEADLINE,
                           reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    with pytest.raises(ValueError, match="sha256"):
        pending.mark_captured(db, match_id=match_id, deadline=DEADLINE,
                              evidence_sha256="short", clock=lambda: NOW)
    pending.mark_captured(db, match_id=match_id, deadline=DEADLINE,
                          evidence_sha256="a" * 64, clock=lambda: NOW)
    row = pending.pending_for_match(db, match_id)
    assert row.state == "CAPTURED" and row.evidence_sha256 == "a" * 64


def test_expiry_and_invalidation_are_terminal(db):
    match_id = _match(db)
    pending.record_pending(db, match_id=match_id, deadline=DEADLINE,
                           reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    assert pending.expire_due(db, clock=lambda: DEADLINE + timedelta(seconds=1)) == 1
    assert pending.pending_for_match(db, match_id).state == "EXPIRED"

    other = _match(db)
    pending.record_pending(db, match_id=other, deadline=DEADLINE,
                           reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    pending.mark_terminal(db, match_id=other, deadline=DEADLINE,
                          state="INVALIDATED", reason="FIXTURE_REVISION", clock=lambda: NOW)
    assert pending.pending_for_match(db, other).state == "INVALIDATED"
    assert pending.eligible_pending(db, clock=lambda: NOW) == ()


def test_eligible_pending_excludes_past_deadlines(db):
    live = _match(db)
    stale = _match(db)
    pending.record_pending(db, match_id=live, deadline=DEADLINE,
                           reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    pending.record_pending(db, match_id=stale, deadline=NOW - timedelta(minutes=1),
                           reason="PRICE_UNAVAILABLE", clock=lambda: NOW - timedelta(hours=1))
    eligible = pending.eligible_pending(db, clock=lambda: NOW)
    assert [row.match_id for row in eligible] == [live]


def test_concurrent_workers_share_one_pending_row(db, migrated_postgres):
    match_id = _match(db)
    pending.record_pending(db, match_id=match_id, deadline=DEADLINE,
                           reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    with psycopg.connect(migrated_postgres, autocommit=True) as other:
        pending.record_pending(other, match_id=match_id, deadline=DEADLINE,
                               reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    assert db.execute("SELECT count(*) FROM acquisition_pending").fetchone()[0] == 1
    assert pending.pending_for_match(db, match_id).attempt_count == 2


def test_projection_reports_every_state(db):
    captured = _match(db)
    waiting = _match(db)
    pending.record_pending(db, match_id=captured, deadline=DEADLINE,
                           reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    pending.mark_captured(db, match_id=captured, deadline=DEADLINE,
                          evidence_sha256="b" * 64, clock=lambda: NOW)
    pending.record_pending(db, match_id=waiting, deadline=DEADLINE,
                           reason="PRICE_UNAVAILABLE", clock=lambda: NOW)
    assert pending.projection(db) == {"CAPTURED": 1, "PENDING": 1}
