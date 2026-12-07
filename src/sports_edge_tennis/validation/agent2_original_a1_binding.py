"""Research-only stricter entrypoint for the existing five-arm A2 comparison.

An external frozen ID register and original A1 records are required. Supplied
digests/references establish consistency only, not independent attestation.
"""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json

from sports_edge_tennis.agents.abstain_reasons import AGENT_2_ABSTAIN_REASON_CODES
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

def original_a2_disposition(target):
    """Classify asserted stored A2 status, not reconstructed model support.

    Legacy abstentions may lack a reason; never infer a reason from newer data.
    The source reference is an operator assertion, not independent attestation.
    """
    if target is None:
        return "UNKNOWN", "MISSING_FIXTURE_ROW"
    if not isinstance(target.original_a2_source_reference, str) or not target.original_a2_source_reference.strip():
        return "UNKNOWN", "MISSING_ORIGINAL_A2_REFERENCE"
    status = target.original_a2_status
    p = target.original_a2_p1
    reason = target.original_a2_abstain_reason
    if status == "PREDICTED":
        if not isinstance(p, Decimal) or not p.is_finite() or not 0 < p < 1 or reason is not None:
            return "UNKNOWN", "INCONSISTENT_ORIGINAL_A2_PREDICTION"
        return "PREDICTED", None
    if status == "ABSTAINED":
        if p is not None:
            return "UNKNOWN", "INCONSISTENT_ORIGINAL_A2_ABSTENTION"
        if reason is None:
            return "ABSTAINED", "UNKNOWN_LEGACY_ABSTENTION_REASON"
        if not isinstance(reason, str) or reason not in AGENT_2_ABSTAIN_REASON_CODES:
            return "UNKNOWN", "INVALID_ORIGINAL_A2_ABSTENTION_REASON"
        return "ABSTAINED", reason
    return "UNKNOWN", "MISSING_OR_INVALID_ORIGINAL_A2_STATUS"


def _participation(target_by_match, expected):
    counts = Counter()
    abstain_reasons = Counter()
    unknown_reasons = Counter()
    fixture_status = {}
    for mid in expected:
        status, reason = original_a2_disposition(target_by_match.get(mid))
        counts[status] += 1
        fixture_status[str(mid)] = {"status": status, "reason": reason}
        if status == "ABSTAINED":
            abstain_reasons[reason] += 1
        elif status == "UNKNOWN":
            unknown_reasons[reason] += 1
    return {"eligible": len(expected), "predicted": counts["PREDICTED"],
            "abstained": counts["ABSTAINED"], "unknown": counts["UNKNOWN"],
            "asserted_status_complete": counts["UNKNOWN"] == 0,
            "abstention_reasons": dict(abstain_reasons),
            "unknown_reasons": dict(unknown_reasons), "fixture_status": fixture_status,
            "independent_original_status_verified": False}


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
    participation = _participation({t.match_id: t for t in targets}, expected)
    rows=[]
    for t in targets:
        status, status_reason = original_a2_disposition(t)
        if status == "UNKNOWN":
            reason = status_reason
        elif status == "ABSTAINED":
            reason = "ORIGINAL_A2_ABSTAINED"
        else:
            reason = binding_reason(t,original_a1_by_match.get(t.match_id))
        if reason:
            rows.append(PairedFixture(t.match_id,t.tour,t.surface,t.winner_side,None,None,None,
                                      "UNVERIFIED",reason,t.uncertainty_block))
        else:
            rows.append(assemble(t,reviewed_by_prediction_id.get(t.prediction_id)))
    result=evaluate(rows,expected_fixture_ids=expected)
    result.update(original_a2_participation=participation,
                  frozen_membership_sha256=expected_membership_sha256,
                  freeze_reference=freeze_reference, external_freeze_verified=False,
                  original_a1_references_verified=False, production_promotion=False)
    return result
