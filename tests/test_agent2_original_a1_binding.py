from dataclasses import replace
from decimal import Decimal
from datetime import timedelta
import pytest
from sports_edge_tennis.validation.agent2_original_a1_binding import OriginalA1,membership_digest,run_bound
from test_dec03_research_evidence_readiness import inputs

def run(target,evidence,a1,ids=(999,1000)):
    return run_bound([target],{88:evidence},{999:a1} if a1 else {},
        expected_fixture_ids=ids,expected_membership_sha256=membership_digest(ids),
        freeze_reference="synthetic-only")

def test_original_a1_binding_and_missing_target_denominator():
    t,e=inputs()
    t=replace(t,original_a2_status="PREDICTED",original_a2_source_reference="synthetic-a2")
    a=OriginalA1(999,89,10,1,2,t.cutoff,t.original_created_at,Decimal(".6"),"model","features","synthetic")
    r=run(t,e,a)
    assert r["eligible"]==2 and r["paired_settled"]==1
    assert r["exclusions"]=={"MISSING_FIXTURE_ROW":1}
    assert not r["external_freeze_verified"] and not r["production_promotion"]
    for bad,reason in [(None,"MISSING_ORIGINAL_A1_RECORD"),
        (replace(a,player_1_id=2),"A1_ORIGINAL_RUN_OR_ORIENTATION_MISMATCH"),
        (replace(a,created_at=t.match_start),"A1_ORIGINAL_TIMING_UNVERIFIED"),
        (replace(a,p1=Decimal(".61")),"A1_ORIGINAL_PROBABILITY_MISMATCH")]:
        r=run(t,e,bad)
        assert r["paired_settled"]==0 and r["exclusions"][reason]==1

def test_frozen_membership_digest_cannot_be_substituted():
    t,e=inputs()
    with pytest.raises(ValueError,match="digest mismatch"):
        run_bound([t],{88:e},{},expected_fixture_ids=[999],
                  expected_membership_sha256=membership_digest([999,1000]),freeze_reference="synthetic")


def test_original_participation_is_independent_of_a1_binding_and_pairing():
    t,e=inputs()
    p=replace(t,original_a2_status="PREDICTED",original_a2_source_reference="synthetic-a2")
    abstained=replace(t,match_id=1000,prediction_id=90,original_a2_p1=None,
                      original_a2_status="ABSTAINED",original_a2_source_reference="synthetic-a2")
    ids=(999,1000,1001)
    r=run_bound([p,abstained],{88:e},{},expected_fixture_ids=ids,
                expected_membership_sha256=membership_digest(ids),freeze_reference="synthetic")
    c=r["original_a2_participation"]
    assert (c["eligible"],c["predicted"],c["abstained"],c["unknown"])==(3,1,1,1)
    assert c["abstention_reasons"]=={"UNKNOWN_LEGACY_ABSTENTION_REASON":1}
    assert c["unknown_reasons"]=={"MISSING_FIXTURE_ROW":1}
    assert c["fixture_status"]["1000"]["status"]=="ABSTAINED"
    assert not c["asserted_status_complete"] and not c["independent_original_status_verified"]
    assert r["exclusions"]=={"MISSING_ORIGINAL_A1_RECORD":1,"ORIGINAL_A2_ABSTAINED":1,"MISSING_FIXTURE_ROW":1}


@pytest.mark.parametrize("changes,reason",[
    ({}, "MISSING_ORIGINAL_A2_REFERENCE"),
    ({"original_a2_source_reference":"synthetic"}, "MISSING_OR_INVALID_ORIGINAL_A2_STATUS"),
    ({"original_a2_source_reference":"synthetic","original_a2_status":"ABSTAINED"}, "INCONSISTENT_ORIGINAL_A2_ABSTENTION"),
    ({"original_a2_source_reference":"synthetic","original_a2_status":"PREDICTED","original_a2_p1":None}, "INCONSISTENT_ORIGINAL_A2_PREDICTION"),
    ({"original_a2_source_reference":"synthetic","original_a2_status":"ABSTAINED","original_a2_p1":None,"original_a2_abstain_reason":"fabricated"}, "INVALID_ORIGINAL_A2_ABSTENTION_REASON"),
])
def test_unknown_or_inconsistent_original_status_never_enters_strict_pair(changes,reason):
    t,e=inputs()
    a=OriginalA1(999,89,10,1,2,t.cutoff,t.original_created_at,Decimal(".6"),"model","features","synthetic")
    r=run(replace(t,**changes),e,a,ids=(999,))
    assert r["original_a2_participation"]["unknown"]==1
    assert r["original_a2_participation"]["unknown_reasons"]=={reason:1}
    assert r["paired_settled"]==0 and r["exclusions"]=={reason:1}


def test_persisted_endpoint_is_participation_not_necessarily_scoring_support():
    from sports_edge_tennis.validation.agent2_original_a1_binding import original_a2_disposition
    t,_=inputs()
    for probability in (Decimal("0"), Decimal("1")):
        assert original_a2_disposition(replace(t,original_a2_status="PREDICTED",
            original_a2_source_reference="synthetic",original_a2_p1=probability))==("PREDICTED",None)


def test_original_a2_extractor_preserves_missing_anchors_on_migrated_postgres(db):
    from sports_edge_tennis.validation.agent2_original_a1_binding import load_original_a2_records
    t,_=inputs()
    anchors=[(89,999,10,t.cutoff,t.original_created_at),
             (91,1000,10,t.cutoff,t.original_created_at)]
    with pytest.raises(ValueError,match="read-only"):
        load_original_a2_records(db,anchors)
    with db.transaction():
        db.execute("SET TRANSACTION READ ONLY")
        result=load_original_a2_records(db,anchors)
    assert (result["eligible"],result["predicted"],result["abstained"],result["unknown"])==(2,0,0,2)
    assert result["unknown_reasons"]=={"ORIGINAL_A1_ANCHOR_NOT_FOUND":2}
    assert [r["match_id"] for r in result["records"]]==[999,1000]
    assert result["frozen_membership_sha256"]==membership_digest([999,1000])


def test_original_a2_extractor_classifies_exact_rows_without_substitution():
    from unittest.mock import Mock
    from sports_edge_tennis.validation.agent2_original_a1_binding import load_original_a2_records
    t,_=inputs()
    anchors=[(89,999,10,t.cutoff,t.original_created_at),
             (91,1000,10,t.cutoff,t.original_created_at),
             (93,1001,10,t.cutoff,t.original_created_at),
             (95,1002,10,t.cutoff,t.original_created_at)]
    db=Mock()
    db.execute.return_value.fetchone.return_value=("on",)
    db.execute.return_value.fetchall.return_value=[
        (999,89,10,89,88,"PREDICTED",2,Decimal(".7"),"agent2_raw_probability_v1",None,
         t.cutoff,t.original_created_at,"model","feature",t.original_created_at,1),
        (1000,91,10,91,90,"ABSTAINED",None,None,None,None,
         t.cutoff,t.original_created_at,"model","feature",t.original_created_at,1),
        (1001,93,10,93,None,None,None,None,None,None,None,None,None,None,None,None),
        (1002,95,10,95,94,"PREDICTED",1,Decimal(".8"),"agent2_raw_probability_v1",None,
         t.cutoff+timedelta(seconds=1),t.original_created_at,"model","feature",t.original_created_at,1),
    ]
    result=load_original_a2_records(db,anchors)
    assert (result["predicted"],result["abstained"],result["unknown"])==(1,1,2)
    assert result["abstention_reasons"]=={"UNKNOWN_LEGACY_ABSTENTION_REASON":1}
    assert result["unknown_reasons"]=={"ORIGINAL_A2_ROW_NOT_FOUND":1,"ORIGINAL_A2_CUTOFF_MISMATCH":1}
    assert result["records"][0]["stored_selection_side"]==2
    assert result["records"][0]["stored_win_probability"]==Decimal(".7")
    assert not result["independent_original_status_verified"]


def test_pinned_a1_archive_preflight_is_offline(capsys, monkeypatch):
    import json
    from pathlib import Path
    from sports_edge_tennis.validation.agent2_original_a1_binding import (
        FROZEN_A1_ARCHIVE_PATH, load_frozen_a1_anchors, main,
    )
    path = Path(__file__).resolve().parents[1] / FROZEN_A1_ARCHIVE_PATH
    anchors = load_frozen_a1_anchors(path)
    assert len(anchors) == 3223
    monkeypatch.delenv("BRAZZY_A2_READONLY_DSN", raising=False)
    assert main(["--archive", str(path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == "OFFLINE_PREFLIGHT"
    assert result["eligible"] == 3223 and not result["database_accessed"]
    assert result["frozen_membership_sha256"] == membership_digest(a[1] for a in anchors)
    assert not result["feature_visibility_verified"] and not result["production_promotion"]


def test_pinned_archive_rejects_substitute(tmp_path):
    from sports_edge_tennis.validation.agent2_original_a1_binding import load_frozen_a1_anchors
    path = tmp_path / "substitute.csv"
    path.write_text("prediction_id,match_id\n1,2\n")
    with pytest.raises(ValueError, match="digest mismatch"):
        load_frozen_a1_anchors(path)


def test_local_census_requires_explicit_access(tmp_path, monkeypatch):
    from pathlib import Path
    from sports_edge_tennis.validation.agent2_original_a1_binding import FROZEN_A1_ARCHIVE_PATH, main
    path = Path(__file__).resolve().parents[1] / FROZEN_A1_ARCHIVE_PATH
    monkeypatch.delenv("BRAZZY_A2_READONLY_DSN", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(["--archive", str(path), "--execute-read-only"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        main(["--archive", str(path), "--private-output", str(tmp_path / "out.json")])
    assert exc.value.code == 2
    assert not (tmp_path / "out.json").exists()


@pytest.mark.parametrize("flags", [(True,)*8, (False,)+(True,)*7,
    (True,True,False)+(True,)*5, (True,)*6+(False,True),
    (True,)*7+(False,), None])
def test_census_login_sentinels_fail_closed(flags):
    from unittest.mock import Mock
    from sports_edge_tennis.validation.agent2_original_a1_binding import require_census_login
    conn=Mock()
    conn.execute.return_value.fetchone.return_value=flags
    if flags and all(flags):
        assert require_census_login(conn)
    else:
        with pytest.raises(ValueError,match="restricted census login"):
            require_census_login(conn)


def test_census_login_rejects_privileged_test_owner_even_read_only(db):
    from sports_edge_tennis.validation.agent2_original_a1_binding import require_census_login
    with db.transaction():
        db.execute("SET TRANSACTION READ ONLY")
        with pytest.raises(ValueError,match="restricted census login"):
            require_census_login(db)
