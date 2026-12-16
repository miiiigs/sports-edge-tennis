from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from sports_edge_tennis.live.approved_preissue_collection import (
    ApprovedFixture, _ready, collect_approved_preissue,
)
from sports_edge_tennis.live.oddspapi_ledger import OddspapiAttemptCap, OddspapiLedgerConfig

NOW=datetime(2026,11,30,12,tzinfo=UTC)
def fixture():
    return ApprovedFixture(1,1,"api-1","op-1",303,"101","202","DIRECT",
                           NOW+timedelta(hours=3),"approved synthetic fixture")

def test_actual_schema_preflight_has_no_candidate_on_empty_db(db):
    assert not _ready(db,fixture(),NOW)

def test_unverified_retention_never_calls_provider():
    def forbidden(*args,**kwargs):
        raise AssertionError("provider call forbidden")
    result=collect_approved_preissue(
        SimpleNamespace(autocommit=True),(1,),NOW,fixtures=[fixture()],
        api_key="test",authorization_reference="test",retention_reference=None,
        entitlement_verified=True,verified_remaining=1000,
        ledger_config=OddspapiLedgerConfig(),attempt_cap=OddspapiAttemptCap(5),
        fetch=forbidden,clock=lambda:NOW)
    assert result["provider_calls"]==0 and result["qualified"]==0
    assert result["status"]=="BLOCKED"

def test_already_issued_or_unmapped_cohort_stays_in_denominator(db):
    result=collect_approved_preissue(
        db,(1,),NOW,fixtures=[fixture()],api_key="test",
        authorization_reference="synthetic",retention_reference="synthetic",
        entitlement_verified=True,verified_remaining=1000,
        ledger_config=OddspapiLedgerConfig(),attempt_cap=OddspapiAttemptCap(5),
        clock=lambda:NOW)
    assert result["frozen"]==1 and result["provider_calls"]==0
    assert result["fixtures"][1]["status"]=="QUARANTINED_OR_ALREADY_TARGETED"


def test_approved_scope_uses_real_ledger_contract_and_rereads_raw_lineage(monkeypatch):
    from sports_edge_tennis.live import approved_preissue_collection as worker
    from sports_edge_tennis.live import acquisition_pending as pending
    monkeypatch.setattr(worker,"_ready",lambda *a: True)
    monkeypatch.setattr("time.sleep",lambda *a: None)
    # This unit case isolates the ledger/raw-lineage contract. The companion
    # PostgreSQL cases execute the real durable pending writer and reader.
    state=SimpleNamespace(state="PENDING",last_reason="PRICE_UNAVAILABLE",
                          evidence_sha256=None,match_version_id=1)
    monkeypatch.setattr(pending,"record_pending",lambda *a,**k: state)
    monkeypatch.setattr(pending,"pending_for_window",lambda *a,**k: state)
    class Conn:
        autocommit=True
        def execute(self, sql, params):
            if "UPDATE acquisition_pending" in sql:
                return SimpleNamespace(rowcount=1)
            assert "provider_response_id" in sql
            return SimpleNamespace(fetchall=lambda:[(123,)])
    cap=OddspapiAttemptCap(5)
    calls=[]
    def fetch(key,**kwargs):
        assert kwargs["max_attempts"]==1
        assert kwargs["ledger"].attempt_cap is cap
        cap.take()
        calls.append(kwargs["bookmaker"])
        return NOW,[{"fixtureId":"op-1","sportId":12,"tournamentId":303,
                    "participant1Id":"101","participant2Id":"202",
                    "participant1Name":"One","participant2Name":"Two",
                    "startTime":fixture().scheduled_start.isoformat(),
                    "bookmakerOdds":{}}]
    stored=[]
    def persist(conn, observation):
        stored.append(observation)
        return SimpleNamespace(normalized_inserted=0,normalized_existing=0)
    report=collect_approved_preissue(
        Conn(),(1,),NOW,fixtures=[fixture()],api_key="test",
        authorization_reference="synthetic",retention_reference="synthetic",
        entitlement_verified=True,verified_remaining=1000,
        ledger_config=OddspapiLedgerConfig(),attempt_cap=cap,
        clock=lambda:NOW,fetch=fetch,persist=persist)
    assert len(calls)==len(stored)==report["provider_calls"]==3
    assert report["qualified"]==0
    assert all(x["raw_ids"]==[123] and x["status"]=="STORED_UNQUALIFIED"
               for x in report["fixtures"][1]["books"].values())


def test_approved_collection_persists_three_books_with_real_postgres_lineage(db, monkeypatch):
    """Only HTTP is synthetic: real mappings, ledger, normalizer and storage."""
    from decimal import Decimal
    from sports_edge_tennis.odds.persistence import insert_bookmaker_mapping
    from sports_edge_tennis.live.oddspapi import ODDSPAPI_PLAN_BOOKMAKERS
    monkeypatch.setattr("time.sleep", lambda *args: None)
    now = datetime.now(UTC)
    start = now + timedelta(hours=3)
    def insert(sql, params=()):
        return db.execute(sql, params).fetchone()[0]
    p1 = insert("INSERT INTO players(canonical_name) VALUES ('Pilot One') RETURNING player_id")
    p2 = insert("INSERT INTO players(canonical_name) VALUES ('Pilot Two') RETURNING player_id")
    for pid, provider in [(p1,"101"),(p2,"202")]:
        db.execute("INSERT INTO player_source_ids(player_id,source_system,source_player_id) VALUES (%s,'ODDSPAPI',%s)",(pid,provider))
    tour = insert("INSERT INTO tournaments(canonical_name,tour_scope,competition_tier) VALUES ('Pilot Open','ATP_MAIN','ATP_250') RETURNING tournament_id")
    edition = insert("INSERT INTO tournament_editions(tournament_id,season_year,edition_name,surface,start_date,end_date) VALUES (%s,%s,'Pilot','HARD',%s,%s) RETURNING tournament_edition_id",
                     (tour,start.year,now.date(),start.date()))
    match = insert("INSERT INTO matches(tournament_edition_id) VALUES (%s) RETURNING match_id",(edition,))
    version = insert("""INSERT INTO match_versions(match_id,player_1_id,player_2_id,match_start_at,
        tour_scope,competition_tier,surface,round_code,best_of_sets,qualifying_flag,match_status,
        source_observed_at,as_of) VALUES (%s,%s,%s,%s,'ATP_MAIN','ATP_250','HARD','R32',3,FALSE,
        'SCHEDULED',%s,%s) RETURNING match_version_id""",(match,p1,p2,start,now,now))
    for system,event in [("API_TENNIS","api-1"),("ODDSPAPI","op-1")]:
        db.execute("INSERT INTO match_source_ids(match_id,match_version_id,source_system,source_match_id) VALUES (%s,%s,%s,%s)",(match,version,system,event))
    db.execute("INSERT INTO tournament_source_ids(tournament_id,source_system,source_tournament_id) VALUES (%s,'ODDSPAPI','303')",(tour,))
    for book,code in zip(ODDSPAPI_PLAN_BOOKMAKERS,("PINNACLE","1XBET","BET365")):
        insert_bookmaker_mapping(db,provider_code="ODDSPAPI",provider_bookmaker_key=book,
            mapping_version=1,bookmaker_code=code,normalization_class="SHARP" if book=="pinnacle+30" else "OFFERED",
            effective_from=now)
    f=ApprovedFixture(match,version,"api-1","op-1",303,"101","202","DIRECT",start,"synthetic official approval")
    cutoff=datetime.now(UTC)
    assert _ready(db,f,cutoff)
    def fetch(key, **kwargs):
        book=kwargs["bookmaker"]
        ledger=kwargs["ledger"]
        row_id=ledger.reserve(endpoint="synthetic-odds",bookmaker=book,chunk_size=1,now=datetime.now(UTC))
        ledger.record(row_id,success=True,http_status=200)
        received=datetime.now(UTC)
        return received,[{"fixtureId":"op-1","sportId":12,"tournamentId":303,
            "participant1Id":"101","participant2Id":"202","participant1Name":"Pilot One",
            "participant2Name":"Pilot Two","startTime":start.isoformat(),
            "bookmakerOdds":{book:{"suspended":False,"markets":{"121":{"marketActive":True,
            "outcomes":{"122":{"players":{"0":{"active":True,"price":2.1}}},
                        "121":{"players":{"0":{"active":True,"price":1.8}}}}}}}}}]
    cap=OddspapiAttemptCap(5)
    report=collect_approved_preissue(db,(match,),cutoff,fixtures=[f],api_key="synthetic",
        authorization_reference="synthetic",retention_reference="synthetic",entitlement_verified=True,
        verified_remaining=1000,ledger_config=OddspapiLedgerConfig(),attempt_cap=cap,fetch=fetch)
    assert report["provider_calls"]==3 and report["qualified"]==0
    item=report["fixtures"][match]
    assert item["acquisition_phase"]=="ORIGINAL_PREISSUE"
    assert item["pending_state"]=="CAPTURED"
    assert all(book["normalized"]==2 and book["two_sided_price_evidence"]
               for book in item["books"].values())
    from sports_edge_tennis.live import acquisition_pending
    pending=acquisition_pending.pending_for_match(db,match)
    assert pending.state=="CAPTURED" and pending.last_reason=="CAPTURE_ATTEMPTED"
    assert pending.evidence_sha256 and len(pending.evidence_sha256)==64
    assert db.execute("SELECT COUNT(*) FROM oddspapi_request_ledger WHERE classification='SHADOW' AND attempt_status='SUCCESS'").fetchone()[0]==3
    rows=db.execute("""SELECT o.selection_type::text,o.decimal_price,r.raw_odds_observation_id
        FROM odds_snapshots o JOIN raw_odds_observations r USING(raw_odds_observation_id)
        WHERE o.match_id=%s AND r.provider_code='ODDSPAPI'""",(match,)).fetchall()
    assert len(rows)==6 and len({r[2] for r in rows})==3
    assert all(price== (Decimal("1.8") if side=="PLAYER_1" else Decimal("2.1"))
               for side,price,_ in rows)
