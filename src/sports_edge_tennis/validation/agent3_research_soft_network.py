"""Research-only Agent 3 soft common-opponent network alternative.

This is not production Agent 3, not calibrated for promotion and not an
originally issued forecast.  It implements a transparent, low-dimensional
alternative for measuring whether soft common-opponent evidence can add
defensible predictive value where the production A3 hard support gate abstains.

Evidence construction per player and common opponent:
* completed visible historical matches only (caller supplies original-time
  visibility timestamps; this module excludes anything not before the target
  cutoff);
* recency weight ``2 ** (-age_days / half_life_days)`` with locked 730-day
  half-life and 1460-day lookback;
* cross-surface evidence weight for matches on another surface;
* opponent-strength residual: a win against an opponent with high prior win
  rate receives positive residual relative to the opponent's baseline;
* per-common-opponent evidence is the minimum effective weight of the two
  players; network gap is the weighted mean residual difference;
* Kish effective sample size, neutral-prior shrinkage and a confidence floor
  govern participation.  Unsupported pairs abstain.
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Iterable

VERSION = "A3_RESEARCH_SOFT_COMMON_OPPONENT_V1"


@dataclass(frozen=True)
class ResearchMatch:
    match_id: int
    player_1_id: int
    player_2_id: int
    winner_side: int
    surface: str | None
    match_start_at: datetime | None
    visible_at: datetime

    @property
    def recency_time(self) -> datetime:
        start = self.match_start_at
        visible = self.visible_at.astimezone(UTC)
        if start is None or start.tzinfo is None:
            return visible
        start = start.astimezone(UTC)
        return visible if start > visible else start


@dataclass(frozen=True)
class SoftNetworkConfig:
    half_life_days: int = 730
    lookback_days: int = 1460
    cross_surface_weight: float = 0.65
    edge_min: float = 0.50
    min_common_opponents: int = 2
    min_kish_ess: float = 1.0
    prior_weight: float = 8.0
    logistic_lambda: float = 0.85
    probability_min: float = 0.35
    probability_max: float = 0.65
    activation_floor: float = 0.53
    allow_unknown_surface: bool = False


class SoftNetworkIndex:
    """Index of completed matches with PIT-visible timestamps and prefix outcomes."""

    def __init__(self, matches: Iterable[ResearchMatch]):
        self._player_matches: dict[int, list[tuple[ResearchMatch, int]]] = {}
        self._player_times: dict[int, list[datetime]] = {}
        self._player_prefix_wins: dict[int, list[int]] = {}
        self.match_count = 0
        for match in matches:
            if match.winner_side not in (1, 2) or match.player_1_id == match.player_2_id:
                continue
            self._player_matches.setdefault(match.player_1_id, []).append(
                (match, 1 if match.winner_side == 1 else 0))
            self._player_matches.setdefault(match.player_2_id, []).append(
                (match, 0 if match.winner_side == 1 else 1))
            self.match_count += 1
        for player_id, rows in self._player_matches.items():
            rows.sort(key=lambda item: (item[0].visible_at, item[0].match_id))
            self._player_times[player_id] = [match.visible_at for match, _ in rows]
            prefix = [0]
            for _, won in rows:
                prefix.append(prefix[-1] + won)
            self._player_prefix_wins[player_id] = prefix

    def win_rate_before(self, player_id: int, moment: datetime) -> float:
        times = self._player_times.get(player_id)
        if not times:
            return 0.5
        index = bisect.bisect_left(times, moment)
        if index <= 0:
            return 0.5
        prefix = self._player_prefix_wins[player_id]
        return prefix[index] / index

    def visible_matches_for(self, player_id: int, cutoff: datetime) -> list[tuple[ResearchMatch, int]]:
        rows = self._player_matches.get(player_id, [])
        times = self._player_times.get(player_id, [])
        limit = bisect.bisect_left(times, cutoff)
        return rows[:limit]


def fit_logistic_scale(
    scores: Iterable[tuple[float, int]],
    *,
    initial: float = 0.85,
    l2: float = 0.1,
    iterations: int = 60,
) -> float:
    """Fit a one-parameter parity-preserving logistic scale on score/outcome pairs."""
    rows = [(float(score), int(y)) for score, y in scores]
    slope = float(initial)
    for _ in range(iterations):
        grad = l2 * slope
        hessian = l2
        for score, outcome in rows:
            z = max(-35.0, min(35.0, slope * score))
            p = 1.0 / (1.0 + math.exp(-z))
            grad += (p - outcome) * score
            hessian += (p * (1.0 - p) + 1e-9) * score * score
        if abs(hessian) < 1e-12:
            break
        step = grad / hessian
        slope -= step
        if abs(step) < 1e-10:
            break
    return slope


def calibrated_probability(
    score: float,
    slope: float,
    *,
    probability_min: float = 0.05,
    probability_max: float = 0.95,
) -> float:
    z = max(-35.0, min(35.0, float(slope) * float(score)))
    p = 1.0 / (1.0 + math.exp(-z))
    return round(min(max(p, probability_min), probability_max), 6)


def predict_soft_network(
    index: SoftNetworkIndex,
    *,
    player_1_id: int,
    player_2_id: int,
    surface: str | None,
    cutoff: datetime,
    config: SoftNetworkConfig = SoftNetworkConfig(),
) -> dict[str, Any]:
    if cutoff.tzinfo is None:
        raise ValueError("timezone-aware cutoff required")
    cutoff = cutoff.astimezone(UTC)
    gates: dict[str, Any] = {
        "surface": surface,
        "cutoff_utc": cutoff.isoformat(),
        "allow_unknown_surface": config.allow_unknown_surface,
        "config_version": VERSION,
    }
    if player_1_id <= 0 or player_2_id <= 0 or player_1_id == player_2_id:
        return {"status": "ABSTAINED", "reason": "INVALID_PLAYER_IDS", "gates": gates}
    if surface is None and not config.allow_unknown_surface:
        return {"status": "ABSTAINED", "reason": "UNKNOWN_SURFACE", "gates": gates}
    if surface not in (None, "HARD", "CLAY", "GRASS", "CARPET"):
        return {"status": "ABSTAINED", "reason": "UNSUPPORTED_SURFACE", "gates": gates}
    lookback_start = cutoff - timedelta(days=config.lookback_days)
    p1_matches = index.visible_matches_for(player_1_id, cutoff)
    p2_matches = index.visible_matches_for(player_2_id, cutoff)

    def aggregate(player_id: int, rows: list[tuple[ResearchMatch, int]]) -> dict[int, tuple[float, float]]:
        per_opponent: dict[int, list[tuple[float, float]]] = {}
        for match, won in rows:
            if match.visible_at >= cutoff:
                continue
            anchor = match.recency_time
            if anchor < lookback_start or anchor >= cutoff:
                continue
            age_days = max(0.0, (cutoff - anchor).total_seconds() / 86400.0)
            weight = 2.0 ** (-age_days / config.half_life_days)
            if surface is not None and match.surface is not None and match.surface != surface:
                weight *= config.cross_surface_weight
            elif surface is not None and match.surface is None:
                weight *= config.cross_surface_weight
            if weight <= 0:
                continue
            opponent_id = match.player_2_id if match.player_1_id == player_id else match.player_1_id
            opponent_rate = index.win_rate_before(opponent_id, anchor)
            # Winning against an opponent with a high prior win rate is a
            # positive residual; losing to a weak opponent is negative.
            expected = 1.0 - opponent_rate
            residual = float(won) - expected
            per_opponent.setdefault(opponent_id, []).append((weight, residual))
        out = {}
        for opponent_id, values in per_opponent.items():
            eff = sum(w for w, _ in values)
            if eff <= 0:
                continue
            weighted_residual = sum(w * r for w, r in values) / eff
            out[opponent_id] = (eff, weighted_residual)
        return out

    p1_edges = aggregate(player_1_id, p1_matches)
    p2_edges = aggregate(player_2_id, p2_matches)
    common = sorted(set(p1_edges) & set(p2_edges))
    evidence = []
    for opponent_id in common:
        e1, r1 = p1_edges[opponent_id]
        e2, r2 = p2_edges[opponent_id]
        if e1 < config.edge_min or e2 < config.edge_min:
            continue
        evidence.append((min(e1, e2), r1 - r2))
    effective = sum(w for w, _ in evidence)
    if evidence and effective > 0:
        kish = effective * effective / sum(w * w for w, _ in evidence)
        raw_gap = sum(w * gap for w, gap in evidence) / effective
    else:
        kish = 0.0
        raw_gap = 0.0
    shrink = effective / (effective + config.prior_weight) if effective > 0 else 0.0
    score = raw_gap * shrink
    diagnostics = {
        **gates,
        "raw_common_opponents": len(common),
        "eligible_common_opponents": len(evidence),
        "effective_evidence_sum": round(effective, 8),
        "kish_ess": round(kish, 8),
        "raw_gap": round(raw_gap, 8),
        "shrink_factor": round(shrink, 8),
        "score": round(score, 8),
    }
    if len(evidence) < config.min_common_opponents or kish < config.min_kish_ess:
        return {"status": "ABSTAINED", "reason": "INSUFFICIENT_SOFT_EVIDENCE",
                "diagnostics": diagnostics}
    probability = 1.0 / (1.0 + math.exp(-config.logistic_lambda * score))
    probability = min(max(probability, config.probability_min), config.probability_max)
    side = 1 if probability > 0.5 else 2
    confidence = max(probability, 1.0 - probability)
    if confidence < config.activation_floor:
        return {"status": "ABSTAINED", "reason": "WEAK_SHRUNK_SIGNAL",
                "diagnostics": {**diagnostics, "raw_probability_p1": round(probability, 8)}}
    quantized = round(probability, 6)
    return {
        "status": "EXPERIMENTAL_PREDICTION",
        "reason": None,
        "selection_side": side,
        "confidence": round(confidence, 6),
        "player_1_probability": quantized,
        "diagnostics": diagnostics,
    }
