"""Isolated delivery sink controls: identifier parity, idempotency, no network.

The sink stands in for the private Telegram channel during synthetic cases. These
tests prove the properties the operating plan requires without any network call,
token, supplier traffic or production row.
"""
import json
from pathlib import Path

import pytest

from sports_edge_tennis.validation.isolated_delivery_sink import (
    DeliveryConflict, DeliveryRejected, IsolatedDeliverySink, confirmation_evidence,
    message_id, normalise_identifiers, payload_sha256,
)

PAYLOAD = b'{"canonical_match_id":134063,"side":1,"decimal_price":"1.870"}'


def _ids(**overrides):
    identifiers = {
        "fixture_id": "134063",
        "decision_id": "9f1c",
        "offer_id": "b365:134063:MATCH_WINNER:1",
        "settlement_id": "settle-77",
    }
    identifiers.update(overrides)
    return identifiers


def test_first_delivery_returns_externally_verifiable_receipt(tmp_path):
    sink = IsolatedDeliverySink(tmp_path)
    receipt = sink.deliver(payload=PAYLOAD, identifiers=_ids())
    sha = payload_sha256(PAYLOAD)
    assert receipt["payload_sha256"] == sha
    assert receipt["message_id"] == message_id("134063", "9f1c", sha)
    assert receipt["already_delivered"] is False
    assert receipt["evidence"] == confirmation_evidence(receipt["message_id"], sha)
    assert receipt["evidence"].startswith("ISOLATED_SINK message_id=sink-")


def test_repeat_delivery_is_idempotent_and_writes_nothing_new(tmp_path):
    sink = IsolatedDeliverySink(tmp_path)
    first = sink.deliver(payload=PAYLOAD, identifiers=_ids())
    second = sink.deliver(payload=PAYLOAD, identifiers=_ids())
    assert second["message_id"] == first["message_id"]
    assert second["already_delivered"] is True
    assert len(sink.receipts()) == 1
    assert sink.duplicate_message_ids() == []


def test_conflicting_content_for_same_fixture_decision_is_refused(tmp_path):
    sink = IsolatedDeliverySink(tmp_path)
    sink.deliver(payload=PAYLOAD, identifiers=_ids())
    with pytest.raises(DeliveryConflict, match="different content already delivered"):
        sink.deliver(payload=PAYLOAD + b" ", identifiers=_ids())
    assert len(sink.receipts()) == 1


def test_changed_identifiers_for_delivered_bytes_are_refused(tmp_path):
    sink = IsolatedDeliverySink(tmp_path)
    sink.deliver(payload=PAYLOAD, identifiers=_ids())
    with pytest.raises(DeliveryConflict):
        sink.deliver(payload=PAYLOAD, identifiers=_ids(offer_id="pinnacle:134063:ML:1"))


def test_identifiers_survive_verbatim_for_dashboard_parity(tmp_path):
    sink = IsolatedDeliverySink(tmp_path)
    identifiers = _ids(settlement_id="s-1", pick_id="pick-4")
    sink.deliver(payload=PAYLOAD, identifiers=identifiers)
    stored = sink.receipts()[0]["identifiers"]
    assert stored == identifiers
    assert stored["fixture_id"] == "134063"
    assert stored["offer_id"] == "b365:134063:MATCH_WINNER:1"


def test_settlement_identifier_is_optional_at_publication(tmp_path):
    sink = IsolatedDeliverySink(tmp_path)
    receipt = sink.deliver(
        payload=PAYLOAD,
        identifiers={k: v for k, v in _ids().items() if k != "settlement_id"},
    )
    assert "settlement_id" not in receipt["identifiers"]


@pytest.mark.parametrize("missing", ["fixture_id", "decision_id", "offer_id"])
def test_missing_required_identifier_writes_nothing(tmp_path, missing):
    sink = IsolatedDeliverySink(tmp_path)
    identifiers = _ids()
    identifiers.pop(missing)
    with pytest.raises(DeliveryRejected, match=missing):
        sink.deliver(payload=PAYLOAD, identifiers=identifiers)
    assert sink.receipts() == []


def test_unknown_identifier_is_rejected_rather_than_dropped(tmp_path):
    sink = IsolatedDeliverySink(tmp_path)
    with pytest.raises(DeliveryRejected, match="unknown identifiers"):
        sink.deliver(payload=PAYLOAD, identifiers=_ids(telegram_chat="@private"))
    assert sink.receipts() == []


@pytest.mark.parametrize("payload", [b"", None, "text", 0])
def test_non_bytes_or_empty_payload_is_refused(tmp_path, payload):
    sink = IsolatedDeliverySink(tmp_path)
    with pytest.raises(DeliveryRejected, match="non-empty bytes payload required"):
        sink.deliver(payload=payload, identifiers=_ids())


def test_envelope_is_recorded_deterministically(tmp_path):
    sink = IsolatedDeliverySink(tmp_path)
    receipt = sink.deliver(payload=PAYLOAD, identifiers=_ids())
    written = json.loads(Path(receipt["path"]).read_text(encoding="utf-8"))
    assert written["schema"] == "isolated_delivery_v1"
    assert written["payload_bytes"] == len(PAYLOAD)
    assert written["payload"] == PAYLOAD.decode()


def test_separate_fixtures_do_not_collide(tmp_path):
    sink = IsolatedDeliverySink(tmp_path)
    first = sink.deliver(payload=PAYLOAD, identifiers=_ids())
    second = sink.deliver(payload=PAYLOAD, identifiers=_ids(fixture_id="134064"))
    assert first["message_id"] != second["message_id"]
    assert len(sink.receipts()) == 2
    assert sink.duplicate_message_ids() == []


def test_normalise_identifiers_strips_surrounding_whitespace():
    assert normalise_identifiers({"fixture_id": " 1 ", "decision_id": "d", "offer_id": "o"}) == {
        "fixture_id": "1", "decision_id": "d", "offer_id": "o",
    }


def test_sink_performs_no_network_io(monkeypatch, tmp_path):
    import socket

    def explode(*args, **kwargs):
        raise AssertionError("sink attempted network access")

    monkeypatch.setattr(socket, "socket", explode)
    monkeypatch.setattr(socket, "create_connection", explode)
    sink = IsolatedDeliverySink(tmp_path)
    assert sink.deliver(payload=PAYLOAD, identifiers=_ids())["message_id"]
