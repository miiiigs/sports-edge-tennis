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
    monkeypatch.setattr(worker,"_ready",lambda *a: True)
    monkeypatch.setattr("time.sleep",lambda *a: None)
    class Conn:
        autocommit=True
        def execute(self, sql, params):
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
