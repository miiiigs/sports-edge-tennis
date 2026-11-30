import json
from datetime import UTC,datetime,timedelta
import pytest
from sports_edge_tennis.live.preissue_manifest import load_manifest, bind_collector
from sports_edge_tennis.live.oddspapi_ledger import OddspapiAttemptCap, OddspapiLedgerConfig

NOW=datetime(2026,11,30,12,tzinfo=UTC)
def manifest(tmp_path, **changes):
    data={"version":"APPROVED_PREISSUE_MANIFEST_V1","authorization_reference":"synthetic",
        "retention_reference":"synthetic","allowance_reference":"synthetic",
        "allowance_observed_at":NOW.isoformat(),"verified_remaining":1000,
        "expires_at":(NOW+timedelta(minutes=30)).isoformat(),"max_attempts":3,
        "fixtures":[{"match_id":1,"match_version_id":2,"api_tennis_id":"api",
            "oddspapi_id":"op","tournament_id":3,"provider_player_1":"a",
            "provider_player_2":"b","orientation":"DIRECT",
            "scheduled_start":(NOW+timedelta(hours=3)).isoformat(),
            "approval_reference":"synthetic"}],**changes}
    p=tmp_path/"manifest.json"
    p.write_text(json.dumps(data))
    return p

@pytest.mark.parametrize("changes",[{"retention_reference":""},{"max_attempts":6},
    {"expires_at":NOW.isoformat()},{"verified_remaining":True}])
def test_invalid_manifest_fails_closed(tmp_path,changes):
    with pytest.raises(ValueError):
        load_manifest(manifest(tmp_path,**changes),now=NOW)

def test_shared_cap_and_report_readback(tmp_path):
    d=tmp_path/"private"
    d.mkdir(mode=0o700)
    m=load_manifest(manifest(tmp_path),now=NOW)
    cap=OddspapiAttemptCap(5)
    def collect(*args,**kwargs):
        bounded=kwargs["attempt_cap"]
        assert bounded.remaining==3
        for _ in range(3): bounded.take()
        return {"status":"SYNTHETIC","provider_calls":3,"qualified":0}
    callback=bind_collector(m,directory=d,api_key="not-a-real-key",
        ledger_config=OddspapiLedgerConfig(),attempt_cap=cap,clock=lambda:NOW,collect=collect)
    callback(None,(1,),NOW)
    callback(None,(1,),NOW)
    assert cap.used==3 and cap.remaining==2
    reports=[json.loads(p.read_text()) for p in d.glob("preissue-*.json")]
    assert len(reports)==3
    assert any(x.get("report",{}).get("status")=="BLOCKED_EXPIRED_OR_EXHAUSTED" for x in reports)
    assert "not-a-real-key" not in str(reports)


def test_same_manifest_cannot_be_reused_in_private_directory(tmp_path):
    d=tmp_path/"private"
    d.mkdir(mode=0o700)
    m=load_manifest(manifest(tmp_path),now=NOW)
    kwargs=dict(directory=d,api_key="synthetic",ledger_config=OddspapiLedgerConfig(),
        attempt_cap=OddspapiAttemptCap(5),clock=lambda:NOW)
    bind_collector(m,**kwargs)
    with pytest.raises(FileExistsError):
        bind_collector(m,**kwargs)
