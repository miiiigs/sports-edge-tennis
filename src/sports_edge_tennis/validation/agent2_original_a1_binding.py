"""Research-only stricter entrypoint for the existing five-arm A2 comparison.

An external frozen ID register and original A1 records are required. Supplied
digests/references establish consistency only, not independent attestation.
"""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json

from sports_edge_tennis.validation.agent2_reviewed_manifest_batch import assemble
from sports_edge_tennis.validation.agent2_paired_experiment import PairedFixture, evaluate

@dataclass(frozen=True)
class OriginalA1:
    match_id: int
    prediction_id: int
    prediction_run_id: int
    player_1_id: int
    player_2_id: int
    cutoff: datetime
    created_at: datetime
    p1: Decimal
    model_version: str
    feature_version: str
    source_reference: str

def membership_digest(ids):
    return sha256(json.dumps(sorted(ids),separators=(",",":")).encode()).hexdigest()

def binding_reason(target, a1):
    if a1 is None:
        return "MISSING_ORIGINAL_A1_RECORD"
    if type(a1.prediction_id) is not int or a1.prediction_id <= 0 or a1.prediction_id==target.prediction_id:
        return "INVALID_A1_PREDICTION_ID"
    if (a1.match_id,a1.prediction_run_id,a1.player_1_id,a1.player_2_id,a1.cutoff)!=(
        target.match_id,target.prediction_run_id,target.player_1_id,target.player_2_id,target.cutoff):
        return "A1_ORIGINAL_RUN_OR_ORIENTATION_MISMATCH"
    if any(x.utcoffset() is None for x in (a1.cutoff,a1.created_at,target.match_start)) or not a1.cutoff<=a1.created_at<target.match_start:
        return "A1_ORIGINAL_TIMING_UNVERIFIED"
    if not all(isinstance(s,str) and s.strip() for s in (a1.model_version,a1.feature_version,a1.source_reference)):
        return "A1_ORIGINAL_PROVENANCE_MISSING"
    if not isinstance(a1.p1,Decimal) or not a1.p1.is_finite() or not 0<a1.p1<1:
        return "A1_ORIGINAL_PROBABILITY_INVALID"
    if target.a1_p1 is None or Decimal(str(target.a1_p1))!=a1.p1:
        return "A1_ORIGINAL_PROBABILITY_MISMATCH"
    return None

def run_bound(targets, reviewed_by_prediction_id, original_a1_by_match, *,
              expected_fixture_ids, expected_membership_sha256, freeze_reference):
    expected=tuple(expected_fixture_ids)
    if not expected or any(type(i) is not int or i<=0 for i in expected) or len(set(expected))!=len(expected):
        raise ValueError("invalid frozen fixture membership")
    if membership_digest(expected)!=expected_membership_sha256:
        raise ValueError("frozen fixture digest mismatch")
    if not isinstance(freeze_reference,str) or not freeze_reference.strip():
        raise ValueError("external freeze reference required")
    targets=list(targets)
    mids=[t.match_id for t in targets]
    ids=[t.prediction_id for t in targets]
    if len(set(mids))!=len(mids) or len(set(ids))!=len(ids) or set(mids)-set(expected):
        raise ValueError("duplicate or unregistered target")
    if set(reviewed_by_prediction_id)-set(ids) or set(original_a1_by_match)-set(expected):
        raise ValueError("unregistered evidence")
    a1_ids=[a.prediction_id for a in original_a1_by_match.values()]
    if len(set(a1_ids))!=len(a1_ids) or set(a1_ids)&set(ids):
        raise ValueError("ambiguous original A1 prediction IDs")
    rows=[]
    for t in targets:
        reason=binding_reason(t,original_a1_by_match.get(t.match_id))
        if reason:
            rows.append(PairedFixture(t.match_id,t.tour,t.surface,t.winner_side,None,None,None,
                                      "UNVERIFIED",reason,t.uncertainty_block))
        else:
            rows.append(assemble(t,reviewed_by_prediction_id.get(t.prediction_id)))
    result=evaluate(rows,expected_fixture_ids=expected)
    result.update(frozen_membership_sha256=expected_membership_sha256,
                  freeze_reference=freeze_reference, external_freeze_verified=False,
                  original_a1_references_verified=False, production_promotion=False)
    return result
