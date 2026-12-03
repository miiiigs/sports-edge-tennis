from datetime import UTC,datetime,timedelta
import pytest
from psycopg.types.json import Jsonb
from sports_edge_tennis.validation.acquisition_book_evidence_reader import read_book_evidence,key_digest
from test_dashboard_issued_picks_postgres import _seed_match,_fv

def test_frozen_keys_and_exact_book_raw_only_presence(db):
    at=datetime.now(UTC)+timedelta(minutes=1)
    mid=_seed_match(db,"BookAudit",at+timedelta(hours=2),match_version_seen=at)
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

def test_digest_failure_precedes_connection():
    at=datetime.now(UTC)
    with pytest.raises(ValueError,match="digest mismatch"):
        read_book_evidence(None,keys=[(1,"bet365")],expected_digest="0"*64,
                           window_start=at-timedelta(hours=1),cutoff=at)
