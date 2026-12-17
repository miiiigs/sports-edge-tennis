"""Synthetic tests for research-only Agent 2 availability alternatives."""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sports_edge_tennis.agents.agent2_hierarchical_markov import (
    AbstainReason, PlayerServeReturnState, PopulationPriorState, PredictionRequest,
    ScoringRuleVersion,
)
from sports_edge_tennis.validation.agent2_research_availability import (
    SPARSE_HISTORY_METHOD, UNKNOWN_SURFACE_METHOD,
    predict_combined_research_fallback, predict_sparse_history_fallback,
    predict_unknown_surface_overall_fallback,
)

AS_OF = datetime(2026, 11, 10, tzinfo=UTC)


def player(pid, *, matches=10, serve_played=500, serve_won=320,
           return_played=500, return_won=250):
    return PlayerServeReturnState(
        player_id=pid, prior_usable_matches=matches,
        overall_serve_points_won=serve_won, overall_serve_points_played=serve_played,
        overall_return_points_won=return_won, overall_return_points_played=return_played,
        surface_serve_points_won=min(serve_won, 120), surface_serve_points_played=150,
        surface_return_points_won=min(return_won, 100), surface_return_points_played=150)


def population():
    return PopulationPriorState(
        surface_tour_service_points_won=5000, surface_tour_service_points_played=10000,
        surface_service_points_won=6000, surface_service_points_played=12000,
        global_service_points_won=5200, global_service_points_played=10000)


def request(surface="HARD", p1=None, p2=None, *, resolver=None, rule=ScoringRuleVersion.BO3_TB7_ALL_SETS):
    return PredictionRequest(
        player_1_id=1, player_2_id=2, surface=surface, tour_scope="CHALLENGER",
        competition_tier="CHALLENGER", best_of_sets=3, scoring_rule_version=rule,
        player_1_state=p1 or player(1), player_2_state=p2 or player(2),
        population_prior_state=population(), as_of=AS_OF,
        resolver_abstain_reason=resolver)


def test_unknown_surface_overall_fallback_recovers_qualified_pair():
    result = predict_unknown_surface_overall_fallback(request(surface=None))
    assert result.status == "PREDICTED"
    assert result.method == UNKNOWN_SURFACE_METHOD
    assert result.rate_basis == "OVERALL"
    assert result.selection_side in (1, 2)
    assert result.player_1_probability + result.player_2_probability == Decimal("1.000000")
    assert result.gates["research_only"] is True
    assert result.gates["not_original_issued"] is True
    # Swapping players complements the probability.
    swapped = PredictionRequest(
        player_1_id=2, player_2_id=1, surface=None, tour_scope="CHALLENGER",
        competition_tier="CHALLENGER", best_of_sets=3,
        scoring_rule_version=ScoringRuleVersion.BO3_TB7_ALL_SETS,
        player_1_state=player(2), player_2_state=player(1),
        population_prior_state=population(), as_of=AS_OF)
    swapped_result = predict_unknown_surface_overall_fallback(swapped)
    assert swapped_result.player_1_probability == Decimal("1") - result.player_1_probability


def test_unknown_surface_fallback_preserves_gates():
    thin = player(1, matches=2, serve_played=100, serve_won=60,
                  return_played=100, return_won=50)
    assert predict_unknown_surface_overall_fallback(
        request(surface=None, p1=thin)).reason == AbstainReason.INSUFFICIENT_HISTORY.value
    assert predict_unknown_surface_overall_fallback(
        request(surface=None, resolver=AbstainReason.UNSUPPORTED_SCORING)).reason == (
            AbstainReason.UNSUPPORTED_SCORING.value)
    assert predict_unknown_surface_overall_fallback(
        request(surface=None, rule=None)).reason == AbstainReason.UNSUPPORTED_SCORING.value
    assert predict_unknown_surface_overall_fallback(
        request(surface="HARD")).reason == "SURFACE_ALREADY_KNOWN_NOT_APPLICABLE"


def test_sparse_history_fallback_conservative_gate():
    sparse1 = player(1, matches=1, serve_played=60, serve_won=35,
                     return_played=60, return_won=30)
    sparse2 = player(2, matches=1, serve_played=70, serve_won=40,
                     return_played=70, return_won=35)
    req = request(surface="HARD", p1=sparse1, p2=sparse2)
    result = predict_sparse_history_fallback(req)
    assert result.status == "PREDICTED"
    assert result.method == SPARSE_HISTORY_METHOD
    assert result.rate_basis == "SURFACE"
    assert result.gates["sparse_min_matches"] == 1
    assert result.gates["sparse_min_service_points"] == 50
    # A stricter gate rejects the same sparse pair.
    assert predict_sparse_history_fallback(
        req, min_matches=2).reason == AbstainReason.INSUFFICIENT_HISTORY.value
    # Zero-match player remains unsupported.
    zero = player(1, matches=0, serve_played=0, serve_won=0,
                  return_played=0, return_won=0)
    assert predict_sparse_history_fallback(
        request(surface="HARD", p1=zero, p2=sparse2)).status == "ABSTAINED"
    # Unknown surface requires explicit research permission.
    unknown = request(surface=None, p1=sparse1, p2=sparse2)
    assert predict_sparse_history_fallback(unknown).reason == AbstainReason.UNKNOWN_SURFACE.value
    allowed = predict_sparse_history_fallback(unknown, allow_unknown_surface=True)
    assert allowed.status == "PREDICTED"
    assert allowed.rate_basis == "OVERALL"


def test_combined_prefers_surface_unknown_standard_minimum_then_sparse():
    standard = predict_combined_research_fallback(request(surface=None))
    assert standard.status == "PREDICTED"
    assert standard.method == UNKNOWN_SURFACE_METHOD
    sparse1 = player(1, matches=1, serve_played=60, serve_won=35,
                     return_played=60, return_won=30)
    sparse2 = player(2, matches=1, serve_played=70, serve_won=40,
                     return_played=70, return_won=35)
    combined = predict_combined_research_fallback(request(surface=None, p1=sparse1, p2=sparse2))
    assert combined.status == "PREDICTED"
    assert combined.rate_basis == "OVERALL"
    assert SPARSE_HISTORY_METHOD in combined.method


def test_module_never_mutates_request_or_claims_production_integration():
    req = request(surface=None)
    before = (req.player_1_state, req.player_2_state, req.as_of, req.surface)
    result = predict_unknown_surface_overall_fallback(req)
    assert (req.player_1_state, req.player_2_state, req.as_of, req.surface) == before
    assert result.production_integration is False
