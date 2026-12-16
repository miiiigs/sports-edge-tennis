from datetime import UTC,datetime,timedelta
from sports_edge_tennis.validation.inactive_book_and_cutoff_audit import exact_snapshot,cutoff_pair,feed_for_row
NOW=datetime(2026,11,30,12,tzinfo=UTC)
def pair(raw_id,minutes,*,late=False,inactive=False):
    observed=NOW-timedelta(minutes=minutes)
    received=NOW+timedelta(seconds=1) if late else observed
    legs={str(i):{"players":{"0":{"active":True,"price":2.0,"changedAt":observed.isoformat()}}} for i in (121,122)}
    payload={"bookmakerOdds":{"bet365":{"bookmakerIsActive":not inactive,"suspended":False,
        "markets":{"121":{"marketActive":True,"outcomes":legs}}}}}
    base={"event":"event","observation_key":str(raw_id),"observation_time":observed,"raw_id":raw_id,
        "payload":payload,"observed":observed,"received":received,"raw_created":received,"as_of":observed,
        "ingested":received,"created":received,"status":"OPEN","price":2.0}
    base["snapshot"]=exact_snapshot(base,"bet365")
    return [{**base,"id":raw_id*10+i,"side":side} for i,side in enumerate(("PLAYER_1","PLAYER_2"))]
def test_latest_available_pair_requires_raw_receipt_before_cutoff():
    rows=pair(1,20)+pair(2,10)+pair(3,1,late=True)
    result=cutoff_pair(rows,cutoff=NOW,start=NOW+timedelta(hours=1))
    assert result["bet365"]["raw_id"]==2
    assert result["bet365"]["original_time_qualified"] is False
def test_latest_inactive_state_does_not_fall_back_to_old_open():
    assert not cutoff_pair(pair(1,20)+pair(2,10,inactive=True),cutoff=NOW,start=NOW+timedelta(hours=1))
def test_unknown_lineage_fails_closed():
    rows=pair(1,20)
    rows[0]["snapshot"]="wrong"
    assert feed_for_row(rows[0]) is None
    assert not cutoff_pair(rows,cutoff=NOW,start=NOW+timedelta(hours=1))
