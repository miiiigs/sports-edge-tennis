from datetime import UTC,datetime,timedelta
import pytest
from psycopg.types.json import Jsonb
from sports_edge_tennis.validation.acquisition_book_evidence_reader import read_book_evidence,key_digest
from test_dashboard_issued_picks_postgres import _seed_match,_fv

def test_frozen_keys_and_exact_book_raw_only_presence(db):
    at=datetime.now(UTC)+timedelta(minutes=1)
    mid=_seed_match(db,"BookAudit",at+timedelta(hours=2))
    keys=[(mid,"bet365"),(mid,"pinnacle+30")]
    def read():
        return read_book_evidence(db,keys=keys,expected_digest=key_digest(keys),
                                  window_start=at-timedelta(hours=1),cutoff=at)
    assert {r["stored_presence_state"] for r in read()["rows"]}=={"NO_UNIQUE_STORED_MAPPING"}
    db.execute("INSERT INTO match_source_ids (match_id,source_system,source_match_id) VALUES (%s,'ODDSPAPI','synthetic-event')",(mid,))
    assert {r["stored_presence_state"] for r in read()["rows"]}=={"NO_REPRESENTED_RAW_IN_WINDOW"}
    ingest=_fv(db,"INSERT INTO ingest_runs (source_system,source_dataset,started_at,finished_at,status) VALUES ('ODDSPAPI','synthetic',%s,%s,'COMPLETED') RETURNING ingest_run_id",(at,at))
    raw=_fv(db,"""INSERT INTO raw_odds_observations
        (ingest_run_id,provider_code,provider_event_id,provider_observation_key,received_at,observation_time,
         observation_time_basis,payload_hash,payload_json,adapter_version,normalizer_version)
        VALUES (%s,'ODDSPAPI','synthetic-event','raw-1',%s,%s,'RECEIVE_TIME','hash-1',%s,'test','test')
        RETURNING raw_odds_observation_id""",(ingest,at,at,Jsonb({"bookmakerOdds":{"bet365":{"suspended":True}}})))
    report=read()
    by_book={r["bookmaker"]:r for r in report["rows"]}
    assert by_book["bet365"]["raw_observation_id"]==raw
    assert by_book["bet365"]["stored_presence_state"]=="RAW_PRESENT_PAIR_NOT_ESTABLISHED"
    assert by_book["pinnacle+30"]["stored_presence_state"]=="NO_REPRESENTED_RAW_IN_WINDOW"
    assert not report["market_available_verified"] and report["provider_calls"]==0
    assert "payload" not in str(report) and "decimal_price" not in str(report)
    # A later positive normalized pair is recorded as presence only, and
    # must not leak backward into the original observation cutoff.
    from sports_edge_tennis.odds.normalizer import source_snapshot_id
    from sports_edge_tennis.odds.providers.oddspapi_tennis import build_oddspapi_tennis_observation
    from test_oddspapi_tennis_provider import _event
    later=at+timedelta(seconds=30)
    event=_event()
    event["fixtureId"]="synthetic-event"
    event["bookmakerOdds"]["bet365"]["bookmakerIsActive"]=True
    obs=build_oddspapi_tennis_observation(event_payload=event,received_at=later,
        response_id="synthetic-positive",allowed_bookmakers=("bet365",))
    snap=source_snapshot_id(observation=obs,market=obs.markets[0])
    raw2=_fv(db,"""INSERT INTO raw_odds_observations
        (ingest_run_id,provider_code,provider_event_id,provider_observation_key,received_at,observation_time,
         observation_time_basis,payload_hash,payload_json,adapter_version,normalizer_version)
        VALUES (%s,'ODDSPAPI','synthetic-event',%s,%s,%s,'RECEIVE_TIME','hash-2',%s,'test','test')
        RETURNING raw_odds_observation_id""",(ingest,obs.provider_observation_key,later,later,Jsonb(obs.payload)))
    mapping=_fv(db,"""INSERT INTO provider_bookmaker_mappings
        (provider_code,provider_bookmaker_key,mapping_version,bookmaker_code,normalization_class,effective_from)
        VALUES ('ODDSPAPI','bet365',1,'BET365','OFFERED',%s)
        RETURNING provider_bookmaker_mapping_id""",(at-timedelta(days=1),))
    for side,price in (("PLAYER_1","1.83"),("PLAYER_2","2.06")):
        db.execute("""INSERT INTO odds_snapshots
          (match_id,source_system,bookmaker_code,market_type,selection_type,decimal_price,
           market_status,source_snapshot_id,source_observed_at,as_of,ingested_at,
           raw_odds_observation_id,provider_bookmaker_mapping_id,odds_origin)
          VALUES (%s,'OFFERED','BET365','MATCH_WINNER',%s,%s,'OPEN',%s,%s,%s,%s,%s,%s,'LIVE_PROVIDER')""",
          (mid,side,price,snap,later,later,later,raw2,mapping))
    assert read()["rows"][0]["raw_observation_id"]==raw
    after=read_book_evidence(db,keys=keys,expected_digest=key_digest(keys),
                             window_start=at-timedelta(hours=1),cutoff=later)
    assert after["rows"][0]["stored_presence_state"]=="RECORDED_TWO_OPEN_SIDES"
    assert after["rows"][0]["raw_observation_id"]==raw2
    assert after["rows"][0]["normalized_snapshot_count"]==2
    assert after["rows"][1]["stored_presence_state"]=="NO_REPRESENTED_RAW_IN_WINDOW"
    assert not after["market_available_verified"]

def test_digest_failure_precedes_connection():
    at=datetime.now(UTC)
    with pytest.raises(ValueError,match="digest mismatch"):
        read_book_evidence(None,keys=[(1,"bet365")],expected_digest="0"*64,
                           window_start=at-timedelta(hours=1),cutoff=at)


@pytest.mark.parametrize("conflict", ["receipt_tie", "source_tie", "source_reversal"])
def test_stored_reader_preserves_ambiguous_receipt_sequence(db, conflict):
    at = datetime.now(UTC) + timedelta(minutes=1)
    mid = _seed_match(db, "ReceiptOrder", at + timedelta(hours=2))
    event = f"receipt-order-{mid}"
    db.execute(
        "INSERT INTO match_source_ids (match_id,source_system,source_match_id) VALUES (%s,'ODDSPAPI',%s)",
        (mid,event))
    ingest = _fv(db, """INSERT INTO ingest_runs
        (source_system,source_dataset,started_at,finished_at,status)
        VALUES ('ODDSPAPI','synthetic',%s,%s,'COMPLETED') RETURNING ingest_run_id""",(at,at))
    receipt2 = at if conflict == "receipt_tie" else at + timedelta(seconds=30)
    observed1 = at - timedelta(seconds=10)
    observed2 = (at if conflict == "receipt_tie" else observed1 if conflict == "source_tie"
                 else observed1 - timedelta(seconds=1))
    for index, (receipt, observed) in enumerate(((at,observed1),(receipt2,observed2))):
        _fv(db, """INSERT INTO raw_odds_observations
            (ingest_run_id,provider_code,provider_event_id,provider_observation_key,
             received_at,observation_time,provider_observed_at,observation_time_basis,payload_hash,payload_json,
             adapter_version,normalizer_version)
            VALUES (%s,'ODDSPAPI',%s,%s,%s,%s,%s,'PROVIDER_TIME',%s,%s,'test','test')
            RETURNING raw_odds_observation_id""",
            (ingest,event,f"{event}-raw-{index}",receipt,observed,observed,f"{event}-hash-{index}",
             Jsonb({"bookmakerOdds":{"bet365":{"suspended":index==0}}})))
    keys=[(mid,"bet365"),(mid,"pinnacle+30")]
    report=read_book_evidence(db,keys=keys,expected_digest=key_digest(keys),
                             window_start=at-timedelta(hours=1),cutoff=at+timedelta(minutes=1))
    rows={row["bookmaker"]:row for row in report["rows"]}
    assert rows["bet365"]["stored_presence_state"]=="AMBIGUOUS_STORED_RECEIPT_ORDER"
    assert rows["bet365"]["stored_order_conflict_count"]==1
    assert rows["pinnacle+30"]["stored_presence_state"]=="NO_REPRESENTED_RAW_IN_WINDOW"
    assert not report["market_available_verified"]
