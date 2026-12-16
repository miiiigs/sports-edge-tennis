from datetime import datetime,timedelta,timezone
from dataclasses import replace
import pytest
from sports_edge_tennis.validation.a2_schedule_adjustment_feasibility import Observation,estimate,sigmoid,logit

T=datetime(2026,11,1,tzinfo=timezone.utc)
def row(i,offset,truth=.65):
    start=T-timedelta(days=10+i)
    return Observation(i,start,start-timedelta(minutes=5),start+timedelta(hours=2),
        1000,round(1000*sigmoid(logit(truth)+offset)),offset)

def run(rows,adjust):
    return estimate(rows,cutoff=T,target_match_id=999,population_prior=.65,
                    prior_points=150,adjust=adjust)

def test_schedule_confounding_is_removed_in_known_synthetic_case():
    easy=[row(i,.5) for i in range(5)]
    hard=[row(i,-.5) for i in range(5)]
    assert run(easy,False)>run(hard,False)
    assert abs(run(easy,True)-.65)<.001
    assert abs(run(hard,True)-.65)<.001

def test_neutral_offsets_same_as_existing_pseudocount_shrinkage():
    rows=[row(i,0,truth=.7) for i in range(5)]
    expected=(sum(r.won for r in rows)+150*.65)/(5000+150)
    assert run(rows,True)==pytest.approx(expected)
    assert run(rows,False)==pytest.approx(expected)

@pytest.mark.parametrize("bad",[replace(row(1,.5),opponent_state_visible_at=T),
    replace(row(1,.5),result_visible_at=T+timedelta(seconds=1)),
    replace(row(1,.5),match_id=999)])
def test_future_or_target_information_rejected(bad):
    with pytest.raises(ValueError):
        run([bad],True)
