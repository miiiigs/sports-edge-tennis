"""One authorisation envelope for both acquisition bindings.

Proves the shared rules the approved-manifest path and the runtime seam must obey:
single claim, expiry, attempt-cap bounding, and executor injection.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from sports_edge_tennis.live.acquisition_runtime import (
    Authorisation, BoundedAttemptCap, authorisation_block_reason,
)
from sports_edge_tennis.live.oddspapi_ledger import OddspapiAttemptCap
from sports_edge_tennis.live.preissue_manifest import bind_collector, load_manifest

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def _manifest(path, *, expires_in=timedelta(minutes=30), max_attempts=2, remaining=40):
    payload = {
        "version": "APPROVED_PREISSUE_MANIFEST_V1",
        "authorization_reference": "AUTH-1",
        "retention_reference": "RET-1",
        "allowance_reference": "ALLOW-1",
        "allowance_observed_at": (NOW - timedelta(minutes=5)).isoformat(),
        "verified_remaining": remaining,
        "expires_at": (NOW + expires_in).isoformat(),
        "max_attempts": max_attempts,
        "fixtures": [{
            "match_id": 1, "match_version_id": 1, "api_tennis_id": "a1",
            "oddspapi_id": "o1", "tournament_id": 10, "provider_player_1": "p1",
            "provider_player_2": "p2", "orientation": "DIRECT",
            "scheduled_start": (NOW + timedelta(hours=4)).isoformat(),
            "approval_reference": "APPROVED-1",
        }],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


class FakeCollect:
    def __init__(self, *, take_times=0):
        self.calls = 0
        self.take_times = take_times
        self.remaining_seen = None

    def __call__(self, conn, ids, cutoff, *, authorization_reference,
                 retention_reference, entitlement_verified, verified_remaining,
                 attempt_cap, clock, fixtures=None, api_key=None, ledger_config=None):
        self.calls += 1
        self.remaining_seen = attempt_cap.remaining
        for _ in range(self.take_times):
            attempt_cap.take()
        return {"status": "CAPTURED_SIMULATED", "provider_calls": self.take_times,
                "qualified": 0, "authorization": authorization_reference,
                "retention": retention_reference, "entitlement": entitlement_verified,
                "verified_remaining": verified_remaining}


def _private_dir(path):
    """POSIX requires 0700 evidence directories; Windows ACLs are operator-verified."""
    path.mkdir(mode=0o700, exist_ok=True)
    path.chmod(0o700)
    return path


def _bind(tmp_path, manifest, collect, *, cap=5, clock=lambda: NOW):
    directory = _private_dir(tmp_path / "evidence")
    return bind_collector(manifest, directory=directory, api_key="k",
                          ledger_config=None,
                          attempt_cap=OddspapiAttemptCap(cap), clock=clock,
                          collect=collect)


def test_manifest_rejects_expired_allowance(tmp_path):
    path = _manifest(tmp_path / "m.json", expires_in=timedelta(minutes=-1))
    with pytest.raises(ValueError, match="expired or future"):
        load_manifest(path, now=NOW)


def test_duplicate_claim_cannot_start_a_second_execution(tmp_path):
    manifest = load_manifest(_manifest(tmp_path / "m.json"), now=NOW)
    collect = FakeCollect()
    _bind(tmp_path, manifest, collect)
    with pytest.raises(FileExistsError):
        _bind(tmp_path, manifest, collect)
    assert collect.calls == 0


def test_expired_manifest_executes_nothing(tmp_path):
    manifest = load_manifest(_manifest(tmp_path / "m.json"), now=NOW)
    collect = FakeCollect()
    callback = _bind(tmp_path, manifest, collect,
                     clock=lambda: NOW + timedelta(hours=1))
    report = callback(None, (1,), NOW)
    assert report["status"] == "BLOCKED_EXPIRED_OR_EXHAUSTED"
    assert report["provider_calls"] == 0
    assert collect.calls == 0


def test_attempt_cap_is_bounded_by_the_manifest(tmp_path):
    manifest = load_manifest(_manifest(tmp_path / "m.json", max_attempts=1), now=NOW)
    collect = FakeCollect(take_times=2)
    callback = _bind(tmp_path, manifest, collect, cap=5)
    from sports_edge_tennis.live.oddspapi_ledger import OddspapiBudgetExceeded

    with pytest.raises(OddspapiBudgetExceeded):
        callback(None, (1,), NOW)
    assert collect.calls == 1


def test_executor_receives_references_and_a_bounded_cap(tmp_path):
    manifest = load_manifest(_manifest(tmp_path / "m.json", max_attempts=2), now=NOW)
    collect = FakeCollect(take_times=1)
    callback = _bind(tmp_path, manifest, collect, cap=5)
    report = callback(None, (1,), NOW)
    assert report["status"] == "CAPTURED_SIMULATED"
    assert report["authorization"] == "AUTH-1"
    assert report["retention"] == "RET-1"
    assert report["entitlement"] is True
    assert collect.remaining_seen == 2
    assert report["verified_remaining"] == 40


def test_shared_cap_is_consumed_across_callbacks(tmp_path):
    manifest = load_manifest(_manifest(tmp_path / "m.json", max_attempts=2), now=NOW)
    collect = FakeCollect(take_times=1)
    cap = OddspapiAttemptCap(5)
    directory = _private_dir(tmp_path / "shared")
    callback = bind_collector(manifest, directory=directory, api_key="k",
                              ledger_config=None, attempt_cap=cap, clock=lambda: NOW,
                              collect=collect)
    callback(None, (1,), NOW)
    callback(None, (1,), NOW)
    assert cap.used == 2
    report = callback(None, (1,), NOW)
    assert report["status"] == "BLOCKED_EXPIRED_OR_EXHAUSTED"


def test_authorisation_rejects_invalid_limits():
    with pytest.raises(ValueError, match="max_attempts"):
        Authorisation("a", "r", "l", NOW, NOW + timedelta(hours=1), 9, 40)
    with pytest.raises(ValueError, match="timezone-aware"):
        Authorisation("a", "r", "l", datetime(2026, 12, 14), NOW, 1, 40)


def test_block_reason_is_shared_and_explicit():
    auth = Authorisation("a", "r", "l", NOW, NOW + timedelta(hours=1), 2, 40)
    assert authorisation_block_reason(auth, now=NOW, used=0) is None
    assert authorisation_block_reason(auth, now=NOW + timedelta(hours=2), used=0)
    assert authorisation_block_reason(auth, now=NOW, used=2)
