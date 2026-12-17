"""Synthetic tests for Brian package reconciliation helper."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops/validation"))

import dec28_brian_package_reconciliation as recon  # noqa: E402


def test_missing_package_remains_missing_and_equivalents_are_hashed(tmp_path):
    for rel in [
        "src/sports_edge_tennis/live/oddspapi.py",
        "src/sports_edge_tennis/live/oddspapi_odds.py",
        "src/sports_edge_tennis/live/batch.py",
        "src/sports_edge_tennis/live/pending_acquisition_review.py",
        "tests/test_oddspapi_429_contract_20261215.py",
        "tests/test_dec17_warm_fixture_omission.py",
        "tests/test_cached_price_negative_evidence.py",
        "src/sports_edge_tennis/validation/original_forecast_export.py",
        "src/sports_edge_tennis/live/genuine_forecast_evidence.py",
        "src/sports_edge_tennis/live/approved_preissue_collection.py",
        "ops/validation/original_forecast_export_20261215.py",
        "tests/test_original_forecast_export.py",
        "tests/test_genuine_forecast_evidence.py",
        "tests/test_genuine_verification_full_run.py",
        "tests/test_approved_preissue_collection.py",
        "src/sports_edge_tennis/data/agent2_input_evidence.py",
        "src/sports_edge_tennis/validation/agent2_original_support_reconciliation.py",
        "src/sports_edge_tennis/validation/agent2_specialist_audit.py",
        "src/sports_edge_tennis/validation/agent2_research_availability.py",
        "src/sports_edge_tennis/validation/agent2_selective_participation.py",
        "ops/validation/dec22_a2_research.py",
        "ops/validation/dec28_a2_selective_policy.py",
        "tests/test_dec22_a2_availability.py",
        "tests/test_dec28_a2_selective_participation.py",
        "ops/validation/dec18_complete_predictive_comparison.py",
        "ops/validation/dec18_fixture_conversion_ledger.py",
        "ops/validation/dec22_manager_research_candidate.py",
        "ops/validation/dec22_operational_conversion_audit.py",
        "ops/validation/dec28_manager_scientific_acceptance.py",
        "ops/validation/dec28_operational_evidence_audit.py",
        "docs/research/DEC22_INTEGRATED_PERFORMANCE_AND_AVAILABILITY_REVIEW_20261222.md",
        "docs/research/DEC22_FIXTURE_CONVERSION_LEDGER_PRODUCT_ENRICHED_20261222.md",
    ]:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(rel, encoding="utf-8")
    missing = {
        "schema": "DEC22_MISSING_EVIDENCE_RECONCILIATION_V1",
        "reconciliation": {"brian_dec15_companion_zip_present": False},
        "missing_package_exact_items": {"combined": {"present": False}},
        "missing_package_directories": {"impl": {"present": False}},
    }
    report = recon.analyze(tmp_path, missing)
    assert report["checks"] == []
    assert report["items"]["brian_dec15_missing_package"]["status"] == "MISSING_IN_SEARCHED_SCOPES"
    assert all(item["present"] for item in report["items"]["coverage_research"]["files"])
