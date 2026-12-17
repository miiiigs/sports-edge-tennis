"""Research-only selective Agent 2 participation gates.

Preserves original P06 predictions and production Agent 2 gates.  A policy is
applied only to retrospective research fallback predictions for fixtures where
the original production A2 abstained.  Participation depends on observed
evidence quality (minimum matches/point support), effect agreement between A1
and A2, probability spread and recovered confidence.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

VERSION = "A2_RESEARCH_SELECTIVE_PARTICIPATION_V1"


@dataclass(frozen=True)
class A2Support:
    min_prior_matches: int
    min_overall_service_points: int
    min_overall_return_points: int


@dataclass(frozen=True)
class A2ParticipationPolicy:
    min_matches: int = 1
    min_service_points: int = 50
    min_return_points: int = 50
    min_confidence: float = 0.50
    max_spread: float | None = None
    require_a1_agreement: bool = False
    version: str = VERSION

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "min_matches": self.min_matches,
            "min_service_points": self.min_service_points,
            "min_return_points": self.min_return_points,
            "min_confidence": self.min_confidence,
            "max_spread": self.max_spread,
            "require_a1_agreement": self.require_a1_agreement,
        }


def extract_support(request: Any) -> A2Support:
    p1, p2 = request.player_1_state, request.player_2_state
    return A2Support(
        min_prior_matches=min(p1.prior_usable_matches, p2.prior_usable_matches),
        min_overall_service_points=min(
            p1.overall_serve_points_played, p2.overall_serve_points_played),
        min_overall_return_points=min(
            p1.overall_return_points_played, p2.overall_return_points_played),
    )


def participation_decision(
    *,
    a1_p1: Decimal,
    a2_result: dict[str, Any],
    support: A2Support,
    policy: A2ParticipationPolicy,
) -> dict[str, Any]:
    """Return a fail-closed research participation decision and reason."""
    if a2_result.get("status") != "PREDICTED":
        return {"participate": False, "reason": "A2_NOT_PREDICTED",
                "policy": policy.as_dict()}
    if policy.min_matches < 0 or policy.min_service_points < 0 or policy.min_return_points < 0:
        return {"participate": False, "reason": "INVALID_POLICY",
                "policy": policy.as_dict()}
    if support.min_prior_matches < policy.min_matches:
        return {"participate": False, "reason": "BELOW_MATCH_SUPPORT",
                "policy": policy.as_dict(), "support": support.__dict__}
    if support.min_overall_service_points < policy.min_service_points:
        return {"participate": False, "reason": "BELOW_SERVICE_POINT_SUPPORT",
                "policy": policy.as_dict(), "support": support.__dict__}
    if support.min_overall_return_points < policy.min_return_points:
        return {"participate": False, "reason": "BELOW_RETURN_POINT_SUPPORT",
                "policy": policy.as_dict(), "support": support.__dict__}
    a2_p1 = a2_result.get("player_1_probability")
    side = a2_result.get("selection_side")
    win_probability = a2_result.get("win_probability")
    if a2_p1 is None or side not in (1, 2) or win_probability is None:
        return {"participate": False, "reason": "INCOMPLETE_A2_RESULT",
                "policy": policy.as_dict()}
    a2_p1 = Decimal(str(a2_p1))
    confidence = float(win_probability)
    if confidence < policy.min_confidence:
        return {"participate": False, "reason": "BELOW_CONFIDENCE_GATE",
                "policy": policy.as_dict(), "confidence": confidence}
    a1_side = 1 if a1_p1 > Decimal("0.5") else 2
    if a1_p1 == Decimal("0.5"):
        return {"participate": False, "reason": "A1_TIE_UNRESOLVED",
                "policy": policy.as_dict()}
    spread = float(abs(a1_p1 - a2_p1))
    if policy.max_spread is not None and spread > policy.max_spread:
        return {"participate": False, "reason": "SPREAD_EXCEEDS_GATE",
                "policy": policy.as_dict(), "spread": spread}
    if policy.require_a1_agreement and side != a1_side:
        return {"participate": False, "reason": "DISAGREES_WITH_A1",
                "policy": policy.as_dict(), "spread": spread}
    return {
        "participate": True,
        "reason": "PASSED_RESEARCH_PARTICIPATION_GATES",
        "policy": policy.as_dict(),
        "support": support.__dict__,
        "confidence": confidence,
        "spread": spread,
        "a1_side": a1_side,
        "a2_side": side,
    }


def policy_grid(
    *,
    matches: tuple[int, ...] = (1, 2),
    service_points: tuple[int, ...] = (50, 100),
    confidence_floors: tuple[float, ...] = (0.50, 0.55, 0.60),
    max_spreads: tuple[float | None, ...] = (None, 0.20),
    agreement_flags: tuple[bool, ...] = (False, True),
) -> tuple[A2ParticipationPolicy, ...]:
    """Small predeclared development grid (48 policies at defaults)."""
    policies = []
    for matches_floor in matches:
        for points_floor in service_points:
            for confidence in confidence_floors:
                for spread in max_spreads:
                    for agreement in agreement_flags:
                        policies.append(A2ParticipationPolicy(
                            min_matches=matches_floor,
                            min_service_points=points_floor,
                            min_return_points=points_floor,
                            min_confidence=confidence,
                            max_spread=spread,
                            require_a1_agreement=agreement))
    return tuple(policies)


__all__ = [
    "A2ParticipationPolicy",
    "A2Support",
    "VERSION",
    "extract_support",
    "participation_decision",
    "policy_grid",
]
