"""Synthetic tests for the December 22 Agent 3 soft-network research model."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sports_edge_tennis.validation.agent3_research_soft_network import (
    ResearchMatch, SoftNetworkConfig, SoftNetworkIndex, calibrated_probability,
    fit_logistic_scale, predict_soft_network,
)

START = datetime(2026, 10, 1, tzinfo=UTC)
CUTOFF = datetime(2026, 11, 1, tzinfo=UTC)


def match(mid, p1, p2, winner_side, *, surface="HARD", visible=None,
          start=None):
    return ResearchMatch(
        match_id=mid, player_1_id=p1, player_2_id=p2, winner_side=winner_side,
        surface=surface, match_start_at=start or START,
        visible_at=visible or (START + timedelta(days=1)))


def base_matches():
    rows = []
    mid = 1
    # Players 1 and 2 each played common opponents 10 and 11.
    # Player 1 beat both; player 2 lost to both.
    for opponent in (10, 11):
        rows.append(match(mid, 1, opponent, 1)); mid += 1
        rows.append(match(mid, opponent, 2, 1)); mid += 1
    return rows


def test_soft_network_detects_positive_shared_opponent_edge_and_symmetry():
    index = SoftNetworkIndex(base_matches())
    config = SoftNetworkConfig()
    result = predict_soft_network(index, player_1_id=1, player_2_id=2,
                                  surface="HARD", cutoff=CUTOFF, config=config)
    assert result["status"] == "EXPERIMENTAL_PREDICTION"
    assert result["selection_side"] == 1
    assert result["player_1_probability"] > 0.5
    assert result["diagnostics"]["eligible_common_opponents"] == 2
    assert result["diagnostics"]["kish_ess"] > 1.0
    swapped = predict_soft_network(index, player_1_id=2, player_2_id=1,
                                   surface="HARD", cutoff=CUTOFF, config=config)
    assert swapped["status"] == "EXPERIMENTAL_PREDICTION"
    assert swapped["selection_side"] == 2
    assert abs(swapped["player_1_probability"] + result["player_1_probability"] - 1.0) < 1e-6


def test_future_or_late_visibility_does_not_leak_and_abstains():
    rows = base_matches()
    future = [ResearchMatch(**{**m.__dict__, "visible_at": CUTOFF + timedelta(minutes=1)})
              for m in rows]
    index = SoftNetworkIndex(future)
    result = predict_soft_network(index, player_1_id=1, player_2_id=2,
                                  surface="HARD", cutoff=CUTOFF)
    assert result["status"] == "ABSTAINED"
    assert result["reason"] == "INSUFFICIENT_SOFT_EVIDENCE"


def test_unknown_surface_and_threshold_gates_abstain():
    index = SoftNetworkIndex(base_matches())
    unknown = predict_soft_network(index, player_1_id=1, player_2_id=2,
                                   surface=None, cutoff=CUTOFF)
    assert unknown["reason"] == "UNKNOWN_SURFACE"
    allowed = predict_soft_network(
        index, player_1_id=1, player_2_id=2, surface=None, cutoff=CUTOFF,
        config=SoftNetworkConfig(allow_unknown_surface=True))
    assert allowed["status"] == "EXPERIMENTAL_PREDICTION"
    strict = predict_soft_network(
        index, player_1_id=1, player_2_id=2, surface="HARD", cutoff=CUTOFF,
        config=SoftNetworkConfig(min_common_opponents=3))
    assert strict["reason"] == "INSUFFICIENT_SOFT_EVIDENCE"


def test_cross_surface_and_recency_weighting_reduce_evidence():
    same_surface = SoftNetworkIndex(base_matches())
    cross = SoftNetworkIndex([
        ResearchMatch(**{**m.__dict__, "surface": "CLAY"}) for m in base_matches()
    ])
    config = SoftNetworkConfig()
    same_diag = predict_soft_network(same_surface, player_1_id=1, player_2_id=2,
                                     surface="HARD", cutoff=CUTOFF, config=config)["diagnostics"]
    cross_diag = predict_soft_network(cross, player_1_id=1, player_2_id=2,
                                      surface="HARD", cutoff=CUTOFF, config=config)["diagnostics"]
    assert cross_diag["effective_evidence_sum"] < same_diag["effective_evidence_sum"]


def test_calibration_scale_improves_separation_and_is_monotone():
    pairs = [(-0.4, 0), (-0.2, 0), (0.2, 1), (0.4, 1), (0.3, 1), (-0.3, 0)]
    slope = fit_logistic_scale(pairs)
    assert slope > 0
    low = calibrated_probability(-0.2, slope)
    high = calibrated_probability(0.2, slope)
    assert low < 0.5 < high
    assert 0.05 <= low <= 0.95 and 0.05 <= high <= 0.95
    assert abs(calibrated_probability(0.0, slope) - 0.5) < 1e-9
