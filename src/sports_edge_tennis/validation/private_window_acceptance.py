"""Private 24-hour acceptance of independently frozen due-target exports.

Extends Brian's check_window.py interchange schema with an external digest and
row-level missing/extra identity evidence. The digest authenticates the bytes
against the supplied reference, not the independence or authority of its owner.
No supplier calls, database writes or publication permissions.
"""
from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json


AGENTS = ("A1", "A2", "A3")
KEYS = ("slot", "fixture", "version", "player1", "player2", "cutoff")
SCOPE = ("build", "config", "policy", "witness")


def _clock(value):
    if not isinstance(value, str):
        raise ValueError("clock must be an ISO timestamp")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("clock must be timezone-aware")
    return dt.astimezone(UTC)


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing identity or scope")
    return value


def _key(row):
    key = tuple(_text(row[k]) for k in KEYS)
    if key[3] == key[4]:
        raise ValueError("same player on both sides")
    return (_clock(key[0]).isoformat(), *key[1:5], _clock(key[5]).isoformat())


def _differences(expected, observed):
    return {
        "missing": [{"identity": list(k), "count": n}
                    for k, n in sorted((expected - observed).items())],
        "unexpected": [{"identity": list(k), "count": n}
                       for k, n in sorted((observed - expected).items())],
    }


def review_private_window(expected_bytes: bytes, observed_bytes: bytes, *,
                          witnessed_expected_sha256: str) -> dict:
    if sha256(expected_bytes).hexdigest() != witnessed_expected_sha256:
        raise ValueError("frozen reference digest mismatch")
    expected, observed = json.loads(expected_bytes), json.loads(observed_bytes)
    start = _clock(expected["start"])
    if any((start.minute, start.second, start.microsecond)):
        raise ValueError("reference must start on a UTC hour")
    slots = [(start + timedelta(hours=i)).isoformat() for i in range(24)]
    if [_clock(s).isoformat() for s in expected["slots"]] != slots:
        raise ValueError("reference must contain exactly 24 ordered UTC starts")
    faults = []
    if any(_text(expected[k]) != observed.get(k) for k in SCOPE):
        faults.append("SCOPE_MISMATCH")
    hours = observed["hours"]
    expected_hours = Counter((s,) for s in slots)
    actual_hours = Counter((_clock(r["slot"]).isoformat(),) for r in hours)
    diffs = {"hours": _differences(expected_hours, actual_hours)}
    incomplete = [
        {"slot": r["slot"], "state": r.get("state"), "source": r.get("source")}
        for r in hours if r.get("state") != "COMPLETE" or r.get("source") != "KNOWN"
    ]
    if incomplete:
        faults.append("INCOMPLETE_HOUR")
    if any(r.get("halt") is not True or type(r.get("public_sends")) is not int
           or r["public_sends"] != 0 for r in hours):
        faults.append("PUBLICATION_UNVERIFIED")
    due = Counter(_key(r) for r in expected["due"])
    logical = Counter((k[0], k[1]) for k in due)
    if any(k[0] not in slots or n != 1 for k, n in due.items()) or any(
        n != 1 for n in logical.values()
    ):
        raise ValueError("ambiguous frozen target population")
    if not due:
        faults.append("NO_EXERCISED_TARGET")
    diffs["targets"] = _differences(due, Counter(_key(r) for r in observed["targets"]))
    agent_expected = Counter(k + (agent,) for k in due for agent in AGENTS)
    agent_actual = Counter(_key(r) + (_text(r["agent"]),) for r in observed["agents"])
    diffs["agents"] = _differences(agent_expected, agent_actual)
    diffs["manager"] = _differences(due, Counter(_key(r) for r in observed["manager"]))
    invalid = []
    for group, yes, no in (("agents", "FORECAST", "ABSTAIN"),
                           ("manager", "SELECT", "NO_BET")):
        for row in observed[group]:
            status = row.get("outcome")
            reason = row.get("reason")
            if status not in (yes, no) or (
                status == no and (not isinstance(reason, str) or not reason.strip())
            ):
                invalid.append({"group": group, "identity": list(_key(row)),
                                "outcome": status})
    if invalid:
        faults.append("INVALID_OUTCOME")
    for group, diff in diffs.items():
        if diff["missing"] or diff["unexpected"]:
            faults.append(group.upper() + "_MEMBERSHIP")
    return {
        "status": "STRUCTURE_PASS" if not faults else "INCOMPLETE",
        "faults": sorted(set(faults)),
        "expected_sha256": witnessed_expected_sha256,
        "observed_sha256": sha256(observed_bytes).hexdigest(),
        "expected_hours": 24,
        "observed_hour_rows": len(hours),
        "expected_targets": len(due),
        "observed_target_rows": len(observed["targets"]),
        "incomplete_hours": incomplete,
        "invalid_outcomes": invalid,
        "differences": diffs,
        "reference_independence_verified": False,
        "publication_authorized": False,
    }
