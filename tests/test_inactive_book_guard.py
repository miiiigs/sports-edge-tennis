from datetime import UTC, datetime, timedelta
from hashlib import sha256
from sports_edge_tennis.market.inactive_book_guard import inactive_snapshot_ids
from sports_edge_tennis.odds.normalizer import SNAPSHOT_ID_VERSION, stable_json

NOW=datetime(2026,12,1,tzinfo=UTC)

def row(i,flag,slug="bet365"):
    stamp=NOW+timedelta(minutes=i)
    event="synthetic";key=str(i)
    payload={"bookmakerOdds":{slug:{"bookmakerIsActive":flag}}}
    identity={"provider_code":"ODDSPAPI","provider_event_id":event,
        "provider_bookmaker_key":slug,"provider_market_key":f"{event}:{slug}:121",
        "provider_observation_key":key,"market_type":"MATCH_WINNER","observation_time":stamp}
    snapshot=SNAPSHOT_ID_VERSION+":"+sha256(stable_json(identity).encode()).hexdigest()
    return snapshot,payload,event,key,stamp,stamp,i,i

def test_inactive_does_not_fall_back_to_earlier_active():
    assert inactive_snapshot_ids([row(1,True),row(2,False),row(3,True,"1xbet")])=={1,2}

def test_explicit_reactivation_preserves_old_inactive_exclusion():
    assert inactive_snapshot_ids([row(1,True),row(2,False),row(3,True)])=={2}

def test_exact_feed_separation_and_unknown_lineage():
    a=row(1,False)
    assert inactive_snapshot_ids([("bad",*a[1:]),row(2,True,"pinnacle+30")])==set()


def test_later_unknown_flag_cannot_reopen_inactive_feed():
    assert inactive_snapshot_ids([row(1,True),row(2,False),row(3,None)])=={1,2,3}


def test_unknown_during_inactive_interval_stays_excluded_after_reactivation():
    assert inactive_snapshot_ids([row(4,True),row(3,None),row(2,False),row(1,True)])=={2,3}


def test_unknown_after_explicit_reactivation_does_not_inherit_old_inactive_state():
    assert inactive_snapshot_ids([row(1,False),row(2,True),row(3,None)])=={1}


from sports_edge_tennis.market.inactive_book_guard import raw_suspension_snapshot_ids


def raw_only(i, book, slug="bet365", event="synthetic"):
    return {"bookmakerOdds": {slug: book}}, event, NOW+timedelta(minutes=i), i


def test_raw_only_suspension_blocks_cached_quote_without_normalized_price():
    assert raw_suspension_snapshot_ids([row(1, True), row(2, True)],
        [raw_only(3, {"bookmakerIsActive": False})]) == {1,2}


def test_raw_only_active_does_not_reopen_old_quote():
    assert raw_suspension_snapshot_ids([row(1, True), row(4, None)],
        [raw_only(2, {"bookmakerIsActive": False}),
         raw_only(3, {"bookmakerIsActive": True})]) == {1,4}


def test_withdrawal_latch_keeps_feed_blocked_without_verified_generation():
    """Receipt order is not verified provider generation order.

    The Dec03 withdrawal latch (PR451) deliberately refuses to reopen a feed
    from a later active observation. Reopening requires a separately verified
    generation and complete-pair contract, so every earlier quote in the feed
    stays blocked instead of being silently re-admitted.
    """
    assert raw_suspension_snapshot_ids(
        [row(1, True), row(3, None), row(4, True), row(5, None)],
        [raw_only(2, {"bookmakerIsActive": False})]) == {1, 3, 4, 5}


def test_raw_suspension_is_exact_event_and_bookmaker():
    assert raw_suspension_snapshot_ids([row(1, True), row(2, True, "1xbet")],
        [raw_only(3, {"suspended": True}, event="other"),
         raw_only(4, {"suspended": True}, slug="1xbet")]) == {2}


def test_raw_only_market_or_outcome_inactive():
    rows = [row(1, True)]
    assert raw_suspension_snapshot_ids(rows,
        [raw_only(2, {"markets":{"121":{"marketActive":False}}})]) == {1}
    assert raw_suspension_snapshot_ids(rows,
        [raw_only(2, {"markets":{"121":{"outcomes":{"122":{"players":{"0":{"active":False}}}}}}})]) == {1}
