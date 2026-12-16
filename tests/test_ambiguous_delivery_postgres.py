"""Ambiguous delivery: transport accepts the message, then the acknowledgment is lost.

Uses the real outbox service (``claim_delivery`` / ``confirm_delivery``) and an
isolated transport sink. The sink plays the external chat: it records what it
received, and the transport then raises, so the application cannot know whether the
send happened. The tests prove the three required outcomes:

* the uncertainty marker is committed *before* the transport runs, and survives a
  restart (new connection);
* when reconciliation finds the message, the attempt is recorded as reconciled and
  nothing is resent;
* when reconciliation cannot establish delivery, the state stays
  DELIVERY_UNCERTAIN and every retry is refused (fail closed, no blind send).

No network, no token, no production row.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from sports_edge_tennis.validation.forward_evidence_outbox import (
    claim_delivery,
    confirm_delivery,
)
from sports_edge_tennis.validation.isolated_delivery_sink import IsolatedDeliverySink
from tests.abstention_helpers import insert_match, insert_run, insert_target

VERSION = "ambiguous-delivery-rehearsal"
CHANNEL = "TELEGRAM"


class AckLostTransport:
    """Writes to the sink, then loses the acknowledgment."""

    def __init__(self, sink: IsolatedDeliverySink, *, write: bool):
        self.sink = sink
        self.write = write
        self.attempts = 0

    def send(self, payload: bytes, identifiers: dict) -> None:
        self.attempts += 1
        if self.write:
            self.sink.deliver(payload=payload, identifiers=identifiers)
        raise TimeoutError("acknowledgment lost after transmission")


def _seed_original(conn) -> tuple[int, bytes, str]:
    match_id = insert_match(conn)
    run_id = insert_run(conn, as_of=datetime.now(UTC))
    insert_target(conn, run_id=run_id, match_id=match_id)
    freeze = b'{"candidate":"A"}'
    conn.execute(
        """INSERT INTO forward_experiment_freezes (experiment_version, freeze_bytes, freeze_sha256)
           VALUES (%s, %s, encode(sha256(%s), 'hex'))""",
        (VERSION, freeze, freeze))
    payload = json.dumps({"canonical_match_id": match_id, "decision": 1},
                         sort_keys=True).encode()
    conn.execute(
        """INSERT INTO forward_originals
               (experiment_version, match_id, prediction_run_id, payload, payload_sha256, issued_at)
           VALUES (%s, %s, %s, %s, encode(sha256(%s), 'hex'), %s)""",
        (VERSION, match_id, run_id, payload, payload, datetime.now(UTC)))
    # The application enqueues the Telegram event explicitly; nothing does it
    # automatically, so the channel starts PENDING only after that decision.
    conn.execute(
        """INSERT INTO forward_delivery_events
               (experiment_version, match_id, channel, state)
           VALUES (%s, %s, 'TELEGRAM', 'PENDING')""",
        (VERSION, match_id))
    return match_id, payload, ""


def _identifiers(match_id: int) -> dict:
    return {"fixture_id": str(match_id), "decision_id": "d-1",
            "offer_id": f"BOOK:{match_id}:MATCH_WINNER:1"}


def _state(conn, match_id: int) -> list[str]:
    return [r[0] for r in conn.execute(
        """SELECT state FROM forward_delivery_events
           WHERE experiment_version=%s AND match_id=%s AND channel=%s
           ORDER BY event_id""", (VERSION, match_id, CHANNEL)).fetchall()]


def test_ack_loss_with_confirmed_delivery_is_reconciled_not_resent(db, migrated_postgres, tmp_path):
    match_id, payload, _ = _seed_original(db)
    sink = IsolatedDeliverySink(tmp_path / "transport")
    transport = AckLostTransport(sink, write=True)

    claimed_payload, sha = claim_delivery(db, VERSION, match_id, CHANNEL)
    assert claimed_payload == payload
    assert _state(db, match_id) == ["PENDING", "DELIVERY_UNCERTAIN"]

    with pytest.raises(TimeoutError):
        transport.send(claimed_payload, _identifiers(match_id))

    # The external store has the message even though the application saw an error.
    receipts = sink.receipts()
    assert len(receipts) == 1
    assert receipts[0]["payload_sha256"] == sha

    # A restart sees the same uncertainty and must not resend by itself.
    with psycopg.connect(migrated_postgres, autocommit=True) as restarted:
        assert claim_delivery(restarted, VERSION, match_id, CHANNEL) is None
        assert _state(restarted, match_id) == ["PENDING", "DELIVERY_UNCERTAIN"]

        confirm_delivery(restarted, VERSION, match_id, CHANNEL, state="RECONCILED",
                         evidence=f"independent receipt {receipts[0]['message_id']}")
        assert _state(restarted, match_id) == ["PENDING", "DELIVERY_UNCERTAIN", "RECONCILED"]
        assert claim_delivery(restarted, VERSION, match_id, CHANNEL) is None

    assert transport.attempts == 1
    assert len(sink.receipts()) == 1


def test_ack_loss_without_evidence_stays_uncertain_and_fails_closed(db, tmp_path):
    match_id, payload, _ = _seed_original(db)
    sink = IsolatedDeliverySink(tmp_path / "transport-empty")
    transport = AckLostTransport(sink, write=False)

    claim_delivery(db, VERSION, match_id, CHANNEL)
    with pytest.raises(TimeoutError):
        transport.send(payload, _identifiers(match_id))

    assert sink.receipts() == []
    assert _state(db, match_id) == ["PENDING", "DELIVERY_UNCERTAIN"]
    # No evidence of delivery: the state must not be silently resolved and the
    # channel must not be re-claimed.
    assert claim_delivery(db, VERSION, match_id, CHANNEL) is None
    with pytest.raises(ValueError, match="confirmation evidence required"):
        confirm_delivery(db, VERSION, match_id, CHANNEL, state="DELIVERED",
                         evidence="  ")
    assert _state(db, match_id) == ["PENDING", "DELIVERY_UNCERTAIN"]


def test_two_workers_cannot_both_claim_the_same_delivery(db, migrated_postgres):
    match_id, _, _ = _seed_original(db)
    first = claim_delivery(db, VERSION, match_id, CHANNEL)
    assert first is not None

    with psycopg.connect(migrated_postgres, autocommit=True) as second:
        assert claim_delivery(second, VERSION, match_id, CHANNEL) is None

    assert _state(db, match_id) == ["PENDING", "DELIVERY_UNCERTAIN"]
