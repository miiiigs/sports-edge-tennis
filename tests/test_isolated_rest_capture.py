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
        "verified_period_start":(NOW-timedelta(days=10)).isoformat(),"verified_period_end":(NOW+timedelta(days=20)).isoformat(),
        "verified_remaining":1000,"tournament_ids":[303],"window_days":3,"max_attempts":4,**changes}
    path=tmp_path/"approval.json";path.write_text(json.dumps(data))
    return load_approval(path,now=NOW)

def test_missing_rights_and_budget_are_rejected(tmp_path):
    for changes in ({"retention_reference":""},{"verified_remaining":503},{"max_attempts":5}):
        with pytest.raises(ValueError):
            approval(tmp_path,**changes)

def test_capture_uses_real_ledger_but_no_canonical_writes(db,tmp_path,migrated_postgres):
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
        row=ledger.reserve(endpoint="oddspapi tournament odds" if "bookmaker" in kwargs else "oddspapi fixtures",bookmaker=kwargs.get("bookmaker"),now=NOW)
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
    with psycopg.connect(migrated_postgres,autocommit=True,options="-c default_transaction_read_only=on") as source:
        report=capture_cycle(source,db,a,d,"synthetic-key",clock=lambda:NOW,discover=discovery,board=board,
            get_census=frozen,reconcile=lambda *a,**kw:OddspapiEventResolution("UNMATCHED",None,None,0,"synthetic"),pace=lambda x:None)
        assert report["status"]=="ENGINEERING_CAPTURED_UNQUALIFIED"
        assert report["original_time_qualified"]==0 and report["provider_attempt_slots"]==4
        assert report["ledger_reserved_count"]==report["ledger_http_200_count"]==4
        assert report["unresolved_canonical_ids"]==[99]
        assert report["no_proposal_in_approved_scope_ids"]==[99]
        assert report["outside_scope_discovery_rows"]==1
        assert len(report["local_readback_receipts"])==5
        assert set(report["books"])==set(BOOKS)
        assert db.execute("SELECT count(*) FROM oddspapi_request_ledger WHERE classification='SHADOW'").fetchone()[0]==4
        for table in ("matches","raw_odds_observations","odds_snapshots","predictions","decisions"):
            assert db.execute("SELECT count(*) FROM "+table).fetchone()[0]==0
        records=[json.loads(p.read_text()) for p in d.glob("preissue-*.json")]
        assert len(records)==10
        assert len(report["request_intents"])==4
        assert all(slot["status"]=="RECEIVED" for slot in report["collection_slots"])
        assert "synthetic-key" not in str(records)
        assert "outside-scope" not in str(records)
        from sports_edge_tennis.validation.isolated_capture_verify import verify_capture
        final_path=next(p for p in d.glob("preissue-*.json") if json.loads(p.read_text())["phase"]=="FINAL")
        verified=verify_capture(final_path)
        assert verified["local_integrity_verified"] and verified["verified_phase_files"]==5
        assert not verified["independent_receipt_verified"]
        assert verified["coverage"]["mapping_stage_counts"]=={"NO_PROPOSAL_IN_CAPTURE_SCOPE":1}
        damaged=d/report["local_readback_receipts"][1]["file"]
        damaged.write_bytes(damaged.read_bytes()+b" ")
        with pytest.raises(ValueError,match="receipt hash mismatch"):
            verify_capture(final_path)
        with pytest.raises(FileExistsError):
            capture_cycle(source,db,a,d,"synthetic-key",clock=lambda:NOW)
        other=tmp_path/"other-private";other.mkdir(mode=0o700)
        with pytest.raises(FileExistsError,match="shared request ledger"):
            capture_cycle(source,db,a,other,"synthetic-key",clock=lambda:NOW)


@pytest.fixture(params=[22,26],ids=["production-schema-0022","latest-schema-0026"])
def capture_schema(db,request):
    # The isolated CI database starts empty. Never use these down migrations on
    # production. Restore schema before the db fixture performs its cleanup.
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    entries=json.loads((root/"db/migrations/manifest.json").read_text())["migrations"][22:]
    removed=[]
    try:
        if request.param==22:
            for entry in reversed(entries):
                db.execute((root/entry["down"]).read_text(encoding="utf-8"))
                removed.append(entry)
            assert db.execute("SELECT to_regclass('public.forward_originals') IS NULL").fetchone()[0]
            assert db.execute("SELECT to_regclass('public.prediction_feature_snapshots') IS NULL").fetchone()[0]
        yield request.param
    finally:
        db.rollback()
        while removed:
            entry=removed[-1]
            db.execute((root/entry["up"]).read_text(encoding="utf-8"))
            removed.pop()


def test_real_canonical_census_and_proposal_remain_unapproved(db,tmp_path,migrated_postgres,capture_schema):
    """Actual PostgreSQL discovery denominator and identity query; synthetic HTTP."""
    import psycopg
    from sports_edge_tennis.live.oddspapi_reconciliation import reconcile_oddspapi_event
    now=datetime.now(UTC)
    start=now+timedelta(hours=3)
    def insert(sql,args=()):
        return db.execute(sql,args).fetchone()[0]
    tour=insert("INSERT INTO tournaments(canonical_name,tour_scope,competition_tier) VALUES ('Synthetic Open','ATP_MAIN','ATP_250') RETURNING tournament_id")
    edition=insert("INSERT INTO tournament_editions(tournament_id,season_year,edition_name,surface,start_date,end_date) VALUES (%s,%s,'Synthetic','HARD',%s,%s) RETURNING tournament_edition_id",(tour,start.year,now.date(),start.date()))
    canonical=[]
    for names in (("Pilot One","Pilot Two"),("Other Three","Other Four")):
        p1,p2=[insert("INSERT INTO players(canonical_name) VALUES (%s) RETURNING player_id",(name,)) for name in names]
        match=insert("INSERT INTO matches(tournament_edition_id) VALUES (%s) RETURNING match_id",(edition,))
        version=insert("""INSERT INTO match_versions(match_id,player_1_id,player_2_id,match_start_at,
            tour_scope,competition_tier,surface,round_code,best_of_sets,qualifying_flag,match_status,
            source_observed_at,as_of) VALUES (%s,%s,%s,%s,'ATP_MAIN','ATP_250','HARD','R32',3,FALSE,
            'SCHEDULED',%s,%s) RETURNING match_version_id""",(match,p1,p2,start,now,now))
        db.execute("INSERT INTO match_source_ids(match_id,match_version_id,source_system,source_match_id) VALUES (%s,%s,'API_TENNIS',%s)",(match,version,f"synthetic-api-{match}"))
        canonical.append(match)
    cutoff=datetime.now(UTC)
    data={"version":VERSION,"scope":"PRIVATE_ENGINEERING_CAPTURE_AND_LEDGER",
        "authorization_reference":"synthetic","retention_reference":"synthetic","allowance_reference":"synthetic",
        "allowance_observed_at":cutoff.isoformat(),"expires_at":(cutoff+timedelta(minutes=10)).isoformat(),
        "verified_period_start":(cutoff-timedelta(days=10)).isoformat(),"verified_period_end":(cutoff+timedelta(days=20)).isoformat(),
        "verified_remaining":1000,"tournament_ids":[303],"window_days":3,"max_attempts":4}
    p=tmp_path/"actual-schema-approval.json";p.write_text(json.dumps(data))
    a=load_approval(p,now=cutoff)
    d=tmp_path/"actual-schema";d.mkdir(mode=0o700)
    event={"fixtureId":"candidate-only","sportId":12,"tournamentId":303,
        "participant1Id":"101","participant2Id":"202","participant1Name":"Pilot One",
        "participant2Name":"Pilot Two","startTime":start.isoformat()}
    def reply(key,**kwargs):
        ledger=kwargs["ledger"];row=ledger.reserve(endpoint="oddspapi tournament odds" if "bookmaker" in kwargs else "oddspapi fixtures",bookmaker=kwargs.get("bookmaker"),now=cutoff)
        ledger.record(row,success=True,http_status=200)
        return cutoff,[event]
    tracked=("matches","match_versions","match_source_ids","player_source_ids",
        "tournament_source_ids","raw_odds_observations","odds_snapshots","predictions","decisions")
    def counts():
        return {name:db.execute("SELECT count(*) FROM "+name).fetchone()[0] for name in tracked}
    before=counts()
    with psycopg.connect(migrated_postgres,autocommit=True,options="-c default_transaction_read_only=on") as source:
        result=capture_cycle(source,db,a,d,"synthetic-key",clock=lambda:cutoff,
            discover=reply,board=reply,pace=lambda _:None)
    assert result["status"]=="ENGINEERING_CAPTURED_UNQUALIFIED"
    assert sorted(result["canonical_internal"])==canonical
    assert sorted(result["canonical_unissued"])==canonical
    assert result["canonical_proposal_status"]==[
        {"match_id":canonical[0],"proposed_provider_ids":["candidate-only"],"status":"SINGLE_UNAPPROVED_PROPOSAL"},
        {"match_id":canonical[1],"proposed_provider_ids":[],"status":"NO_PROPOSAL_IN_APPROVED_SCOPE"}]
    assert result["unresolved_canonical_ids"]==canonical
    assert result["no_proposal_in_approved_scope_ids"]==[canonical[1]]
    assert counts()==before


def test_fixture_level_diagnostic_distinguishes_missing_and_duplicate_boards():
    from sports_edge_tennis.validation.isolated_capture_verify import diagnose_coverage
    def row(event,match):
        return {"fixtureId":event,"proposed_match_id":match,"resolution":"EXACT","reason":"NAME_TIME"}
    discovery={"rows":[row("a",1),row("b",2),row("c",2)]}
    active={"fixture":{"fixtureId":"a"},"review":{"status":"ACTIVE_PAIR_REPORTED_AT_RECEIPT"}}
    r=diagnose_coverage([1,2,3],discovery,{"bet365":[active],"1xbet":[active,active],"pinnacle+30":[]})
    assert r["fixtures"][0]["feeds"]=={"bet365":"ACTIVE_PAIR_REPORTED_AT_RECEIPT","1xbet":"DUPLICATE_BOARD_FIXTURE","pinnacle+30":"BOARD_FIXTURE_MISSING"}
    assert r["fixtures"][1]["stage"]=="MULTIPLE_UNAPPROVED_PROPOSALS"
    assert r["fixtures"][2]["stage"]=="NO_PROPOSAL_IN_CAPTURE_SCOPE"
    assert all(not x["provider_absence_proven"] and not x["mapping_approved"] for x in r["fixtures"])


@pytest.mark.parametrize("cycle_limit,monthly_limit,reserve",[(3,5000,500),(5,503,500)])
def test_insufficient_complete_cycle_budget_blocks_before_claim(db,tmp_path,migrated_postgres,monkeypatch,cycle_limit,monthly_limit,reserve):
    import psycopg
    from sports_edge_tennis.live.oddspapi_ledger import OddspapiBudgetExceeded
    monkeypatch.setenv("ODDSPAPI_PER_CYCLE_LIMIT",str(cycle_limit))
    monkeypatch.setenv("ODDSPAPI_MONTHLY_LIMIT",str(monthly_limit))
    monkeypatch.setenv("ODDSPAPI_MONTHLY_RESERVE",str(reserve))
    a=approval(tmp_path)
    d=tmp_path/"blocked";d.mkdir(mode=0o700)
    def forbidden(*args,**kwargs):
        pytest.fail("must not call provider")
    with psycopg.connect(migrated_postgres,autocommit=True,options="-c default_transaction_read_only=on") as source:
        with pytest.raises(OddspapiBudgetExceeded,match="complete engineering cycle"):
            capture_cycle(source,db,a,d,"synthetic",clock=lambda:NOW,discover=forbidden,board=forbidden)
    assert list(d.iterdir())==[]
    assert db.execute("SELECT count(*) FROM oddspapi_request_ledger").fetchone()[0]==0


def test_readiness_inspection_does_not_reserve_or_claim(db,migrated_postgres):
    import psycopg
    from sports_edge_tennis.live.isolated_rest_capture import inspect_readiness
    with psycopg.connect(migrated_postgres,autocommit=True,options="-c default_transaction_read_only=on") as source:
        r=inspect_readiness(source,now=datetime.now(UTC))
    assert r["provider_calls"]==r["database_writes"]==0
    assert r["execution_authorized"] is False
    assert r["budget"]["provider_allowance_independently_verified"] is False
    assert r["budget"]["ledger_used"]==0
    assert db.execute("SELECT count(*) FROM oddspapi_request_ledger").fetchone()[0]==0


def test_real_transport_and_ledger_stop_on_http_429(db,tmp_path,migrated_postgres,monkeypatch):
    import psycopg
    from sports_edge_tennis.live import oddspapi
    now=datetime.now(UTC)
    data={"version":VERSION,"scope":"PRIVATE_ENGINEERING_CAPTURE_AND_LEDGER",
        "authorization_reference":"synthetic","retention_reference":"synthetic","allowance_reference":"synthetic",
        "allowance_observed_at":now.isoformat(),"expires_at":(now+timedelta(minutes=10)).isoformat(),
        "verified_period_start":(now-timedelta(days=10)).isoformat(),"verified_period_end":(now+timedelta(days=20)).isoformat(),
        "verified_remaining":1000,"tournament_ids":[303],"window_days":3,"max_attempts":4}
    path=tmp_path/"transport-approval.json";path.write_text(json.dumps(data))
    d=tmp_path/"transport";d.mkdir(mode=0o700)
    calls=[]
    def reply(url,params,timeout):
        calls.append(url)
        assert "hasOdds" not in params and "bookmakers" not in params
        return SimpleNamespace(status_code=429)
    monkeypatch.setattr(oddspapi.requests,"get",reply)
    with psycopg.connect(migrated_postgres,autocommit=True,options="-c default_transaction_read_only=on") as source:
        r=capture_cycle(source,db,load_approval(path,now=now),d,"synthetic",pace=lambda _:None)
    assert len(calls)==r["provider_attempt_slots"]==r["ledger_reserved_count"]==1
    assert r["ledger_http_200_count"]==0
    assert r["transport_failure_kind"]=="HTTP_429"
    assert r["status"]=="CAPTURE_STOPPED"
    assert r["transport_failure_category"]=="UNKNOWN_429"
    assert r["missing_boards"]==list(BOOKS)
    assert r["ledger_receipts"][0]["http_status"]==429
    from sports_edge_tennis.validation.isolated_capture_verify import verify_capture
    final_path=next(p for p in d.glob("preissue-*.json") if json.loads(p.read_text())["phase"]=="FINAL")
    verified=verify_capture(final_path)
    assert verified["capture_status"]=="CAPTURE_STOPPED" and verified["coverage"] is None
    assert verified["verified_http_receipt_files"]==1 and verified["verified_intent_files"]==1

def test_verified_period_cannot_cross_renewal(tmp_path):
    with pytest.raises(ValueError, match="verified paid subscription period"):
        approval(tmp_path, verified_period_end=(NOW+timedelta(minutes=1)).isoformat())


@pytest.mark.parametrize("code,category", [
    ("REQUEST_LIMIT_EXCEEDED","REQUEST_LIMIT_EXCEEDED"),
    ("RATE_LIMIT_EXCEEDED","TEMPORARY_RATE_LIMIT"),
    ("UNRECOGNIZED","UNKNOWN_429"),
])
def test_quota_codes_are_allowlisted_without_provider_text(code,category):
    from sports_edge_tennis.live.oddspapi import _quota_429_category
    assert _quota_429_category(SimpleNamespace(json=lambda:{"code":code,"message":"private"}))==category


def test_exhaustion_is_never_retried_even_with_transport_retry_budget(monkeypatch):
    from sports_edge_tennis.live import oddspapi
    from sports_edge_tennis.live.transport import TransportError
    calls=[]
    def reply(*args,**kwargs):
        calls.append(1)
        return SimpleNamespace(status_code=429,json=lambda:{"code":"REQUEST_LIMIT_EXCEEDED"})
    monkeypatch.setattr(oddspapi.requests,"get",reply)
    with pytest.raises(TransportError) as caught:
        oddspapi._get_json("https://example.invalid",params={},timeout=1,label="synthetic",max_attempts=3)
    assert caught.value.category=="REQUEST_LIMIT_EXCEEDED"
    assert len(calls)==1


@pytest.mark.parametrize("row,expected",[
    ({}, "MISSING_BOOKMAKER"),
    ({"bookmakerOdds":[]}, "MALFORMED_RESPONSE"),
    ({"bookmakerOdds":{"pinnacle":{}}}, "MISSING_BOOKMAKER"),
    ({"bookmakerOdds":{"pinnacle+30":{}}}, "MISSING_MARKET"),
    ({"bookmakerOdds":{"pinnacle+30":{"markets":{"121":{}}}}}, "MISSING_SIDE"),
])
def test_first_parser_rejection_preserves_original_shape(row,expected):
    from sports_edge_tennis.live.isolated_rest_capture import _board_evidence
    result=_board_evidence(row,"pinnacle+30",NOW)
    assert result["first_parser_rejection"]==expected
    assert result["feed"]=="pinnacle+30"
    assert not result["review"]["standard_benchmark_eligible"]


def test_supplier_identity_and_unknown_clock():
    from sports_edge_tennis.live.isolated_rest_capture import board_identity_status
    row={"fixtureId":"a","sportId":12,"tournamentId":303,"seasonId":77,
         "participant1Id":"1","participant2Id":"2","startTime":NOW.isoformat()}
    assert board_identity_status(row,row)=="SUPPLIER_IDENTITY_CONTINUITY_ONLY"
    assert board_identity_status(row,{**row,"seasonId":78})=="EDITION_CHANGED"
    assert board_identity_status(row,{**row,"participant1Id":"2","participant2Id":"1"})=="PLAYER_ORDER_OR_ID_CHANGED"
    assert board_identity_status(row,{**row,"startTime":None})=="SCHEDULE_CLOCK_UNKNOWN"
    assert board_identity_status(row,{**row,"startTime":(NOW+timedelta(hours=1)).isoformat()})=="SCHEDULE_CHANGED"
    assert board_identity_status(row,{**row,"seasonId":None})=="IDENTITY_FIELDS_UNKNOWN"


def test_bounded_partial_plan_preserves_deferred_chunks(tmp_path):
    from sports_edge_tennis.live.isolated_rest_capture import plan_board_slots
    with pytest.raises(ValueError):
        approval(tmp_path,tournament_ids=list(range(1,7)))
    a=approval(tmp_path,tournament_ids=list(range(1,7)),partial_schedule=True,feed_keys=list(BOOKS))
    slots=plan_board_slots(a["tournament_ids"],BOOKS,2)
    assert len(slots)==6
    assert [s["status"] for s in slots]==["NOT_STARTED"]*2+["DEFERRED_BUDGET"]*4
    assert [s["feed"] for s in slots[:3]]==list(BOOKS)
    assert all(s["tournament_ids"]==[6] for s in slots[3:])
    assert all(s["tournament_ids"]==[1,2,3,4,5] for s in slots[:3])


def test_partial_capture_does_not_exceed_shared_cycle_budget(db,tmp_path,migrated_postgres,monkeypatch):
    import psycopg
    monkeypatch.setenv("ODDSPAPI_PER_CYCLE_LIMIT","2")
    a=approval(tmp_path,partial_schedule=True,feed_keys=list(BOOKS),tournament_ids=list(range(1,7)))
    d=tmp_path/"partial"; d.mkdir(mode=0o700)
    calls=[]
    def reply(key,**kw):
        intent=[json.loads(p.read_text()) for p in d.glob("preissue-*.json")]
        assert sum(r.get("phase")=="REQUEST_INTENT" for r in intent)==len(calls)+1
        ledger=kw["ledger"]
        book=kw.get("bookmaker")
        entry=ledger.reserve(endpoint="oddspapi tournament odds" if book else "oddspapi fixtures",bookmaker=book,now=NOW)
        ledger.record(entry,success=True,http_status=200)
        calls.append((book,kw.get("tournament_ids")))
        return NOW,[]
    with psycopg.connect(migrated_postgres,autocommit=True,options="-c default_transaction_read_only=on") as source:
        r=capture_cycle(source,db,a,d,"synthetic",clock=lambda:NOW,discover=reply,board=reply,
            get_census=lambda *a,**kw:{"fixtures":[],"unissued_internal":[]},pace=lambda _:None)
    assert calls==[(None,None),(BOOKS[0],[1,2,3,4,5])]
    assert r["provider_attempt_slots"]==r["ledger_reserved_count"]==2
    assert r["status"]=="ENGINEERING_PARTIAL_CAPTURED_UNQUALIFIED"
    assert [s["status"] for s in r["collection_slots"]]==["RECEIVED"]+["DEFERRED_BUDGET"]*5
    assert r["original_time_qualified"]==0
    from sports_edge_tennis.validation.isolated_capture_verify import verify_capture
    final_path=next(p for p in d.glob("preissue-*.json") if json.loads(p.read_text())["phase"]=="FINAL")
    verified=verify_capture(final_path)
    assert verified["verified_phase_files"]==3 and verified["verified_intent_files"]==2
    assert verified["slot_status_counts"]=={"RECEIVED":1,"DEFERRED_BUDGET":5}
    damaged=d/r["request_intents"][1]["file"]
    damaged.write_bytes(damaged.read_bytes()+b" ")
    with pytest.raises(ValueError,match="receipt hash mismatch"):
        verify_capture(final_path)


def test_partial_rotation_and_entitled_slug_validation(tmp_path):
    from sports_edge_tennis.live.isolated_rest_capture import plan_board_slots
    with pytest.raises(ValueError,match="explicit entitled"):
        approval(tmp_path,partial_schedule=True)
    with pytest.raises(ValueError,match="exact configured"):
        approval(tmp_path,partial_schedule=True,feed_keys=["pinnacle"])
    a=approval(tmp_path,partial_schedule=True,feed_keys=["bet365","1xbet"],
        tournament_ids=list(range(1,7)),slot_offset=2)
    slots=plan_board_slots(a["tournament_ids"],a["feed_keys"],2,offset=a["slot_offset"])
    assert [(s["feed"],s["tournament_ids"]) for s in slots[:2]]==[("bet365",[6]),("1xbet",[6])]
    assert all(s["status"]=="DEFERRED_BUDGET" for s in slots[2:])


def test_restart_preserves_watermark_and_suspension_latch(tmp_path):
    from sports_edge_tennis.live.isolated_rest_capture import (
        _board_evidence, recovery_state, read_local_recovery, persist_private_report,
    )
    fixture={"fixtureId":"a","sportId":12,"tournamentId":303,"seasonId":77,
             "participant1Id":"1","participant2Id":"2","startTime":(NOW+timedelta(hours=1)).isoformat()}
    feed="bet365"
    def item(price=2.0,suspended=False,changed=NOW):
        legs={str(i):{"players":{"0":{"active":True,"price":price,"changedAt":changed.isoformat()}}}
              for i in (121,122)}
        row={**fixture,"bookmakerOdds":{feed:{"bookmakerIsActive":True,"suspended":suspended,
            "markets":{"121":{"marketActive":True,"outcomes":legs}}}}}
        return {**_board_evidence(row,feed,NOW+timedelta(minutes=1)),
                "identity_status":"SUPPLIER_IDENTITY_CONTINUITY_ONLY"}
    d=tmp_path/"history";d.mkdir(mode=0o700)
    first=recovery_state(item(),None,NOW)
    assert first["status"]=="FIRST_PAIR_OBSERVED"
    suspended=recovery_state(item(suspended=True),first,NOW+timedelta(seconds=1))
    assert suspended["review_latched"] and suspended["watermark"]==first["watermark"]
    persist_private_report(d,{"version":VERSION,"phase":"BOARD_RECEIVED","feed":feed,
        "receipt":suspended["receipt"],"recovery_rows":[suspended]})
    previous,pending=read_local_recovery(d,before=NOW+timedelta(seconds=2))
    assert pending==0 and previous[("a",feed)]==suspended
    conflict=recovery_state(item(price=1.9),previous[("a",feed)],NOW+timedelta(seconds=2))
    assert conflict["status"]=="CONFLICTING_PRICE_AT_SAME_CLOCK"
    assert conflict["watermark"]==first["watermark"]
    recovered=recovery_state(item(price=1.9,changed=NOW+timedelta(seconds=2)),conflict,NOW+timedelta(seconds=3))
    assert recovered["status"]=="RETURN_AFTER_BLOCK_REVIEW"
    assert recovered["review_latched"]


def test_missing_board_does_not_carry_forward_open_pair():
    from sports_edge_tennis.live.isolated_rest_capture import recovery_state
    fixture={"fixtureId":"a","sportId":12,"tournamentId":303,"seasonId":77,
             "participant1Id":"1","participant2Id":"2","startTime":NOW.isoformat()}
    item={"fixture":fixture,"feed":"bet365","identity_status":"BOARD_FIXTURE_MISSING",
          "first_parser_rejection":"BOARD_FIXTURE_MISSING","selected_board":{}}
    state=recovery_state(item,None,NOW)
    assert state["status"]=="BOARD_FIXTURE_MISSING"
    assert state["review_latched"] and state["watermark"] is None


@pytest.mark.parametrize("payload",[[{"fixtureId":"valid"},None],{"fixtures":[42]},[{}]])
def test_strict_isolated_fixture_parser_does_not_drop_malformed_rows(payload):
    from sports_edge_tennis.live.oddspapi import _fixture_list
    from sports_edge_tennis.live.transport import TransportError
    with pytest.raises(TransportError,match="malformed fixture row"):
        _fixture_list(payload,strict=True)
    assert isinstance(_fixture_list(payload),list)


@pytest.mark.parametrize("malformed_json",[False,True])
def test_http_receipt_survives_failed_decode_or_fixture_parse(monkeypatch,malformed_json):
    from sports_edge_tennis.live import oddspapi
    from sports_edge_tennis.live.transport import TransportError
    observed=[]
    def decode():
        assert observed==[(200,NOW)]
        if malformed_json:
            raise ValueError("synthetic malformed JSON")
        return {"fixtures":[{"fixtureId":"valid"},None]}
    monkeypatch.setattr(oddspapi.requests,"get",lambda *args,**kwargs:SimpleNamespace(status_code=200,json=decode))
    with pytest.raises(TransportError) as error:
        oddspapi.fetch_oddspapi_tennis_fixtures("synthetic",from_at=NOW,to_at=NOW+timedelta(hours=1),
            require_odds=False,max_attempts=1,clock=lambda:NOW,strict_fixture_rows=True,
            response_observer=lambda status,receipt:observed.append((status,receipt)))
    assert error.value.kind=="PARSE" and observed==[(200,NOW)]


def test_restart_chain_never_erases_prior_watermark_or_review_latch(tmp_path):
    from sports_edge_tennis.live.isolated_rest_capture import (
        read_local_recovery, persist_private_report,
    )
    fixture={"fixtureId":"a","sportId":12,"tournamentId":303,"seasonId":77,
             "participant1Id":"1","participant2Id":"2","startTime":(NOW+timedelta(hours=1)).isoformat()}
    feed="bet365"
    marks=[{"changed_at":NOW.isoformat(),"book_changed_at":NOW.isoformat(),"price":"2.0"}]*2
    first={"fixture":fixture,"feed":feed,"receipt":NOW.isoformat(),
           "status":"FIRST_PAIR_OBSERVED","watermark":marks,"review_latched":False}
    d=tmp_path/"chain";d.mkdir(mode=0o700)
    def save(item,slot):
        persist_private_report(d,{"version":VERSION,"phase":"BOARD_RECEIVED","feed":feed,
            "approval_sha256":"synthetic","slot":slot,"receipt":item["receipt"],"recovery_rows":[item]})
    save(first,1)
    # Later suspension-only/legacy state loses its local watermark.
    save({**first,"receipt":(NOW+timedelta(seconds=1)).isoformat(),
          "status":"SUSPENSION_OR_INACTIVE_REVIEW","watermark":None,"review_latched":True},2)
    state,_=read_local_recovery(d,before=NOW+timedelta(seconds=5))
    assert state[("a",feed)]["watermark"]==marks
    assert state[("a",feed)]["status"]=="HISTORY_WATERMARK_MISSING"
    # An allegedly healthy later checkpoint cannot clear the earlier review latch.
    save({**first,"receipt":(NOW+timedelta(seconds=2)).isoformat()},3)
    state,_=read_local_recovery(d,before=NOW+timedelta(seconds=5))
    assert state[("a",feed)]["review_latched"]
    assert state[("a",feed)]["status"]=="HISTORY_LATCH_RETAINED"
    # Same provider clock, different value remains contradictory after restart.
    save({**first,"receipt":(NOW+timedelta(seconds=3)).isoformat(),
          "watermark":[{**leg,"price":"1.9"} for leg in marks]},4)
    state,_=read_local_recovery(d,before=NOW+timedelta(seconds=5))
    assert state[("a",feed)]["watermark"]==marks
    assert state[("a",feed)]["status"]=="HISTORY_PRICE_CONFLICT"
