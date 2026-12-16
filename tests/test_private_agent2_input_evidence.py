"""Isolated acceptance of immutable actual-input evidence; no production DDL."""
from hashlib import sha256
from pathlib import Path
import json

import psycopg
import pytest

from sports_edge_tennis.data.agent2_input_evidence import replay_agent2_input
from sports_edge_tennis.runner import full_slate as fs
from tests.test_full_slate_runner import _seed_configs, _insert_scheduled_target, _request, _utc


@pytest.fixture
def private_evidence(db):
    # The evidence table is now created by migration 0027
    # (db/migrations/0027_private_agent2_input_evidence.up.sql). The earlier
    # private proposal under ops/validation/proposals is retained as historical
    # documentation only; it is no longer applied here.
    try:
        yield db
    finally:
        # TRUNCATE is used because the table is append-only by design.
        db.execute("TRUNCATE TABLE private_agent2_input_evidence")


def test_private_reference_capture_and_offline_replay(private_evidence):
    db = private_evidence
    _seed_configs(db)
    target = _insert_scheduled_target(db)
    outcome = fs.run_full_slate(
        db, _request(db, match_ids=[target["match_id"]]), clock=lambda: _utc(10,1),
        reference_recovery_epoch="test-epoch", agent2_evidence_revision="a"*40,
    )
    assert outcome.runner_status == "COMPLETED", outcome.failure_reason
    rows = db.execute("""
        SELECT e.prediction_id, e.match_version_id, e.payload, e.payload_sha256,
               p.prediction_status::text, p.selection_side, p.win_probability
        FROM private_agent2_input_evidence e JOIN predictions p USING(prediction_id)
        WHERE p.prediction_run_id=%s
    """, (outcome.prediction_run_id,)).fetchall()
    assert len(rows)==1
    pid, version, payload, digest, status, side, probability = rows[0]
    assert version==target["match_version_id"]
    assert sha256(payload).hexdigest()==digest
    evidence=json.loads(payload)
    assert evidence["source_receipt_lineage"]=="UNKNOWN"
    assert evidence["code_revision_asserted"]=="a"*40
    result=replay_agent2_input(payload,digest)
    assert (result.prediction_status,result.selection_side,result.win_probability)==(status,side,probability)
    with pytest.raises(ValueError, match="digest mismatch"):
        replay_agent2_input(payload+b" ",digest)
    with pytest.raises(psycopg.Error, match="append-only"):
        db.execute("UPDATE private_agent2_input_evidence SET payload=payload WHERE prediction_id=%s",(pid,))


def test_required_input_evidence_failure_rolls_back_matrix(private_evidence,monkeypatch):
    from sports_edge_tennis.data import agent2_input_evidence
    db=private_evidence
    _seed_configs(db)
    target=_insert_scheduled_target(db)
    def fail(*args,**kwargs):
        raise ValueError("injected evidence persistence failure")
    monkeypatch.setattr(agent2_input_evidence,"persist_agent2_input",fail)
    outcome=fs.run_full_slate(
        db,_request(db,match_ids=[target["match_id"]]),clock=lambda:_utc(10,1),
        reference_recovery_epoch="test-epoch",agent2_evidence_revision="a"*40,
    )
    assert outcome.runner_status=="PREDICTION_FAILED"
    assert outcome.prediction_result_count==outcome.manager_result_count==0
    assert "injected evidence persistence failure" in outcome.failure_reason
    assert db.execute("SELECT count(*) FROM private_agent2_input_evidence").fetchone()[0]==0
