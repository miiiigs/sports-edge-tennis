"""Unit guards for the 13 December evidence tooling.

These tests do not touch a database or a provider. They pin the safety boundary
(no non-loopback DSN) and the determinism of the generated identifiers so a
future edit cannot silently point the evidence tools at production.
"""
from __future__ import annotations

import json

import pytest

from ops.validation.integrated_candidate_baseline_probe_20261213 import (
    _assert_loopback,
    _deployment,
)
from ops.validation.p3_agent3_fixture_roster_20261213 import (
    COLUMNS,
    _assert_local,
    _sha256_json,
)


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://postgres@127.0.0.1:55441/railway_restore",
        "postgresql://postgres@localhost:55441/tennis_test",
        "postgresql://t@[::1]:55441/tennis_test",
    ],
)
def test_roster_tool_accepts_only_loopback(dsn):
    _assert_local(dsn)


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://postgres@proxy.rlwy.net:5432/railway",
        "postgresql://postgres@containers-us-west.railway.app/railway",
        "postgresql://postgres@10.0.0.5/railway",
    ],
)
def test_roster_tool_rejects_remote_hosts(dsn):
    with pytest.raises(SystemExit):
        _assert_local(dsn)


def test_baseline_probe_rejects_remote_hosts():
    with pytest.raises(SystemExit):
        _assert_loopback("postgresql://postgres@proxy.rlwy.net:5432/railway")
    _assert_loopback("postgresql://postgres@127.0.0.1/tennis_test")


def test_membership_hash_is_deterministic_and_order_sensitive():
    assert _sha256_json([1, 2, 3]) == _sha256_json([1, 2, 3])
    assert _sha256_json([1, 2, 3]) != _sha256_json([3, 2, 1])
    assert len(_sha256_json([1, 2, 3])) == 64


def test_roster_columns_unique_and_complete():
    assert len(COLUMNS) == len(set(COLUMNS))
    for required in (
        "match_id",
        "a3_status",
        "a3_reason",
        "manager_status",
        "manager_reason",
        "outcome_status",
    ):
        assert required in COLUMNS


def test_deployment_probe_reads_latest_success_without_secrets(tmp_path):
    payload = [
        {"id": "old", "status": "FAILED", "createdAt": "2026-12-01T00:00:00Z", "meta": {}},
        {
            "id": "new",
            "status": "SUCCESS",
            "createdAt": "2026-12-11T22:04:27.107Z",
            "meta": {
                "commitHash": "ff810f04d725fe7c98ddf246c6e847ad29778d84",
                "imageDigest": "sha256:1691ae62",
                "cronSchedule": "0 * * * *",
                "branch": "release/dec11-integrated-candidate",
            },
        },
    ]
    path = tmp_path / "deployments.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    deployed = _deployment(path)
    assert deployed is not None
    assert deployed["deployment_id"] == "new"
    assert deployed["commit"] == "ff810f04d725fe7c98ddf246c6e847ad29778d84"
    assert deployed["image_digest"] == "sha256:1691ae62"
    assert deployed["cron"] == "0 * * * *"
    assert "token" not in json.dumps(deployed).lower()
