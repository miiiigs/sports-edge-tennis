"""Isolated, offline delivery sink for synthetic private-publication cases.

This is the local "Telegram" stand-in required by the January pilot operating
plan: *same fixture, issue, offer and settlement identifiers across dashboard
and Telegram; isolated delivery sink for synthetic cases*.

It is deliberately **not** a Telegram client. It performs no network I/O, reads
no token and cannot reach a real chat. It writes one JSON envelope per
fabrication into a caller-supplied directory, which makes delivery observable,
deterministic and safe to exercise under HALT.

Delivery semantics mirror what the real channel would have to prove:

* idempotent per ``(fixture_id, decision_id)`` - a repeat delivery of the same
  bytes returns the same message id and writes nothing;
* contradictory bytes for an already-delivered ``(fixture_id, decision_id)``
  raise :class:`DeliveryConflict` instead of silently overwriting;
* the returned receipt is externally verifiable evidence, so it can be handed to
  ``forward_evidence_outbox.confirm_delivery`` unchanged.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

REQUIRED_IDENTIFIERS = ("fixture_id", "decision_id", "offer_id")
OPTIONAL_IDENTIFIERS = ("settlement_id", "pick_id")


class DeliveryRejected(ValueError):
    """The envelope is not deliverable; nothing was written."""


class DeliveryConflict(RuntimeError):
    """Different bytes were already delivered for this fixture/decision."""


def payload_sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def message_id(fixture_id: str, decision_id: str, payload_sha256_hex: str) -> str:
    """Deterministic per-message id: same case and bytes -> same id, nothing else.

    Deliberately not payload-only, so two different fixtures can never share a
    delivery identity (which would look like a duplicate private send).
    """
    material = f"{fixture_id}\x00{decision_id}\x00{payload_sha256_hex}".encode()
    return "sink-" + hashlib.sha256(material).hexdigest()[:24]


def _clean_identifier(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DeliveryRejected(f"identifier required: {name}")
    return value.strip()


def normalise_identifiers(identifiers) -> dict:
    if not isinstance(identifiers, dict):
        raise DeliveryRejected("identifiers must be a mapping")
    unknown = set(identifiers) - set(REQUIRED_IDENTIFIERS) - set(OPTIONAL_IDENTIFIERS)
    if unknown:
        raise DeliveryRejected("unknown identifiers: " + ", ".join(sorted(unknown)))
    cleaned = {}
    for name in REQUIRED_IDENTIFIERS:
        cleaned[name] = _clean_identifier(identifiers.get(name), name)
    for name in OPTIONAL_IDENTIFIERS:
        if identifiers.get(name) is not None:
            cleaned[name] = _clean_identifier(identifiers[name], name)
    return cleaned


class IsolatedDeliverySink:
    """A directory-backed delivery sink. One envelope per fixture/decision."""

    def __init__(self, root):
        self.root = Path(root)

    def _path(self, fixture_id: str, decision_id: str) -> Path:
        safe = lambda value: "".join(c if c.isalnum() or c in "-_." else "_" for c in value)
        return self.root / f"{safe(fixture_id)}__{safe(decision_id)}.json"

    def deliver(self, *, payload: bytes, identifiers) -> dict:
        if not isinstance(payload, (bytes, bytearray)) or not payload:
            raise DeliveryRejected("non-empty bytes payload required")
        payload = bytes(payload)
        ids = normalise_identifiers(identifiers)
        sha = payload_sha256(payload)
        mid = message_id(ids["fixture_id"], ids["decision_id"], sha)
        target = self._path(ids["fixture_id"], ids["decision_id"])
        envelope = {
            "schema": "isolated_delivery_v1",
            "message_id": mid,
            "payload_sha256": sha,
            "payload_bytes": len(payload),
            "identifiers": ids,
            "payload": payload.decode("utf-8"),
        }
        encoded = json.dumps(envelope, sort_keys=True, separators=(",", ":"), allow_nan=False)

        if target.exists():
            previous = json.loads(target.read_text(encoding="utf-8"))
            if previous.get("payload_sha256") != sha or previous.get("identifiers") != ids:
                raise DeliveryConflict(
                    "different content already delivered for "
                    f"fixture={ids['fixture_id']} decision={ids['decision_id']}"
                )
            return self._receipt(previous, target, already_delivered=True)

        self.root.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(dir=str(self.root), prefix=".pending-", suffix=".json")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(encoded)
            os.replace(temp_name, target)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise
        return self._receipt(json.loads(target.read_text(encoding="utf-8")), target,
                             already_delivered=False)

    def _receipt(self, envelope: dict, path: Path, *, already_delivered: bool) -> dict:
        return {
            "message_id": envelope["message_id"],
            "payload_sha256": envelope["payload_sha256"],
            "identifiers": envelope["identifiers"],
            "path": str(path),
            "already_delivered": already_delivered,
            "evidence": confirmation_evidence(envelope["message_id"], envelope["payload_sha256"]),
        }

    def receipts(self) -> list[dict]:
        if not self.root.exists():
            return []
        return [json.loads(path.read_text(encoding="utf-8"))
                for path in sorted(self.root.glob("*.json"))]

    def duplicate_message_ids(self) -> list[str]:
        seen, duplicated = set(), []
        for envelope in self.receipts():
            if envelope["message_id"] in seen and envelope["message_id"] not in duplicated:
                duplicated.append(envelope["message_id"])
            seen.add(envelope["message_id"])
        return duplicated


def confirmation_evidence(message_id_value: str, payload_sha256_hex: str) -> str:
    """Externally verifiable evidence string for ``confirm_delivery``."""
    if not message_id_value.startswith("sink-") or len(payload_sha256_hex) != 64:
        raise DeliveryRejected("sink receipt required")
    return f"ISOLATED_SINK message_id={message_id_value} payload_sha256={payload_sha256_hex}"
