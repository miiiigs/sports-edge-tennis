from datetime import UTC,datetime,timedelta
import pytest
from sports_edge_tennis.validation.oddspapi_current_board_review import classify_current_pair

NOW=datetime(2026,11,30,12,tzinfo=UTC)
def book():
    return {"bookmakerIsActive":True,"suspended":False,"markets":{"121":{
        "marketActive":True,"outcomes":{str(i):{"players":{"0":{
        "active":True,"price":2.0,"changedAt":(NOW-timedelta(hours=h)).isoformat()
        }}} for i,h in [(121,12),(122,1)]}}}}

def test_quiet_market_is_not_stale_by_change_clock_alone():
    r=classify_current_pair("bet365",book(),received_at=NOW)
    assert r["status"]=="ACTIVE_PAIR_REPORTED_AT_RECEIPT"
    assert r["change_age_seconds"]==43200 and r["change_span_seconds"]==39600
    assert not r["original_time_qualified"]

@pytest.mark.parametrize("key,value",[("bookmakerIsActive",False),("suspended",True)])
def test_active_legs_do_not_override_book_status(key,value):
    b=book(); b[key]=value
    assert classify_current_pair("bet365",b,received_at=NOW)["status"]=="INACTIVE_OR_SUSPENDED"

def test_missing_flags_are_not_assumed():
    b=book(); del b["bookmakerIsActive"]
    assert classify_current_pair("bet365",b,received_at=NOW)["status"]=="COLLECTION_OR_AVAILABILITY_UNVERIFIED"

def test_test_feed_is_not_standard_pinnacle():
    r=classify_current_pair("pinnacle+30",book(),received_at=NOW)
    assert r["feed_status"]=="TEST_FEED_PENDING_PROVIDER_CONFIRMATION"
    assert not r["standard_benchmark_eligible"]
