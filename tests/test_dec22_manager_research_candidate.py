"""Synthetic tests for the December 22 research-only Manager candidate."""
from __future__ import annotations

from decimal import Decimal

from sports_edge_tennis.validation.manager_research_candidate import (
    FROZEN_CONFIG, candidate_probability, feature_vector, fit_ridge_logistic,
    select_candidate, sigmoid,
)


def test_feature_swap_symmetry_and_no_intercept():
    a, b = 0.73, 0.61
    x0, x1 = feature_vector(a, b)
    y0, y1 = feature_vector(1 - a, 1 - b)
    assert abs(x0 + y0) < 1e-12
    assert abs(x1 + y1) < 1e-12
    assert abs(FROZEN_CONFIG.coefficients[0] * x0 + FROZEN_CONFIG.coefficients[1] * x1
               + FROZEN_CONFIG.coefficients[0] * y0 + FROZEN_CONFIG.coefficients[1] * y1) < 1e-12
    assert abs(sigmoid(x0) + sigmoid(-x0) - 1.0) < 1e-12


def test_frozen_candidate_quantization_and_complement():
    p1 = candidate_probability({"p1_a1": 0.72, "p1_a2": 0.64})
    swapped = candidate_probability({"p1_a1": Decimal("0.28"), "p1_a2": Decimal("0.36")})
    assert p1 + swapped == Decimal("1.000000")
    assert p1.as_tuple().exponent == -6
    assert FROZEN_CONFIG.floor == Decimal("0.636272")


def test_selection_respects_floor_and_tie_abstains():
    high = {"p1_a1": 0.80, "p1_a2": 0.78}
    selection = select_candidate(high)
    assert selection is not None
    assert selection.side == 1
    assert selection.confidence >= FROZEN_CONFIG.floor
    # Exactly 0.5 is an abstention, never a coin flip.
    config_tie = FROZEN_CONFIG.__class__(
        version="tie", feature_names=FROZEN_CONFIG.feature_names,
        coefficients=(0.0, 0.0), floor=Decimal("0.500000"),
        ridge_l2=1.0, development_split_utc=FROZEN_CONFIG.development_split_utc,
        threshold_rule=FROZEN_CONFIG.threshold_rule)
    assert select_candidate({"p1_a1": 0.5, "p1_a2": None}, config_tie) is None


def test_a2_abstention_contributes_zero_to_candidate():
    with_a2 = candidate_probability({"p1_a1": 0.70, "p1_a2": 0.60})
    without_a2 = candidate_probability({"p1_a1": 0.70, "p1_a2": None})
    assert with_a2 != without_a2
    assert FROZEN_CONFIG.coefficients[0] > 0 and FROZEN_CONFIG.coefficients[1] > 0


def test_ridge_fit_deterministic_and_directionally_sensible():
    pairs = []
    for p in (0.80, 0.75, 0.65, 0.60):
        pairs.append((p, p, 1))
    for p in (0.35, 0.30, 0.40, 0.25):
        pairs.append((p, p, 0))
    beta1 = fit_ridge_logistic(pairs, l2=1.0)
    beta2 = fit_ridge_logistic(pairs, l2=1.0)
    assert beta1 == beta2
    assert beta1[0] > 0
    assert 0.0 <= beta1[1] < 1.0
    try:
        fit_ridge_logistic([])
    except ValueError:
        pass
    else:
        raise AssertionError("empty training must fail closed")
