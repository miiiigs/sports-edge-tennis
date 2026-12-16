from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
import importlib.util

from sports_edge_tennis.validation.agent2_reviewed_manifest_batch import FrozenTarget, ReviewedInput, run_frozen
from test_agent2_opponent_context_shadow import NOW, history, request


def test_archived_a1_exact_timing_partition():
    root=Path(__file__).resolve().parents[1]
    path=root/"ops/validation/a1_archived_timing_audit_20261203.py"
    spec=importlib.util.spec_from_file_location("a1_timing",path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    result=mod.audit(root/"docs/research/evidence/a1_identity_paired_fixtures_20261129.csv")
    assert result["source_git_blob_sha1"]=="05c0ea07095fca994df319c9264b8574236e304d"
    assert result["all"]["n"]==3223 and result["all"]["net"]==93
    cohorts=result["cohorts"]
    assert cohorts["BOTH_BEFORE_STORED_START"]["n"]==3140
    assert cohorts["BOTH_BEFORE_STORED_START"]["net"]==99
    assert cohorts["CREATED_AT_OR_AFTER_STORED_START"]["n"]==62
    assert cohorts["BOTH_AT_OR_AFTER_STORED_START"]["n"]==21
    early = result["both_clocks_at_least_30min_before_stored_start"]
    assert (early["n"], early["original_correct"], early["corrected_correct"]) == (1154,749,785)
    assert (early["gain"], early["loss"]) == (103,67)
    assert result["stored_baseline_correct_reported"] == 1973
    assert result["reconstructed_baseline_correct"] == 1969
    assert not result["stored_baseline_reconciled"]
    assert not result["flagged_422_register_verified"]
    assert not result["market_475_exception_crosswalk_verified"]
    assert not result["strict_identity_verified"] and not result["production_promotion"]


def inputs():
    target=FrozenTarget(999,88,10,1,2,NOW,NOW+timedelta(seconds=1),
        NOW+timedelta(hours=1),"ATP_MAIN","HARD",1,.6,Decimal(".500000"),"synthetic-day")
    evidence=ReviewedInput(88,10,request(),tuple(range(1,6)),tuple(range(11,16)),
        history(1,1,.45),history(2,11),"synthetic-feature","synthetic-identity","synthetic-start",
        "synthetic-rights","synthetic-review")
    return target,evidence


def test_a2_original_control_reproduction_gate_and_fixed_denominator():
    target,evidence=inputs()
    result=run_frozen([target],{88:evidence})
    assert result["eligible"]==result["paired_settled"]==1
    assert result["missing_evidence_count"]==0
    assert not result["production_promotion"] and not result["independent_validation_verified"]
    result=run_frozen([replace(target,original_a2_p1=Decimal(".51"))],{88:evidence})
    assert result["paired_settled"]==0 and result["exclusions"]=={"ORIGINAL_CONTROL_PROBABILITY_MISMATCH":1}


def test_a2_missing_and_late_evidence_do_not_become_eligible():
    target,evidence=inputs()
    result=run_frozen([target],{})
    assert result["exclusions"]=={"MISSING_REVIEWED_INPUT":1}
    result=run_frozen([replace(target,original_created_at=target.match_start)],{88:evidence})
    assert result["exclusions"]=={"ORIGINAL_TARGET_TIMING_UNVERIFIED":1}
    result=run_frozen([target],{88:replace(evidence,identity_review_reference="")})
    assert result["exclusions"]=={"MISSING_REVIEW_REFERENCE":1}


def test_selective_archive_reconciles_stored_and_elo_controls():
    root=Path(__file__).resolve().parents[1]
    spec=importlib.util.spec_from_file_location("a1_selective",root/"ops/validation/a1_archived_timing_audit_20261203.py")
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    r=mod.compare_selective_archive(root/"docs/research/evidence/a1_selective_population_20261126.csv")
    assert r["timing_excluded"]==83
    for key, expected in {
        "all":(3223,2028,2023,2116,2100),
        "timing_eligible":(3140,1973,1969,2068,2053),
        "early_30":(1154,751,749,785,798),
        "early_main":(815,526,524,550,556),
        "november_frozen_selection":(411,305,305,314,314),
    }.items():
        row=r[key]
        assert tuple(row[k] for k in ("n","stored_correct","original_correct","corrected_correct","overall_elo_correct"))==expected
    assert r["november_frozen_selection"]["logloss_corrected"] < r["november_frozen_selection"]["overall_elo_logloss"]
    assert not r["production_promotion"] and not r["feature_visibility_verified"]
