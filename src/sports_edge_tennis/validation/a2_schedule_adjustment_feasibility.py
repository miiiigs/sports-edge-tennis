"""Isolated schedule-adjustment feasibility test, not a production A2 change.

Fit a neutral point-winning rate with a fixed historical opponent log-odds
offset. The caller must have constructed the offset using information visible
BEFORE each historical match; a current opponent rating is not admissible.
No real corpus loader, model promotion, or provider call.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import exp, isfinite, log


@dataclass(frozen=True)
class Observation:
    match_id: int
    started_at: datetime
    opponent_state_visible_at: datetime
    result_visible_at: datetime
    points: int
    won: int
    opponent_logit_offset: float


def sigmoid(z):
    return 1/(1+exp(-z))


def logit(p):
    return log(p/(1-p))


def estimate(rows, *, cutoff, target_match_id, population_prior, prior_points, adjust):
    if cutoff.utcoffset() is None or not 0 < population_prior < 1 or not isfinite(prior_points) or prior_points <= 0:
        raise ValueError("invalid cutoff or fixed prior")
    seen=set()
    for row in rows:
        if row.match_id in seen or row.match_id == target_match_id:
            raise ValueError("duplicate or target match")
        seen.add(row.match_id)
        if any(t.utcoffset() is None for t in (row.started_at,row.opponent_state_visible_at,row.result_visible_at)):
            raise ValueError("timezone required")
        if not row.opponent_state_visible_at < row.started_at < row.result_visible_at <= cutoff:
            raise ValueError("point-in-time visibility violation")
        if type(row.points) is not int or type(row.won) is not int or not 0 <= row.won <= row.points or row.points <= 0:
            raise ValueError("invalid point counts")
        if not isfinite(row.opponent_logit_offset) or abs(row.opponent_logit_offset)>4:
            raise ValueError("invalid opponent offset")
    if not rows:
        raise ValueError("no evidence; abstain")
    # Same observations and prior in both arms. Solve the strictly monotonic
    # penalized binomial score for the neutral logit. With zero offsets this
    # equals ordinary beta-style pseudo-count shrinkage.
    def score(z):
        return prior_points*(population_prior-sigmoid(z))+sum(
            r.won-r.points*sigmoid(z+(r.opponent_logit_offset if adjust else 0.))
            for r in rows)
    lo,hi=-30.,30.
    for _ in range(100):
        mid=(lo+hi)/2
        if score(mid)>0: lo=mid
        else: hi=mid
    return sigmoid((lo+hi)/2)
