"""Fixed-support evaluation for preregistered A2 opponent-context research.

No training, thresholds, database calls or model activation. Input evidence
must be independently verified before it can be called strict PIT.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite, log
from random import Random


@dataclass(frozen=True)
class PairedFixture:
    match_id: int
    tour: str
    surface: str
    winner: int | None
    a1_p1: float | None
    a2_control_p1: float | None
    a2_adjusted_p1: float | None
    evidence_status: str
    exclusion_reason: str | None = None
    uncertainty_block: str | None = None


ARMS = ("A1", "A2_CONTROL", "A2_ADJUSTED", "A1_PLUS_CONTROL", "A1_PLUS_ADJUSTED")


def _valid(p):
    return p is not None and isfinite(p) and 0 < p < 1


def _metrics(pairs):
    n = len(pairs)
    if not n:
        return {"n": 0, "accuracy": None, "brier": None, "log_loss": None}
    return {"n": n, "accuracy": sum((p > .5) == bool(y) for p, y in pairs if p != .5) / n,
            "ties": sum(p == .5 for p, _ in pairs),
            "brier": sum((p-y)**2 for p,y in pairs)/n,
            "log_loss": -sum(y*log(p)+(1-y)*log(1-p) for p,y in pairs)/n}


# Protocol V1: fixed equal-width reliability bins and paired cluster resampling.
# The operator supplies a pre-outcome tournament/day block identifier; missing
# blocks are never silently replaced by independent match-level resampling.
BOOTSTRAP_REPLICATES = 2000
BOOTSTRAP_SEED = 20261210
COMPARISONS = (("A2_ADJUSTED","A2_CONTROL"),("A1_PLUS_ADJUSTED","A1_PLUS_CONTROL"),
               ("A1_PLUS_ADJUSTED","A1"),("A1_PLUS_CONTROL","A1"))


def _calibration(records):
    bins = [[] for _ in range(10)]
    for p,y in records:
        bins[min(9,int(p*10))].append((p,y))
    return [{"lower":i/10,"upper":(i+1)/10,"n":len(b),
             "mean_probability":sum(p for p,_ in b)/len(b) if b else None,
             "observed_player1_win_rate":sum(y for _,y in b)/len(b) if b else None}
            for i,b in enumerate(bins)]


def _loss_vector(prob, y):
    return (int(prob != .5 and (prob > .5) == bool(y)),
            (prob-y)**2, -(y*log(prob)+(1-y)*log(1-prob)))


def _percentile(values, q):
    ordered=sorted(values)
    index=(len(ordered)-1)*q
    lower=int(index)
    return ordered[lower]+(index-lower)*(ordered[min(lower+1,len(ordered)-1)]-ordered[lower])


def _paired_uncertainty(blocks, accepted_count):
    covered=sum(len(rs) for rs in blocks.values())
    result={"method":"paired cluster bootstrap; fixed operator-supplied tournament/day blocks",
            "replicates":BOOTSTRAP_REPLICATES,"seed":BOOTSTRAP_SEED,
            "blocks":len(blocks),"covered":covered,"paired_settled":accepted_count,
            "intervals":{},"status":"UNAVAILABLE"}
    if covered != accepted_count:
        result["reason"]="MISSING_BLOCK_LINEAGE"
        return result
    if len(blocks)<2:
        result["reason"]="INSUFFICIENT_BLOCKS"
        return result
    # Preserve the common fixture set and pairwise contrasts in every draw.
    # Each sampled cluster contributes its entire vector of within-match losses.
    ordered=[blocks[k] for k in sorted(blocks)]
    metrics=("accuracy","brier","log_loss")
    pairs=[(ARMS.index(left),ARMS.index(right)) for left,right in COMPARISONS]
    totals=[]
    for rs in ordered:
        diffs=[[0.0]*3 for _ in pairs]
        for probs,y in rs:
            values=[_loss_vector(p,y) for p in probs]
            for i,(left,right) in enumerate(pairs):
                for j in range(3):
                    diffs[i][j]+=values[left][j]-values[right][j]
        totals.append((len(rs),diffs))
    draws=[[[] for _ in metrics] for _ in pairs]
    rng=Random(BOOTSTRAP_SEED)
    for _ in range(BOOTSTRAP_REPLICATES):
        sample=[totals[rng.randrange(len(totals))] for _ in totals]
        n=sum(size for size,_ in sample)
        for i in range(len(pairs)):
            for j in range(3):
                draws[i][j].append(sum(diffs[i][j] for _,diffs in sample)/n)
    result["intervals"]={left+"_VS_"+right:{
        metric:{"lower":_percentile(draws[i][j],.025),"upper":_percentile(draws[i][j],.975)}
        for j,metric in enumerate(metrics)} for i,(left,right) in enumerate(COMPARISONS)}
    result["status"]="EXPLORATORY_FEW_BLOCKS" if len(blocks)<10 else "COMPUTED"
    return result


def evaluate(rows, *, expected_fixture_ids):
    """Compare fixed five arms on one common support; count every exclusion.

    Exact expected eligible IDs required. Missing rows are not silently dropped.
    Evidence status is an operator assertion, not independent rights proof.
    Tied .5 forecasts receive no directional correct credit.
    """
    expected = tuple(expected_fixture_ids)
    if len(set(expected)) != len(expected) or any(type(i) is not int or i <= 0 for i in expected):
        raise ValueError("invalid eligible fixture register")
    by_id = {}
    for r in rows:
        if r.match_id in by_id or r.match_id not in expected:
            raise ValueError("duplicate or unregistered fixture")
        if r.a2_adjusted_p1 is not None and r.a2_control_p1 is None:
            raise ValueError("adjusted A2 cannot expand control support")
        if r.winner not in (None, 1, 2):
            raise ValueError("invalid outcome orientation")
        by_id[r.match_id] = r
    reasons = Counter()
    coverage = Counter()
    strata = defaultdict(Counter)
    groups = defaultdict(list)
    blocks = defaultdict(list)
    accepted = []
    for mid in expected:
        r = by_id.get(mid)
        if r is None:
            reasons["MISSING_FIXTURE_ROW"] += 1
            coverage["missing_fixture_rows"] += 1
            continue
        counts = strata[(r.tour, r.surface)]
        counts["known_fixture_rows"] += 1
        coverage["known_fixture_rows"] += 1
        if r.evidence_status != "PIT_REVIEWED":
            reasons[r.exclusion_reason or "PIT_EVIDENCE_UNVERIFIED"] += 1
            counts["unverified_rows"] += 1
            coverage["unverified_rows"] += 1
            continue
        if not all(_valid(p) for p in (r.a1_p1,r.a2_control_p1,r.a2_adjusted_p1)):
            reasons[r.exclusion_reason or "INCOMPLETE_COMMON_SUPPORT"] += 1
            counts["incomplete_common_support"] += 1
            coverage["incomplete_common_support"] += 1
            continue
        counts["common_forecast_support"] += 1
        coverage["common_forecast_support"] += 1
        if r.winner is None:
            reasons["UNSETTLED_OR_VOID"] += 1
            counts["supported_unsettled_or_void"] += 1
            coverage["supported_unsettled_or_void"] += 1
            continue
        counts["paired_settled"] += 1
        coverage["paired_settled"] += 1
        a,b,c = r.a1_p1,r.a2_control_p1,r.a2_adjusted_p1
        record = ((a,b,c,(a+b)/2,(a+c)/2), int(r.winner == 1))
        accepted.append(record)
        groups[(r.tour,r.surface)].append(record)
        if isinstance(r.uncertainty_block,str) and r.uncertainty_block.strip():
            blocks[r.uncertainty_block].append(record)

    def score(rs):
        return {arm:_metrics([(p[i],y) for p,y in rs]) for i,arm in enumerate(ARMS)}

    overall = score(accepted)
    comparisons = {}
    for left,right in COMPARISONS:
        comparisons[left+"_VS_"+right] = {
            metric: (overall[left][metric]-overall[right][metric]) if accepted else None
            for metric in ("accuracy","brier","log_loss")}
    def coverage_summary(counts, denominator):
        fields = ("known_fixture_rows", "unverified_rows", "incomplete_common_support",
                  "common_forecast_support", "supported_unsettled_or_void", "paired_settled")
        return {**{k: counts[k] for k in fields}, "denominator": denominator,
                "common_forecast_fraction": counts["common_forecast_support"]/denominator if denominator else None,
                "paired_settled_fraction": counts["paired_settled"]/denominator if denominator else None}

    # Missing rows have no trustworthy tour/surface assignment. Never infer it
    # from the scored sample or advertise conditional stratum rates as full coverage.
    missing = coverage["missing_fixture_rows"]
    return {"eligible":len(expected),"paired_settled":len(accepted),
            "coverage": {**coverage_summary(coverage, len(expected)),
                         "missing_fixture_rows": missing,
                         "denominator_scope": "FROZEN_REGISTER",
                         "stratum_denominators_complete": missing == 0},
            "tour_surface_coverage": {
                tour+"/"+surface: {**coverage_summary(counts, counts["known_fixture_rows"]),
                                  "denominator_scope": "KNOWN_FIXTURE_ROWS" if missing else "FROZEN_REGISTER_STRATUM"}
                for (tour,surface),counts in sorted(strata.items())},
            "exclusions":dict(reasons),"arms":overall,"paired_deltas":comparisons,
            "tour_surface":{tour+"/"+surface:score(rs) for (tour,surface),rs in groups.items()},
            "calibration":{arm:_calibration([(p[i],y) for p,y in accepted]) for i,arm in enumerate(ARMS)},
            "paired_uncertainty":_paired_uncertainty(blocks,len(accepted)),
            "production_promotion":False,"independent_validation_verified":False}
