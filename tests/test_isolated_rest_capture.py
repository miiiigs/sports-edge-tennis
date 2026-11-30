from datetime import UTC,datetime,timedelta
import json
from types import SimpleNamespace
import pytest
from sports_edge_tennis.live.isolated_rest_capture import VERSION,BOOKS,capture_cycle,load_approval

NOW=datetime(2026,11,30,12,tzinfo=UTC)

def approval(tmp_path,**changes):
    data={"version":VERSION,"scope":"PRIVATE_ENGINEERING_CAPTURE_AND_LEDGER",
        "authorization_reference":"synthetic","retention_reference":"synthetic","allowance_reference":"synthetic",
        "allowance_observed_at":NOW.isoformat(),"expires_at":(NOW+timedelta(minutes=10)).isoformat(),
        "verified_remaining":1000,"tournament_ids":[303],"window_days":3,"max_attempts":4,**changes}
    path=tmp_path/"approval.json";path.write_text(json.dumps(data))
    return load_approval(path,now=NOW)

def test_missing_rights_and_budget_are_rejected(tmp_path):
    for changes in ({"retention_reference":""},{"verified_remaining":503},{"max_attempts":5}):
        with pytest.raises(ValueError):
            approval(tmp_path,**changes)

def test_capture_uses_real_ledger_but_no_canonical_writes(db,tmp_path):
    import psycopg
    from sports_edge_tennis.live.oddspapi_reconciliation import OddspapiEventResolution
    d=tmp_path/"private";d.mkdir(mode=0o700)
    a=approval(tmp_path)
    # Source is a genuinely read-only connection to the isolated CI database.
    event={"fixtureId":"engineering-1","sportId":12,"tournamentId":303,
        "participant1Id":"1","participant2Id":"2","participant1Name":"One","participant2Name":"Two",
        "startTime":(NOW+timedelta(hours=3)).isoformat()}
    def counted(kwargs):
        ledger=kwargs["ledger"]
        row=ledger.reserve(endpoint="synthetic",now=NOW)
        ledger.record(row,success=True,http_status=200)
        assert kwargs["max_attempts"]==1
    def discovery(key,**kw):
        assert kw["require_odds"] is False
        counted(kw);return NOW,[event,{**event,"fixtureId":"outside-scope","tournamentId":999}]
    def board(key,**kw):
        counted(kw)
        legs={str(i):{"players":{"0":{"active":True,"price":2.0,"changedAt":NOW.isoformat()}}} for i in (121,122)}
        return NOW,[{**event,"bookmakerOdds":{kw["bookmaker"]:{"bookmakerIsActive":True,
            "suspended":False,"markets":{"121":{"marketActive":True,"outcomes":legs}}}}}]
    def frozen(*args,**kwargs):
        return {"fixtures":[{"match_id":99}],"unissued_internal":[]}
    with psycopg.connect(db.info.dsn,autocommit=True,options="-c default_transaction_read_only=on") as source:
        report=capture_cycle(source,db,a,d,"synthetic-key",clock=lambda:NOW,discover=discovery,board=board,
            get_census=frozen,reconcile=lambda *a,**kw:OddspapiEventResolution("UNMATCHED",None,None,0,"synthetic"),pace=lambda x:None)
        assert report["status"]=="ENGINEERING_CAPTURED_UNQUALIFIED"
        assert report["original_time_qualified"]==0 and report["provider_attempt_slots"]==4
        assert report["unresolved_canonical_ids"]==[99]
        assert report["no_proposal_in_approved_scope_ids"]==[99]
        assert report["outside_scope_discovery_rows"]==1
        assert len(report["local_readback_receipts"])==4
        assert set(report["books"])==set(BOOKS)
        assert db.execute("SELECT count(*) FROM oddspapi_request_ledger WHERE classification='SHADOW'").fetchone()[0]==4
        for table in ("matches","raw_odds_observations","odds_snapshots","predictions","decisions"):
            assert db.execute("SELECT count(*) FROM "+table).fetchone()[0]==0
        records=[json.loads(p.read_text()) for p in d.glob("preissue-*.json")]
        assert len(records)==6
        assert "synthetic-key" not in str(records)
        assert "outside-scope" not in str(records)
        with pytest.raises(FileExistsError):
            capture_cycle(source,db,a,d,"synthetic-key",clock=lambda:NOW)
