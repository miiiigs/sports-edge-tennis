"""Research-only conditional Agent 3 contribution and denominator helpers.

A3 remains a shadow/research component.  These predeclared rules do not tune
against P06 outcomes: disagreement with A1 abstains, and uncertainty weight is
the standard Kish-ESS shrinkage ``ess / (ess + prior_weight)`` capped at a
fixed maximum.  No production policy or Agent 3 gate is changed.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

VERSION = "A3_RESEARCH_CONDITIONAL_PARTICIPATION_V1"


@dataclass(frozen=True)
class A3ConditionalPolicy:
    name: str
    require_a1_agreement: bool = True
    fixed_weight: float | None = None
    prior_weight: float | None = None
    max_weight: float = 0.5
    min_calibrated_confidence: float = 0.50
    version: str = VERSION

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "name": self.name,
            "require_a1_agreement": self.require_a1_agreement,
            "fixed_weight": self.fixed_weight,
            "prior_weight": self.prior_weight,
            "max_weight": self.max_weight,
            "min_calibrated_confidence": self.min_calibrated_confidence,
        }


PREDECLARED_POLICIES = (
    A3ConditionalPolicy(name="A1_AGREEMENT_EQUAL_WEIGHT", fixed_weight=0.5),
    A3ConditionalPolicy(name="A1_AGREEMENT_ESS_SHRINK_K8", prior_weight=8.0),
    A3ConditionalPolicy(name="A1_AGREEMENT_ESS_SHRINK_K4", prior_weight=4.0),
)


def conditional_a3_weight(*, kish_ess: float, policy: A3ConditionalPolicy) -> float:
    if kish_ess <= 0 or not policy.prior_weight or policy.prior_weight <= 0:
        return 0.0
    return min(policy.max_weight, kish_ess / (kish_ess + policy.prior_weight))


def conditional_a3_contribution(
    *,
    a1_p1: float,
    a3_calibrated_p1: float | None,
    a3_side: int | None,
    a3_confidence: float | None,
    kish_ess: float,
    policy: A3ConditionalPolicy,
) -> dict[str, Any]:
    """Return conditional A3 use, weight and blended player-1 probability."""
    if a3_calibrated_p1 is None or a3_side not in (1, 2):
        return {"used": False, "reason": "A3_ABSTAINED", "weight": 0.0,
                "blended_p1": a1_p1, "policy": policy.name}
    if a1_p1 == 0.5:
        return {"used": False, "reason": "A1_TIE_UNRESOLVED", "weight": 0.0,
                "blended_p1": a1_p1, "policy": policy.name}
    if not (0.0 < a1_p1 < 1.0) or not (0.0 < a3_calibrated_p1 < 1.0):
        return {"used": False, "reason": "INVALID_PROBABILITY", "weight": 0.0,
                "blended_p1": a1_p1, "policy": policy.name}
    a1_side = 1 if a1_p1 > 0.5 else 2
    if policy.require_a1_agreement and a3_side != a1_side:
        return {"used": False, "reason": "DISAGREES_WITH_A1", "weight": 0.0,
                "blended_p1": a1_p1, "policy": policy.name}
    if (a3_confidence is not None
            and a3_confidence < policy.min_calibrated_confidence):
        return {"used": False, "reason": "BELOW_CONFIDENCE_GATE", "weight": 0.0,
                "blended_p1": a1_p1, "policy": policy.name}
    if policy.fixed_weight is not None:
        weight = min(policy.fixed_weight, policy.max_weight)
    else:
        weight = conditional_a3_weight(kish_ess=kish_ess, policy=policy)
    if weight <= 0:
        return {"used": False, "reason": "ZERO_UNCERTAINTY_WEIGHT", "weight": 0.0,
                "blended_p1": a1_p1, "policy": policy.name}
    blended = (1.0 - weight) * a1_p1 + weight * a3_calibrated_p1
    return {
        "used": True,
        "reason": "CONDITIONAL_A3_USED",
        "weight": round(weight, 6),
        "blended_p1": round(min(max(blended, 1e-6), 1 - 1e-6), 8),
        "a1_side": a1_side,
        "a3_side": a3_side,
        "policy": policy.name,
    }


def reconcile_a3_reason_counts(
    full_roster_counts: dict[str, int],
    eligible_counts: dict[str, int],
    excluded_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Reconcile full-roster versus 30-minute-eligible A3 reason counts."""
    problems = []
    keys = set(full_roster_counts) | set(eligible_counts)
    for key in sorted(keys):
        expected = eligible_counts.get(key, 0) + sum(
            1 for row in excluded_rows if row.get("reason") == key)
        if full_roster_counts.get(key, 0) != expected:
            problems.append(f"reason {key}: full count does not equal eligible + excluded")
    return {
        "full_roster_total": sum(full_roster_counts.values()),
        "eligible_total": sum(eligible_counts.values()),
        "excluded_late_lock_total": len(excluded_rows),
        "full_roster_counts": dict(sorted(full_roster_counts.items())),
        "eligible_counts": dict(sorted(eligible_counts.items())),
        "excluded_reason_counts": dict(sorted({
            str(reason): sum(1 for row in excluded_rows if row.get("reason") == reason)
            for reason in {row.get("reason") for row in excluded_rows}
        }.items())),
        "difference_explained_by_eligible_denominator": not problems,
        "checks": problems,
    }


__all__ = [
    "A3ConditionalPolicy",
    "PREDECLARED_POLICIES",
    "VERSION",
    "conditional_a3_contribution",
    "conditional_a3_weight",
    "reconcile_a3_reason_counts",
]
