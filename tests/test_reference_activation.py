from __future__ import annotations

import pytest

from sports_edge_tennis.live.orchestrator import _reference_activation
from sports_edge_tennis.runner.contracts import RunnerRequestError


class _MissingTableConnection:
    def execute(self, _sql):
        return self

    def fetchone(self):
        return (None,)


def test_default_activation_keeps_existing_content_guard(monkeypatch):
    monkeypatch.delenv("TENNIS_REFERENCE_GUARD", raising=False)
    monkeypatch.delenv("TENNIS_REFERENCE_RECOVERY_EPOCH", raising=False)
    monkeypatch.delenv("TENNIS_AGENT2_EVIDENCE_CAPTURE", raising=False)
    monkeypatch.delenv("TENNIS_AGENT2_EVIDENCE_REVISION", raising=False)
    assert _reference_activation(None) == ("content", None, None)


def test_revision_guard_requires_epoch(monkeypatch):
    monkeypatch.setenv("TENNIS_REFERENCE_GUARD", "revision")
    monkeypatch.delenv("TENNIS_REFERENCE_RECOVERY_EPOCH", raising=False)
    with pytest.raises(RunnerRequestError, match="RECOVERY_EPOCH"):
        _reference_activation(_MissingTableConnection())


def test_revision_guard_fails_closed_without_migration_0029(monkeypatch):
    monkeypatch.setenv("TENNIS_REFERENCE_GUARD", "revision")
    monkeypatch.setenv("TENNIS_REFERENCE_RECOVERY_EPOCH", "epoch-1")
    with pytest.raises(RunnerRequestError, match="migration 0029"):
        _reference_activation(_MissingTableConnection())


def test_capture_requires_full_revision_and_migration_0027(monkeypatch):
    monkeypatch.setenv("TENNIS_REFERENCE_RECOVERY_EPOCH", "epoch-1")
    monkeypatch.setenv("TENNIS_AGENT2_EVIDENCE_CAPTURE", "1")
    monkeypatch.setenv("TENNIS_AGENT2_EVIDENCE_REVISION", "not-a-sha")
    with pytest.raises(RunnerRequestError, match="40-character"):
        _reference_activation(_MissingTableConnection())

    monkeypatch.setenv("TENNIS_AGENT2_EVIDENCE_REVISION", "a" * 40)
    with pytest.raises(RunnerRequestError, match="migration 0027"):
        _reference_activation(_MissingTableConnection())


def test_partial_evidence_configuration_is_rejected(monkeypatch):
    monkeypatch.setenv("TENNIS_AGENT2_EVIDENCE_REVISION", "a" * 40)
    monkeypatch.delenv("TENNIS_AGENT2_EVIDENCE_CAPTURE", raising=False)
    with pytest.raises(RunnerRequestError, match="CAPTURE is not 1"):
        _reference_activation(None)


def test_committed_schema_activates_both_controls(db, monkeypatch):
    monkeypatch.setenv("TENNIS_REFERENCE_GUARD", "revision")
    monkeypatch.setenv("TENNIS_REFERENCE_RECOVERY_EPOCH", "release-epoch-1")
    monkeypatch.setenv("TENNIS_AGENT2_EVIDENCE_CAPTURE", "1")
    monkeypatch.setenv("TENNIS_AGENT2_EVIDENCE_REVISION", "b" * 40)
    assert _reference_activation(db) == ("revision", "release-epoch-1", "b" * 40)


def test_run_slate_passes_activation_to_the_runner(db, monkeypatch):
    from types import SimpleNamespace

    from sports_edge_tennis.live import orchestrator

    captured = {}

    def fake_runner(conn, request, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(prediction_run_id=1)

    monkeypatch.setattr(orchestrator, "ensure_agent_config_versions_v1", lambda conn: None)
    monkeypatch.setattr(
        orchestrator,
        "select_manager_policy_version",
        lambda conn, policy_version: SimpleNamespace(manager_policy_version_id=7),
    )
    monkeypatch.setattr(orchestrator, "run_full_slate", fake_runner)
    monkeypatch.setenv("TENNIS_REFERENCE_GUARD", "revision")
    monkeypatch.setenv("TENNIS_REFERENCE_RECOVERY_EPOCH", "release-epoch-2")
    monkeypatch.setenv("TENNIS_AGENT2_EVIDENCE_CAPTURE", "1")
    monkeypatch.setenv("TENNIS_AGENT2_EVIDENCE_REVISION", "c" * 40)

    from datetime import UTC, datetime

    orchestrator._run_slate(db, (), datetime.now(UTC))
    assert captured == {
        "reference_recovery_epoch": "release-epoch-2",
        "agent2_evidence_revision": "c" * 40,
        "reference_guard": "revision",
    }
