"""Assemble A2 paired comparison only from exact reviewed frozen target manifests.

No database access, fitting, provider calls or promotion. Review references are
assertions supplied by an operator, not proof of legal or independent review.
"""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Sequence

from sports_edge_tennis.agents.agent2_hierarchical_markov import PredictionRequest
from sports_edge_tennis.validation.agent2_opponent_context_shadow import OpponentHistory, compare_request
from sports_edge_tennis.validation.agent2_paired_experiment import PairedFixture, evaluate


@dataclass(frozen=True)
class FrozenTarget:
    match_id: int
    prediction_id: int
    prediction_run_id: int
    player_1_id: int
    player_2_id: int
    cutoff: datetime
    original_created_at: datetime
    match_start: datetime
    tour: str
    surface: str
    winner_side: int | None
    a1_p1: float | None
    original_a2_p1: Decimal | None
    uncertainty_block: str | None
    # Original persisted A2 status is separate from probability availability.
    # Optional for legacy callers; the strict bound entrypoint requires it.
    original_a2_status: str | None = None
    original_a2_abstain_reason: str | None = None
    original_a2_source_reference: str | None = None


@dataclass(frozen=True)
class ReviewedInput:
    prediction_id: int
    prediction_run_id: int
    request: PredictionRequest
    history_1_ids: Sequence[int]
    history_2_ids: Sequence[int]
    history_1: Sequence[OpponentHistory]
    history_2: Sequence[OpponentHistory]
    original_feature_reference: str
    identity_review_reference: str
    actual_start_reference: str
    rights_review_reference: str
    independent_review_reference: str


def _valid_ref(value):
    return isinstance(value, str) and bool(value.strip())


def assemble(target: FrozenTarget, evidence: ReviewedInput | None):
    """Classify every failure; never substitute a newer forecast or expand support."""
    def excluded(reason):
        return PairedFixture(target.match_id,target.tour,target.surface,target.winner_side,
                             target.a1_p1,None,None,"UNVERIFIED",reason,target.uncertainty_block)
    if target.original_a2_p1 is None:
        return excluded("ORIGINAL_A2_ABSTAINED_OR_UNAVAILABLE")
    if evidence is None:
        return excluded("MISSING_REVIEWED_INPUT")
    if (evidence.prediction_id,evidence.prediction_run_id)!=(target.prediction_id,target.prediction_run_id):
        return excluded("ORIGINAL_RUN_OR_PREDICTION_MISMATCH")
    clocks=(target.cutoff,target.original_created_at,target.match_start)
    if any(x.utcoffset() is None for x in clocks) or not target.cutoff<=target.original_created_at<target.match_start:
        return excluded("ORIGINAL_TARGET_TIMING_UNVERIFIED")
    req=evidence.request
    if (req.player_1_id,req.player_2_id,req.as_of,req.tour_scope,req.surface)!=(
            target.player_1_id,target.player_2_id,target.cutoff,target.tour,target.surface):
        return excluded("TARGET_ORIENTATION_OR_CUTOFF_MISMATCH")
    if not all(_valid_ref(r) for r in (evidence.original_feature_reference,evidence.identity_review_reference,
            evidence.actual_start_reference,evidence.rights_review_reference,evidence.independent_review_reference)):
        return excluded("MISSING_REVIEW_REFERENCE")
    if target.match_id in evidence.history_1_ids or target.match_id in evidence.history_2_ids:
        return excluded("TARGET_INCLUDED_IN_HISTORY")
    try:
        comparison=compare_request(req,evidence.history_1,evidence.history_2,
            player_1_expected_ids=evidence.history_1_ids,player_2_expected_ids=evidence.history_2_ids)
    except ValueError:
        return excluded("HISTORY_OR_CONTEXT_VALIDATION_FAILED")
    if comparison["status"]!="RESEARCH_PAIR" or comparison["candidate_p1"] is None:
        return excluded("CONTROL_ABSTAINED_OR_UNREPRODUCIBLE")
    if comparison["control_p1"]!=target.original_a2_p1:
        return excluded("ORIGINAL_CONTROL_PROBABILITY_MISMATCH")
    return PairedFixture(target.match_id,target.tour,target.surface,target.winner_side,target.a1_p1,
                         float(comparison["control_p1"]),float(comparison["candidate_p1"]),
                         "PIT_REVIEWED",None,target.uncertainty_block)


def run_frozen(targets, reviewed_by_prediction_id):
    expected = [t.match_id for t in targets]
    prediction_ids=[t.prediction_id for t in targets]
    if len(set(prediction_ids))!=len(prediction_ids):
        raise ValueError("duplicate original prediction IDs")
    if set(reviewed_by_prediction_id)-set(prediction_ids):
        raise ValueError("unregistered input prediction")
    rows=[assemble(t,reviewed_by_prediction_id.get(t.prediction_id)) for t in targets]
    result=evaluate(rows,expected_fixture_ids=expected)
    result["input_review_references_are_operator_assertions"]=True
    result["missing_evidence_count"]=sum(r.evidence_status!="PIT_REVIEWED" for r in rows)
    result["production_promotion"]=False
    return result
