"""Research-only opponent-context standardization for the frozen A2 control.

No data loading, fitting of hyperparameters, provider calls, persistence or
production integration. Inputs must come from independently reviewed, lawful
point-in-time history manifests. A reference string is not permission proof.
The paired historical sample must reconcile to the unchanged control counts.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from math import exp, isfinite, log, log1p
from typing import Sequence

from sports_edge_tennis.agents.agent2_hierarchical_markov import (
    DEFAULT_CONFIG, PredictionRequest, predict, matchup_serve_probability,
    match_probability,
)

VERSION = "A2_OPPONENT_CONTEXT_SHADOW_V1"


@dataclass(frozen=True)
class OpponentHistory:
    match_id: int
    player_id: int
    opponent_id: int
    surface: str
    match_start: datetime
    strength_as_of: datetime
    strength_available_at: datetime
    stats_available_at: datetime
    serve_won: int
    serve_played: int
    return_won: int
    return_played: int
    opponent_serve: float
    opponent_return: float
    context_serve: float
    strength_reference: str
    stats_reference: str
    rights_reference: str


def _logit(p):
    return log(p) - log1p(-p)


def _sigmoid(x):
    if x >= 0:
        return 1 / (1 + exp(-x))
    v = exp(x)
    return v / (1 + v)


def _validate(rows, expected_ids, state, surface, cutoff):
    if cutoff.utcoffset() is None:
        raise ValueError("naive forecast cutoff")
    ids = [r.match_id for r in rows]
    expected = tuple(expected_ids)
    if (len(ids) != len(set(ids)) or len(expected) != len(set(expected))
            or set(ids) != set(expected) or len(ids) != state.prior_usable_matches):
        raise ValueError("frozen history IDs do not reconcile")
    for r in rows:
        if r.match_id <= 0 or r.player_id != state.player_id or r.opponent_id <= 0 or r.opponent_id == r.player_id:
            raise ValueError("invalid historical identity")
        if r.surface not in {"HARD", "CLAY", "GRASS", "CARPET"}:
            raise ValueError("unknown historical surface")
        clocks = (r.strength_as_of, r.strength_available_at, r.match_start, r.stats_available_at)
        if any(x.utcoffset() is None for x in clocks):
            raise ValueError("naive historical clock")
        if not r.strength_as_of <= r.strength_available_at < r.match_start < r.stats_available_at <= cutoff:
            raise ValueError("opponent strength or statistics not available at required cutoff")
        if any(not isinstance(x, str) or not x.strip() for x in
                (r.strength_reference, r.stats_reference, r.rights_reference)):
            raise ValueError("missing evidence reference")
        if any(not isfinite(p) or not 0 < p < 1 for p in
                (r.opponent_serve, r.opponent_return, r.context_serve)):
            raise ValueError("invalid opponent or population probability")
        for won, played in ((r.serve_won,r.serve_played),(r.return_won,r.return_played)):
            if type(won) is not int or type(played) is not int or not 0 <= won <= played or played <= 0:
                raise ValueError("invalid point totals")
    def totals(rs):
        return tuple(sum(getattr(r,k) for r in rs) for k in
                     ("serve_won","serve_played","return_won","return_played"))
    overall = (state.overall_serve_points_won,state.overall_serve_points_played,
               state.overall_return_points_won,state.overall_return_points_played)
    specific = (state.surface_serve_points_won,state.surface_serve_points_played,
                state.surface_return_points_won,state.surface_return_points_played)
    if totals(rows) != overall or totals([r for r in rows if r.surface == surface]) != specific:
        raise ValueError("control history counts do not reconcile")


def _validate_shared_history(player_1_history, player_2_history):
    """A shared historical match cannot describe two different contests.

    Independently matching marginal point totals is insufficient: a conflicting
    shared match ID could bind opponent context to the wrong fixture. Require
    reciprocal identity, surface, start and point counts for the intersection.
    Missing reciprocal history outside the intersection is not imputed.
    """
    by_id = {row.match_id: row for row in player_2_history}
    for a in player_1_history:
        b = by_id.get(a.match_id)
        if b is None:
            continue
        if (a.opponent_id, b.opponent_id) != (b.player_id, a.player_id):
            raise ValueError("shared history identity mismatch")
        if (a.surface, a.match_start) != (b.surface, b.match_start):
            raise ValueError("shared history fixture metadata mismatch")
        if (a.serve_played != b.return_played or a.return_played != b.serve_played
                or a.serve_won + b.return_won != a.serve_played
                or a.return_won + b.serve_won != a.return_played):
            raise ValueError("shared history reciprocal point totals mismatch")


def _neutral_rate(rows, *, serve, prior, k):
    # Binomial log-likelihood score with the existing prior pseudo-counts.
    # Context offset is zero for a population-average opponent. Solve for the
    # neutral logit, not the actual opponent-conditioned historical win rate.
    points = []
    for r in rows:
        if serve:
            offset = _logit(1-r.opponent_return)-_logit(r.context_serve)
            points.append((r.serve_won,r.serve_played,offset))
        else:
            offset = _logit(1-r.opponent_serve)-_logit(1-r.context_serve)
            points.append((r.return_won,r.return_played,offset))
    successes = k*prior + sum(w for w,n,o in points)
    def expected(x):
        return k*_sigmoid(x) + sum(n*_sigmoid(x+o) for w,n,o in points)
    lo,hi=-40.0,40.0
    for _ in range(90):
        mid=(lo+hi)/2
        if expected(mid)<successes:
            lo=mid
        else:
            hi=mid
    value=_sigmoid((lo+hi)/2)
    if not 0 < value < 1:
        raise ValueError("non-interior neutral probability")
    return value


def _posterior(rows, surface, mu, config):
    specific=[r for r in rows if r.surface==surface]
    serve=_neutral_rate(rows,serve=True,prior=mu,k=float(config.k_serve_overall))
    ret=_neutral_rate(rows,serve=False,prior=1-mu,k=float(config.k_return_overall))
    return (
        Decimal(str(_neutral_rate(specific,serve=True,prior=serve,k=float(config.k_serve_surface)))),
        Decimal(str(_neutral_rate(specific,serve=False,prior=ret,k=float(config.k_return_surface)))),
    )


def compare_request(request: PredictionRequest, player_1_history: Sequence[OpponentHistory],
                    player_2_history: Sequence[OpponentHistory], *,
                    player_1_expected_ids: Sequence[int], player_2_expected_ids: Sequence[int]):
    """Return separate control and candidate. Never widen the control support.

    Caller must independently prove exact historical IDs, rights, orientation,
    original prediction cutoff and the provenance of both opponent rates.
    """
    config=DEFAULT_CONFIG
    control=predict(request,config)
    result={"version":VERSION,"control_p1":control.player_1_probability,
            "candidate_p1":None,"status":"CONTROL_ABSTAINED",
            "production_promotion":False}
    if control.prediction_status!="PREDICTED":
        return result
    _validate(player_1_history,player_1_expected_ids,request.player_1_state,request.surface,request.as_of)
    _validate(player_2_history,player_2_expected_ids,request.player_2_state,request.surface,request.as_of)
    _validate_shared_history(player_1_history,player_2_history)
    mu=control.diagnostics.mu_c
    s1,r1=_posterior(player_1_history,request.surface,float(mu),config)
    s2,r2=_posterior(player_2_history,request.surface,float(mu),config)
    a=matchup_serve_probability(server_serve_probability=s1,returner_return_probability=r2,
                               context_serve_probability=mu,config=config)
    b=matchup_serve_probability(server_serve_probability=s2,returner_return_probability=r1,
                               context_serve_probability=mu,config=config)
    p=(match_probability(player_1_serve_probability=a,player_2_serve_probability=b,
                         scoring_rule_version=request.scoring_rule_version,first_server=1,config=config)
       +match_probability(player_1_serve_probability=a,player_2_serve_probability=b,
                          scoring_rule_version=request.scoring_rule_version,first_server=2,config=config))/Decimal(2)
    result.update(status="RESEARCH_PAIR",candidate_p1=p.quantize(config.probability_quantum),
                  adjusted_surface_serve=(s1,s2),adjusted_surface_return=(r1,r2),
                  history_counts=(len(player_1_history),len(player_2_history)))
    return result
