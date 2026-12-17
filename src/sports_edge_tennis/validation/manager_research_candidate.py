"""Research-only evidence-weighted Manager candidate (December 22).

This module does not change the production Manager, its policy registry,
thresholds, publication or Model Picks.  It implements a frozen, low-parameter
parity-invariant logistic aggregation fitted only on the earlier historical P06
development block (lock before 14 November 2026) and evaluated on the later
historical block separately.

Candidate model
---------------
For original Agent 1 parity probability ``a`` (player 1) and optional Agent 2
parity probability ``b`` (player 1):

``z = b1 * logit(a) + b2 * 1[a2_active] * (logit(b) - logit(a))``
``p1 = sigmoid(z)``

When A2 abstains the candidate is a calibrated A1 probability; when A2 issues it
is a shrunken two-agent probability.  The selection side is determined by the
sign of ``p1 - 0.5`` and selection requires confidence ``max(p1, 1-p1)`` at or
above the frozen floor.  Probabilities are quantized to six decimals.

The configuration is a historical research candidate only.  The later block is
previously inspected historical development, not independent validation.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN
from math import exp, log
from typing import Iterable, Sequence

VERSION = "MANAGER_RESEARCH_EVIDENCE_WEIGHTED_V1"
FEATURE_NAMES = ("logit_a1", "a2_active_logit_a2_minus_a1")
RIDGE_L2 = 1.0
PROBABILITY_QUANTUM = Decimal("0.000001")


def _clamp_probability(value: float) -> float:
    if not (0.0 < value < 1.0):
        raise ValueError("probability must be strictly inside (0, 1)")
    return min(max(value, 1e-6), 1.0 - 1e-6)


def logit(probability: float | Decimal | str) -> float:
    p = _clamp_probability(float(probability))
    return log(p / (1.0 - p))


def sigmoid(z: float) -> float:
    z = max(-35.0, min(35.0, float(z)))
    return 1.0 / (1.0 + exp(-z))


def quantize_probability(probability: float) -> Decimal:
    return Decimal(str(probability)).quantize(PROBABILITY_QUANTUM, rounding=ROUND_HALF_EVEN)


def feature_vector(a1: float | Decimal | str, a2: float | Decimal | str | None) -> tuple[float, float]:
    """Return parity-invariant features; A2 abstention contributes zero."""
    l1 = logit(a1)
    if a2 is None:
        return (l1, 0.0)
    return (l1, logit(a2) - l1)


def _solve_2x2(matrix: list[list[float]], vector: list[float]) -> tuple[float, float]:
    a, b = matrix[0]
    c, d = matrix[1]
    det = a * d - b * c
    if abs(det) < 1e-12:
        raise ValueError("singular normal matrix")
    return ((vector[0] * d - b * vector[1]) / det,
            (a * vector[1] - c * vector[0]) / det)


def fit_ridge_logistic(
    pairs: Sequence[tuple[float, float, int]],
    *,
    l2: float = RIDGE_L2,
    iterations: int = 80,
    tolerance: float = 1e-10,
) -> tuple[float, float]:
    """Fit two-parameter parity-invariant logistic model by Newton-Raphson.

    ``pairs`` are ``(a1_p1, a2_p1_or_None, winner_is_player_1)``.  No intercept
    is fitted so player swap symmetry is preserved exactly.  Ridge penalty is
    applied to both feature coefficients.
    """
    if l2 < 0 or not pairs:
        raise ValueError("non-empty pairs and non-negative l2 required")
    rows = [(*feature_vector(a1, a2), int(y)) for a1, a2, y in pairs]
    beta = [0.0, 0.0]
    for _ in range(iterations):
        grad = [0.0, 0.0]
        hessian = [[l2, 0.0], [0.0, l2]]
        for x0, x1, y in rows:
            p = sigmoid(beta[0] * x0 + beta[1] * x1)
            error = p - y
            weight = p * (1.0 - p) + 1e-9
            grad[0] += error * x0
            grad[1] += error * x1
            hessian[0][0] += weight * x0 * x0
            hessian[0][1] += weight * x0 * x1
            hessian[1][0] = hessian[0][1]
            hessian[1][1] += weight * x1 * x1
        grad[0] += l2 * beta[0]
        grad[1] += l2 * beta[1]
        step0, step1 = _solve_2x2(hessian, grad)
        beta[0] -= step0
        beta[1] -= step1
        if max(abs(step0), abs(step1)) < tolerance:
            break
    return beta[0], beta[1]


@dataclass(frozen=True)
class FrozenCandidateConfig:
    version: str
    feature_names: tuple[str, ...]
    coefficients: tuple[float, float]
    floor: Decimal
    ridge_l2: float
    development_split_utc: str
    threshold_rule: str
    probability_quantum: str = str(PROBABILITY_QUANTUM)

    def probability_p1(self, a1: float | Decimal | str, a2: float | Decimal | str | None) -> Decimal:
        x0, x1 = feature_vector(a1, a2)
        raw = sigmoid(self.coefficients[0] * x0 + self.coefficients[1] * x1)
        return quantize_probability(raw)


@dataclass(frozen=True)
class ResearchSelection:
    side: int
    confidence: Decimal
    probability_p1: Decimal


# Frozen by fitting on the earlier P06 completed block only (see
# DEC22_MANAGER_RESEARCH_CANDIDATE_20261222.md and reproducibility script).
# Values are verified by re-fitting in the validation script, not hand-tuned.
FROZEN_CONFIG = FrozenCandidateConfig(
    version=VERSION,
    feature_names=FEATURE_NAMES,
    coefficients=(0.7859524435561616, 0.3828800022542088),
    floor=Decimal("0.636272"),
    ridge_l2=RIDGE_L2,
    development_split_utc="2026-11-14T00:00:00+00:00",
    threshold_rule="MAX_EARLIER_ACCURACY_SUBJECT_TO_40_50_COVERAGE",
)


def candidate_probability(row: dict, config: FrozenCandidateConfig = FROZEN_CONFIG) -> Decimal:
    return config.probability_p1(row["p1_a1"], row.get("p1_a2"))


def select_candidate(row: dict, config: FrozenCandidateConfig = FROZEN_CONFIG) -> ResearchSelection | None:
    p1 = candidate_probability(row, config)
    if p1 == Decimal("0.5"):
        return None
    side = 1 if p1 > Decimal("0.5") else 2
    confidence = p1 if side == 1 else Decimal(1) - p1
    if confidence < config.floor:
        return None
    return ResearchSelection(side=side, confidence=confidence, probability_p1=p1)


def evaluate_selection(
    rows: Iterable[dict],
    *,
    config: FrozenCandidateConfig = FROZEN_CONFIG,
) -> dict:
    """Aggregate selection metrics for the frozen candidate."""
    selected = []
    for row in rows:
        selection = select_candidate(row, config)
        if selection is not None:
            selected.append((row, selection))
    graded = [(row, sel) for row, sel in selected if row.get("winner") in (1, 2)]
    correct = sum(1 for row, sel in graded if sel.side == row["winner"])
    brier = 0.0
    log_loss = 0.0
    for row, sel in graded:
        won = 1 if sel.side == row["winner"] else 0
        confidence = float(sel.confidence)
        brier += (confidence - won) ** 2
        safe = min(max(confidence, 1e-15), 1 - 1e-15)
        log_loss -= (won * log(safe) + (1 - won) * log(1 - safe))
    return {
        "eligible": len(rows),
        "selected": len(selected),
        "coverage": (len(selected) / len(rows)) if rows else None,
        "graded_completed": len(graded),
        "correct": correct,
        "incorrect": len(graded) - correct,
        "accuracy": (correct / len(graded)) if graded else None,
        "brier_selected": (brier / len(graded)) if graded else None,
        "log_loss_selected": (log_loss / len(graded)) if graded else None,
    }
