"""Research-only Agent 2 availability alternatives (December 22).

These functions never change the production Agent 2 gate or model.  They
construct clearly labelled retrospective research variants from an already
built point-in-time PredictionRequest:

* ``unknown_surface_overall_fallback``: when surface metadata is unavailable but
  both players already pass the unchanged history/point minimums, estimate the
  match from overall serve/return posteriors and the global population prior
  instead of abstaining solely on UNKNOWN_SURFACE.
* ``sparse_history_hierarchical_fallback``: when one or both players are below
  the production minimums, allow prediction only above a conservative sparse
  support gate, using the existing hierarchical shrinkage prior.  This is a
  research sensitivity, not a production eligibility claim.

Both variants preserve scoring-rule and PIT-state abstentions and never invent
surface metadata, historical matches or probabilities.  Output is explicitly
tagged as research and is not an original issued production prediction.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from typing import Any

from sports_edge_tennis.agents.agent2_hierarchical_markov import (
    DEFAULT_CONFIG,
    AbstainReason,
    Agent2Config,
    PredictionRequest,
    _quantize_probability,
    match_probability,
    matchup_serve_probability,
    resolve_population_prior,
    shrink_player_state,
)

VERSION = "A2_RESEARCH_AVAILABILITY_V1"
UNKNOWN_SURFACE_METHOD = "A2_RESEARCH_UNKNOWN_SURFACE_OVERALL_FALLBACK_V1"
SPARSE_HISTORY_METHOD = "A2_RESEARCH_SPARSE_HISTORY_HIERARCHICAL_FALLBACK_V1"
DEFAULT_SPARSE_MIN_MATCHES = 1
DEFAULT_SPARSE_MIN_SERVICE_POINTS = 50
DEFAULT_SPARSE_MIN_RETURN_POINTS = 50


@dataclass(frozen=True)
class ResearchA2Result:
    method: str
    production_integration: bool = False
    status: str = "ABSTAINED"
    reason: str | None = None
    selection_side: int | None = None
    win_probability: Decimal | None = None
    player_1_probability: Decimal | None = None
    player_2_probability: Decimal | None = None
    surface_used: str | None = None
    rate_basis: str | None = None
    gates: dict[str, Any] = field(default_factory=dict)


def _abstain(method: str, reason: str, gates: dict[str, Any]) -> ResearchA2Result:
    return ResearchA2Result(method=method, status="ABSTAINED", reason=reason, gates=gates)


def _minimum_history_gates(request: PredictionRequest, config: Agent2Config) -> dict[str, Any]:
    p1, p2 = request.player_1_state, request.player_2_state
    return {
        "player_1_prior_usable_matches": p1.prior_usable_matches,
        "player_2_prior_usable_matches": p2.prior_usable_matches,
        "player_1_overall_service_points": p1.overall_serve_points_played,
        "player_2_overall_service_points": p2.overall_serve_points_played,
        "player_1_overall_return_points": p1.overall_return_points_played,
        "player_2_overall_return_points": p2.overall_return_points_played,
        "required_matches": config.minimum_prior_usable_matches,
        "required_service_points": config.minimum_prior_service_points,
        "required_return_points": config.minimum_prior_return_points,
    }


def _base_eligibility(request: PredictionRequest) -> str | None:
    if request.resolver_abstain_reason is not None:
        reason = request.resolver_abstain_reason
        return reason.value if isinstance(reason, AbstainReason) else str(reason)
    if request.scoring_rule_version is None:
        return AbstainReason.UNSUPPORTED_SCORING.value
    return None


def _predict_from_request(
    request: PredictionRequest,
    *,
    method: str,
    use_overall: bool,
    config: Agent2Config,
    gates: dict[str, Any],
) -> ResearchA2Result:
    population_prior = resolve_population_prior(request.population_prior_state)
    if population_prior is None:
        return _abstain(method, AbstainReason.PIT_STATE_UNRESOLVED.value, gates)
    mu_serve, mu_return, fallback_level = population_prior
    p1_post = shrink_player_state(
        player_state=request.player_1_state,
        mu_serve_context=mu_serve,
        mu_return_context=mu_return,
        config=config,
    )
    p2_post = shrink_player_state(
        player_state=request.player_2_state,
        mu_serve_context=mu_serve,
        mu_return_context=mu_return,
        config=config,
    )
    if use_overall:
        p1_serve_rate, p1_return_rate = p1_post.serve_overall, p1_post.return_overall
        p2_serve_rate, p2_return_rate = p2_post.serve_overall, p2_post.return_overall
    else:
        p1_serve_rate, p1_return_rate = p1_post.serve_surface, p1_post.return_surface
        p2_serve_rate, p2_return_rate = p2_post.serve_surface, p2_post.return_surface
    p1_serve_vs_p2 = matchup_serve_probability(
        server_serve_probability=p1_serve_rate,
        returner_return_probability=p2_return_rate,
        context_serve_probability=mu_serve,
        config=config,
    )
    p2_serve_vs_p1 = matchup_serve_probability(
        server_serve_probability=p2_serve_rate,
        returner_return_probability=p1_return_rate,
        context_serve_probability=mu_serve,
        config=config,
    )
    p1_first = match_probability(
        player_1_serve_probability=p1_serve_vs_p2,
        player_2_serve_probability=p2_serve_vs_p1,
        scoring_rule_version=request.scoring_rule_version,
        first_server=1,
        config=config,
    )
    p1_second = match_probability(
        player_1_serve_probability=p1_serve_vs_p2,
        player_2_serve_probability=p2_serve_vs_p1,
        scoring_rule_version=request.scoring_rule_version,
        first_server=2,
        config=config,
    )
    with localcontext() as ctx:
        ctx.prec = max(config.internal_decimal_precision, 50)
        raw = (p1_first + p1_second) / Decimal("2")
    if not (Decimal("0") < raw < Decimal("1")):
        return _abstain(method, "INVALID_RESEARCH_PROBABILITY", gates)
    p1 = _quantize_probability(raw, config)
    p2 = _quantize_probability(Decimal("1") - p1, config)
    side = 1 if p1 >= Decimal("0.5") else 2
    win_probability = p1 if side == 1 else p2
    return ResearchA2Result(
        method=method,
        status="PREDICTED",
        selection_side=side,
        win_probability=win_probability,
        player_1_probability=p1,
        player_2_probability=p2,
        surface_used=request.surface,
        rate_basis="OVERALL" if use_overall else "SURFACE",
        gates={
            **gates,
            "population_fallback_level": fallback_level.value,
            "research_only": True,
            "not_original_issued": True,
        },
    )


def predict_unknown_surface_overall_fallback(
    request: PredictionRequest,
    config: Agent2Config = DEFAULT_CONFIG,
) -> ResearchA2Result:
    """Surface-unknown research fallback using already-qualified overall history."""
    gates = _minimum_history_gates(request, config)
    gates["surface"] = request.surface
    if request.surface is not None:
        return _abstain(UNKNOWN_SURFACE_METHOD, "SURFACE_ALREADY_KNOWN_NOT_APPLICABLE", gates)
    base = _base_eligibility(request)
    if base is not None:
        return _abstain(UNKNOWN_SURFACE_METHOD, base, gates)
    p1, p2 = request.player_1_state, request.player_2_state
    if (p1.prior_usable_matches < config.minimum_prior_usable_matches
            or p2.prior_usable_matches < config.minimum_prior_usable_matches):
        return _abstain(UNKNOWN_SURFACE_METHOD, AbstainReason.INSUFFICIENT_HISTORY.value, gates)
    if (p1.overall_serve_points_played < config.minimum_prior_service_points
            or p2.overall_serve_points_played < config.minimum_prior_service_points
            or p1.overall_return_points_played < config.minimum_prior_return_points
            or p2.overall_return_points_played < config.minimum_prior_return_points):
        return _abstain(UNKNOWN_SURFACE_METHOD, AbstainReason.INSUFFICIENT_POINT_HISTORY.value, gates)
    return _predict_from_request(request, method=UNKNOWN_SURFACE_METHOD, use_overall=True,
                                 config=config, gates=gates)


def predict_sparse_history_fallback(
    request: PredictionRequest,
    *,
    min_matches: int = DEFAULT_SPARSE_MIN_MATCHES,
    min_service_points: int = DEFAULT_SPARSE_MIN_SERVICE_POINTS,
    min_return_points: int = DEFAULT_SPARSE_MIN_RETURN_POINTS,
    allow_unknown_surface: bool = False,
    config: Agent2Config = DEFAULT_CONFIG,
) -> ResearchA2Result:
    """Conservative sparse-history hierarchical research fallback."""
    methods = SPARSE_HISTORY_METHOD
    gates = _minimum_history_gates(request, config)
    gates.update({
        "sparse_min_matches": min_matches,
        "sparse_min_service_points": min_service_points,
        "sparse_min_return_points": min_return_points,
        "allow_unknown_surface": allow_unknown_surface,
        "surface": request.surface,
    })
    if min_matches < 1 or min_service_points < 1 or min_return_points < 1:
        return _abstain(methods, "INVALID_SPARSE_GATE", gates)
    if request.surface is None and not allow_unknown_surface:
        return _abstain(methods, AbstainReason.UNKNOWN_SURFACE.value, gates)
    base = _base_eligibility(request)
    if base is not None:
        return _abstain(methods, base, gates)
    p1, p2 = request.player_1_state, request.player_2_state
    if (p1.prior_usable_matches < min_matches or p2.prior_usable_matches < min_matches):
        return _abstain(methods, AbstainReason.INSUFFICIENT_HISTORY.value, gates)
    if (p1.overall_serve_points_played < min_service_points
            or p2.overall_serve_points_played < min_service_points
            or p1.overall_return_points_played < min_return_points
            or p2.overall_return_points_played < min_return_points):
        return _abstain(methods, AbstainReason.INSUFFICIENT_POINT_HISTORY.value, gates)
    return _predict_from_request(request, method=methods,
                                 use_overall=request.surface is None,
                                 config=config, gates=gates)


def predict_combined_research_fallback(
    request: PredictionRequest,
    *,
    min_matches: int = DEFAULT_SPARSE_MIN_MATCHES,
    min_service_points: int = DEFAULT_SPARSE_MIN_SERVICE_POINTS,
    min_return_points: int = DEFAULT_SPARSE_MIN_RETURN_POINTS,
    config: Agent2Config = DEFAULT_CONFIG,
) -> ResearchA2Result:
    """Try surface-unknown standard-minimum fallback, then sparse hierarchical fallback."""
    if request.surface is None:
        first = predict_unknown_surface_overall_fallback(request, config)
        if first.status == "PREDICTED":
            return first
    sparse = predict_sparse_history_fallback(
        request,
        min_matches=min_matches,
        min_service_points=min_service_points,
        min_return_points=min_return_points,
        allow_unknown_surface=True,
        config=config,
    )
    if sparse.status == "PREDICTED":
        return ResearchA2Result(
            method=f"{UNKNOWN_SURFACE_METHOD}+{SPARSE_HISTORY_METHOD}",
            status=sparse.status, reason=sparse.reason,
            selection_side=sparse.selection_side,
            win_probability=sparse.win_probability,
            player_1_probability=sparse.player_1_probability,
            player_2_probability=sparse.player_2_probability,
            surface_used=sparse.surface_used, rate_basis=sparse.rate_basis,
            gates=sparse.gates,
        )
    return sparse
