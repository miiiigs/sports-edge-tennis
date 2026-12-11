"""Acceptance for the fail-closed publication HALT gate.

Publication control is fail-closed: with no control event, publication is
blocked (an explicit operator ENABLE is required to publish). The release gate
still requires the latest control action to be HALT, so an empty history must be
reported as a failure rather than as a pass.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from sports_edge_tennis.publication_control import (
    enable_publication,
    halt_publication,
    load_publication_control_state,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "ops" / "validation" / "publication_halt_verification.py"


def _run(dsn: str, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--dsn", dsn, "--json", *extra],
        capture_output=True,
        text=True,
        check=False,
    )


def test_empty_control_history_is_reported_as_fail_closed(db, postgres_dsn):
    state = load_publication_control_state(db)
    assert state.action is None
    assert state.enabled is False

    result = _run(postgres_dsn)
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["halted"] is False
    assert payload["enabled"] is False
    assert payload["control_history_empty"] is True
    assert "record an explicit operator HALT" in result.stderr


def test_operator_halt_satisfies_the_gate(db, postgres_dsn):
    halt_publication(
        db,
        source="OPERATOR",
        actor="release-operator",
        reason="release candidate gate",
    )
    result = _run(postgres_dsn)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["halted"] is True
    assert payload["action"] == "HALT"
    assert payload["control_history_empty"] is False


def test_enable_after_halt_fails_the_gate(db, postgres_dsn):
    halt_publication(
        db, source="OPERATOR", actor="release-operator", reason="initial halt"
    )
    enable_publication(
        db, actor="release-operator", reason="synthetic enable for gate coverage"
    )
    result = _run(postgres_dsn)
    assert result.returncode == 1
    assert json.loads(result.stdout)["halted"] is False


def test_obsolete_enable_before_recovery_epoch_fails_the_gate(db, postgres_dsn):
    enable_publication(
        db,
        actor="release-operator",
        reason="pre-restore authorization",
        created_at=datetime(2026, 9, 18, 16, 0, tzinfo=UTC),
    )
    result = _run(postgres_dsn, "--recovery-epoch", "2026-09-18T17:00:00Z")
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["enabled"] is False
    assert payload["action"] == "ENABLE"
    assert payload["obsolete_enable"] is True
    assert "obsolete" in result.stderr


def test_gate_fails_closed_when_the_control_table_is_missing(postgres_dsn):
    """A missing relation must be an error, never a silent pass."""
    import psycopg

    with psycopg.connect(postgres_dsn, autocommit=True) as conn:
        conn.execute("ALTER TABLE publication_control_events RENAME TO control_events_offline")
    try:
        result = _run(postgres_dsn)
        assert result.returncode == 2
        assert "PUBLICATION_HALT_GATE status=ERROR" in result.stderr
    finally:
        with psycopg.connect(postgres_dsn, autocommit=True) as conn:
            conn.execute(
                "ALTER TABLE control_events_offline RENAME TO publication_control_events"
            )
