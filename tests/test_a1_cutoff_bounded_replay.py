from dataclasses import replace
from datetime import UTC,datetime,timedelta

from sports_edge_tennis.agents.agent1_surface_elo import HistoricalMatchObservation
from sports_edge_tennis.validation.a1_cutoff_bounded_replay import chronology_filter

T=datetime(2026,11,1,12,tzinfo=UTC)
def h(i):
    return HistoricalMatchObservation(i,1,2,"HARD","ATP_MAIN","ATP_250",3,False,
        T-timedelta(days=1),"COMPLETED",1,T-timedelta(hours=2),T-timedelta(hours=1))

def test_cutoff_replay_quarantines_missing_dates_target_and_future_results():
    rows=[h(1),replace(h(2),match_start_at=None),h(3),
          replace(h(4),as_of=T+timedelta(seconds=1)),
          replace(h(5),match_start_at=T)]
    good,rejected=chronology_filter(rows,cutoff=T,target_ids={3})
    assert [x.match_id for x in good]==[1]
    assert rejected=={"MISSING_START":1,"TARGET_RESULT":1,"FUTURE_RESULT":1,
                      "RESULT_NOT_AFTER_LISTED_START":1}
