"""Reconcile Brian's original eight requirement areas (A–H) with final evidence."""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
from typing import Any

SCHEMA = "DEC20_ORIGINAL_EIGHT_REQUIREMENTS_RECONCILIATION_V1"


def rows(commit: str, tree: str) -> list[dict[str, Any]]:
    return [
        {
            "id": "A",
            "original_requirement": "Integrated predictive performance and validation of the enhanced Manager candidate across original system, agents, Manager variants, baselines and Model Picks with denominators, calibration, uncertainty and historical/prospective separation.",
            "original_date": "2026-12-17 / 2026-12-18 integrated performance requirement (original eight A–H mandate; initial tracker context 2026-12-09..15).",
            "implementation": "Available P06 fixed-roster comparisons and frozen research candidate are implemented, reproduced and packaged with explicit unavailable-arm boundaries. Frozen candidate: 275 selected / 257 graded / 193 correct = 75.10% at 40.74% coverage; original Manager 82/128 = 64.06%; fixed A1 historical arm 201/275 = 73.09%; raw fallback 213/290 = 73.45%; selective A2 Manager 192/252 = 76.19%. No policy promotion or prospective validation is claimed.",
            "supporting_research": "Dec18 complete comparison, Dec22/28 Manager acceptance, integrated arm inventory (all requested arms with exact denominators/calibration/unavailable reasons), OOT 67-fixture cohort 27/34 = 79.41% supportive only.",
            "source_files": "ops/validation/dec18_complete_predictive_comparison.py; ops/validation/dec22_manager_research_candidate.py; ops/validation/dec28_manager_scientific_acceptance.py; ops/validation/dec20_integrated_arm_inventory.py; src/sports_edge_tennis/validation/manager_research_candidate.py; src/sports_edge_tennis/validation/manager_acceptance.py",
            "tests": "tests/test_dec18_complete_predictive_comparison.py; tests/test_dec22_manager_research_candidate.py; tests/test_dec28_manager_acceptance.py; tests/test_dec20_final_reassessment.py; exact-candidate CI JUnit artifacts.",
            "operational_evidence": "No production model/policy change; historical/retrospective evidence only; prospective protocol prepared but unactivated; no commercial performance claim.",
            "archive_locations": "02_Integrated_Predictive_Performance/; 03_Manager_Frozen_Research/; 01_Brian_Requirements_and_Closure/Requirements_Traceability_Matrix.html; START_HERE.html",
            "remaining_limitations": "Original corrected-A1 identical-cutoff snapshot, original P06 Elo ratings, original-time bookmaker probabilities and Model Picks executable prices are unavailable and not fabricated. Independent prospective validation has not begun.",
            "classification": "RESEARCH COMPLETE — NOT PROMOTED",
        },
        {
            "id": "B",
            "original_requirement": "Manager attribution and optimisation: explain Manager C / evidence-weighted candidate behaviour, equal coverage, membership, calibration and scientific acceptance without contaminating the validation population.",
            "original_date": "2026-12-17 / 2026-12-18; Dec22/28 Manager review.",
            "implementation": "Historical attribution and frozen candidate acceptance complete. Candidate beats equal-coverage top-275 fixed A1 (75.10% vs 73.15%) and raw fallback (73.93%); later block 55/73 = 75.34%; calibration/uncertainty, leakage/refit/floor parity and manifest/protocol hashes verified. Production Manager unchanged.",
            "supporting_research": "Frozen manifest SHA-256 667c4edd...; prospective protocol 09376b91... PREPARED_NOT_ACTIVATED boundary 2027-01-04; 32 CV configs/128 fits disclosed; no threshold tuning on final period.",
            "source_files": "src/sports_edge_tennis/validation/manager_research_candidate.py; src/sports_edge_tennis/validation/manager_prospective_protocol.py; ops/validation/dec28_manager_scientific_acceptance.py",
            "tests": "tests/test_dec28_manager_acceptance.py; tests/test_dec22_manager_research_candidate.py; exact-candidate CI.",
            "operational_evidence": "No promotion, no activation, no publication change; protocol remains unactivated.",
            "archive_locations": "03_Manager_Frozen_Research/dec28_manager_scientific_acceptance_20261228.json; 03_Manager_Frozen_Research/dec28_manager_frozen_manifest_20261228.json; 03_Manager_Frozen_Research/dec28_manager_prospective_protocol_20261228.json",
            "remaining_limitations": "Independent prospective validation requires owner approval and external timestamp/attestation before activation; not claimed.",
            "classification": "RESEARCH COMPLETE — NOT PROMOTED",
        },
        {
            "id": "C",
            "original_requirement": "Agent 2 recovery and Agent 3 contribution: exact availability configurations, denominators, selective participation and conditional shadow rules with original predictions preserved.",
            "original_date": "2026-12-14 P06 / 2026-12-17..18 / 2026-12-22 / 2026-12-28.",
            "implementation": "All 8 A2 availability variants reproduced; 48-policy development-only selective gate admits 67/81 recovered fixtures (39/63 = 61.90%), Manager candidate becomes 271 selected / 252 graded / 192 correct = 76.19%. A3 613 vs 607 insufficient-support reconciled to six late-lock fixtures; 3 conditional rules x 2 soft-network variants use 62/87 fixtures and lower Manager candidate accuracy to 74.50–74.60%; A3 remains shadow-only.",
            "supporting_research": "A2 retrospective reconstruction 133,889 history rows; original P06 A2 521 issued / 154 abstained; original P06 request bytes absent; A3 with/without contribution 0 on P06 original abstentions.",
            "source_files": "src/sports_edge_tennis/validation/agent2_research_availability.py; src/sports_edge_tennis/validation/agent2_selective_participation.py; src/sports_edge_tennis/validation/agent3_conditional_policy.py; ops/validation/dec22_a2_research.py; ops/validation/dec28_a2_selective_policy.py; ops/validation/dec22_a3_research.py; ops/validation/dec28_a3_conditional_audit.py",
            "tests": "tests/test_dec22_a2_availability.py; tests/test_dec28_a2_selective_participation.py; tests/test_dec22_a3_soft_network.py; tests/test_dec28_a3_conditional_policy.py; exact-candidate CI.",
            "operational_evidence": "Retrospective research explicitly labelled; original predictions preserved; no production A2/A3 promotion; no provider calls.",
            "archive_locations": "04_A2_A3_Research/; 02_Integrated_Predictive_Performance/p06_integrated_comparison_fixtures.csv; 01_Brian_Requirements_and_Closure/Original_Eight_Requirements_Reconciliation.html",
            "remaining_limitations": "Original P06 A2 request bytes/prices unavailable; retrospective reconstruction is not original-time recovery; no promotion authority requested.",
            "classification": "RESEARCH COMPLETE — NOT PROMOTED",
        },
        {
            "id": "D",
            "original_requirement": "Fixture and bookmaker conversion accounting: stage-by-stage waterfall, fixture-level ledgers, mapping/request/response/delivery correlation and achievable acquisition corrections.",
            "original_date": "2026-12-17 / 2026-12-22 / 2026-12-28.",
            "implementation": "Fixture-level P06 681-row and operational 67-row ledgers produced; 1,260/1,260 snapshot rows mapped; 86 aggregate request attempts; 632 raw rows; 20 fixtures with raw/47 without; 0 pre-start parsing defects; 1 post-start unmatched; 7 BET decisions published/settled; 0 retained delivery receipts (unavailable, not zero); qualified volume 1->1; 0 original-time executable price pairs. Warm-cache omission/negative-evidence fixes implemented/tested.",
            "supporting_research": "Reconstructed 67-roster CSV deterministic reconstruction receipt (original bytes absent; expected original hash preserved); operational enrichment map; acquisition conversion ledger.",
            "source_files": "ops/validation/dec18_fixture_conversion_ledger.py; ops/validation/dec22_operational_conversion_audit.py; ops/validation/dec28_operational_evidence_audit.py; ops/validation/dec20_reconstruct_operational_roster.py; src/sports_edge_tennis/live/oddspapi_odds.py; src/sports_edge_tennis/live/batch.py; src/sports_edge_tennis/live/pending_acquisition_review.py",
            "tests": "tests/test_dec18_fixture_conversion_ledger.py; tests/test_dec22_operational_conversion_audit.py; tests/test_dec28_operational_evidence.py; tests/test_dec17_warm_fixture_omission.py; tests/test_cached_price_negative_evidence.py; tests/test_dec20_deliverables.py; exact-candidate CI.",
            "operational_evidence": "Read-only loopback snapshot and synthetic isolated acquisition rehearsal confirm pending recovery and fail-closed behavior; supplied authorized 135134 verification packet in original increment had 3 books stored unqualified (freshness) and zero customer publication.",
            "archive_locations": "05_Fixture_and_Bookmaker_Conversion/operational_fixture_ledger.csv; 05_Fixture_and_Bookmaker_Conversion/dec28_operational_evidence_audit_20261228.json; 07_Operational_Acceptance/automated_acquisition_rehearsal.json",
            "remaining_limitations": "Per-fixture request/response keys and retained delivery receipts absent from legacy snapshot; original roster CSV bytes absent; future authorized cycles must capture keys.",
            "classification": "VERIFIED COMPLETE",
        },
        {
            "id": "E",
            "original_requirement": "Commercial performance: genuine flat-stake ROI, units/P&L, drawdown, streaks, odds bins, periods, execution/settlement reconciliation and competitor comparison.",
            "original_date": "2026-12-17 / 2026-12-28.",
            "implementation": "Full flat-stake commercial evaluation infrastructure implemented and verified on controlled synthetic fixtures. Genuine P06 metrics remain null/unavailable because zero original-time executable two-sided prices exist. P08 remains 0/300. Final bounded search found no P08 300-fixture ledger, original-time P06 prices or independent delivery receipts.",
            "supporting_research": "Commercial synthetic control -0.20 units / -0.05 ROI / max losing streak 2 / positive drawdown; genuine status UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES; retained November/December historical capsules are later-composite or distinct-population evidence, not original-time executable prices.",
            "source_files": "src/sports_edge_tennis/validation/commercial_evaluation.py; ops/validation/dec28_commercial_evaluation.py; ops/validation/dec17_original_price_crosswalk.py; ops/validation/dec20_final_materials_search.py",
            "tests": "tests/test_dec28_commercial_evaluation.py; tests/test_dec17_original_price_crosswalk.py; tests/test_dec20_final_reassessment.py; exact-candidate CI.",
            "operational_evidence": "No reconstructed/closing prices substituted; no ROI/profit claim; no supplier spend.",
            "archive_locations": "06_Commercial_Evaluation/; 01_Brian_Requirements_and_Closure/dec20_final_materials_search_20261220.json; 05_Fixture_and_Bookmaker_Conversion/",
            "remaining_limitations": "Genuine ROI, P&L and competitor comparison require authorized original-time executable price/settlement evidence and P08 competitor ledger; unavailable not zero and not fabricated.",
            "classification": "BLOCKED BY MISSING SOURCE EVIDENCE",
        },
        {
            "id": "F",
            "original_requirement": "Private forward testing and original forecast capture, including C48 bounded cycle and independent receipt.",
            "original_date": "2026-12-17..18 / 2026-12-22 / 2026-12-28.",
            "implementation": "Version-bound original forecast export, genuine evidence verifier, approved preissue collection, delivery/settlement/HALT idempotency and fail-closed C48 preflight implemented and rehearsed on disposable PostgreSQL. Template preflight correctly blocked; synthetic control passes but live_cycle_authorized=false. No C48 live cycle performed.",
            "supporting_research": "Private journey receipt: publication 1 / delivery 1 message / 0 duplicates after simulated failure / settlement first=1 second=0; automated acquisition pending cycle 1 -> captured pair cycle 2 -> BET 2.05 -> publication 1 -> delivered once -> settled/reporting 1/1/1; one-sided/suspended/expired/HALT refused; synthetic only. Runner incident shows provider failure causing fail-closed exit 2; remediation prepared not executed.",
            "source_files": "src/sports_edge_tennis/validation/original_forecast_export.py; src/sports_edge_tennis/live/genuine_forecast_evidence.py; src/sports_edge_tennis/live/approved_preissue_collection.py; src/sports_edge_tennis/live/forward_acceptance_preflight.py; ops/validation/dec28_c48_private_cycle_readiness.py",
            "tests": "tests/test_original_forecast_export.py; tests/test_genuine_forecast_evidence.py; tests/test_genuine_verification_full_run.py; tests/test_approved_preissue_collection.py; tests/test_dec28_c48_preflight.py; tests/test_runner_incident_provider_envelope.py; exact-candidate CI.",
            "operational_evidence": "No provider traffic/spend/publication; HALT active; all forward tables zero; independent receipt unavailable.",
            "archive_locations": "07_Operational_Acceptance/private_operational_journey.json; 07_Operational_Acceptance/automated_acquisition_rehearsal.json; 07_Operational_Acceptance/dec20_c48_private_cycle_readiness.json; 12_Remaining_External_Dependencies/",
            "remaining_limitations": "Written authorization naming fixture, supplier/traffic ceiling <=6, entitlement/no new spend, window, dated HALT/publication decision and independent receipt custodian/channel required; genuine C48 execution not claimed.",
            "classification": "BLOCKED BY EXTERNAL AUTHORIZATION",
        },
        {
            "id": "G",
            "original_requirement": "Integrated release acceptance and Australian Open January 2027 readiness: exact candidate CI, hosted C72/deployment/restart/rollback/backup, AO operating plan and prospective monitoring.",
            "original_date": "2026-12-17..18 / 2026-12-20 / January 2027 gates.",
            "implementation": "Exact-candidate CI and isolated acceptance complete; AO local contract/operating plan verified (first eligible 2027-01-04, qualifying Jan10-16 BO3 not forecast-enabled, main draw BO5, 13 scenarios, lucky-loser draw-diff blocker retained). C72 validator/procedure prepared fail-closed; hosted deployment/restart/rollback and independent backup custody not executed. Production HALT preserved; runner incident root cause established and remediation prepared not executed. Local operating plan and unactivated prospective protocol are complete as deliverables.",
            "supporting_research": "AO audit reproduced; private local/synthetic AO journey verified; C48/C72 preflight fail closed; February/prospective protocol boundary 2027-01-04 remains unactivated; no synthetic rehearsal represented as genuine external delivery.",
            "source_files": "src/sports_edge_tennis/validation/january_rehearsal.py; ops/validation/dec28_ao_readiness_audit.py; src/sports_edge_tennis/validation/hosted_release_acceptance.py; ops/validation/dec28_c72_hosted_preflight.py; ops/validation/dec20_runner_incident_report.py",
            "tests": "tests/test_january_rehearsal.py; tests/test_january_scope.py; tests/test_draw_revision_rehearsal.py; tests/test_dec28_ao_readiness.py; tests/test_dec28_c72_hosted_acceptance.py; tests/test_runner_incident_provider_envelope.py; exact-candidate CI.",
            "operational_evidence": "Fresh read-only production observation 2026-12-20T13:20:45Z: HALT 1/ENABLE 0, 610 published decisions, 69 tables, forward tables 0; dashboard SUCCESS on ff810f04; runner hourly cron fail-closed exit 2 due API-Tennis malformed response envelope (38 attempts/114 slates, remediation prepared not executed); no production mutation/spend.",
            "archive_locations": "07_Operational_Acceptance/; 07_Operational_Acceptance/Runner_Incident_Root_Cause_Report.pdf; 07_Operational_Acceptance/Runner_Remediation_and_Rollback_Procedure.pdf; 08_Australian_Open_Readiness/; 10_Test_Results_and_CI/",
            "remaining_limitations": "2027 AO rulebook/carry-forward decision, official entry lists/draws/order of play, get_draw entitlement/budget decision and provider rights are external. Hosted window, migrations 0030-0032, independent backup custody/second-party restore, credential rotation and runner remediation/API account resolution require written external authorization. Genuine January launch is not claimed fully ready.",
            "classification": "BLOCKED BY EXTERNAL AUTHORIZATION",
        },
        {
            "id": "H",
            "original_requirement": "Commitments, roadmap and consolidated client handover: reconcile all requirements, preserve evidence and give Brian a self-contained offline independently verified package with clear remaining dependencies.",
            "original_date": "2026-12-17..18 / 2026-12-20 final remediation mandate.",
            "implementation": "Final versioned handover assembled with required directory structure, updated executive/technical reports, original-eight reconciliation, before/after 30-requirement matrix, arm inventory, fixture-level evidence, A2/A3 research, conversion/commercial evidence, operational receipts, runner incident root-cause/remediation, AO plan, source/patches, exact-candidate CI artifacts/wheel, reproduction instructions, external dependencies, client message and SHA-256 manifest. Independent extraction/verifier/reproduction acceptance recorded separately.",
            "supporting_research": "All available reproducible P06/AO/C48/C72/synthetic analyses included; original December 15 research increment 430/430 verified; final bounded search across 281,035 files and 83 ZIP member names found zero complete-handover/patch/Implementation directory bytes and no original-time/P08 records, documented without invention.",
            "source_files": "ops/validation/dec20_build_brian_handover.py; ops/validation/dec20_package_verifier.py; ops/validation/dec20_build_requirement_matrix.py; ops/validation/dec20_original_eight_reconciliation.py; ops/validation/dec20_final_materials_search.py; START_HERE.html",
            "tests": "Independent package verifier checks manifest, links, structured files, PDFs, wheel, secrets (including nested ZIPs), required files, classification index and post-reproduction integrity; package offline reproduction checks; exact-candidate CI.",
            "operational_evidence": "Package explicitly separates historical/retrospective/synthetic/genuine production evidence, excludes credentials/secrets/unauthorized raw supplier payloads, and preserves baseline ZIP/PR #459/production untouched; Brian client message prepared not sent.",
            "archive_locations": "START_HERE.html; SHA256_MANIFEST.txt; 00_Executive_Summary/; 01_Brian_Requirements_and_Closure/; 12_Remaining_External_Dependencies/; acceptance report JSON alongside ZIP.",
            "remaining_limitations": "External authorizations and missing source records listed in dependency register; no production launch/publication/profit claim.",
            "classification": "VERIFIED COMPLETE",
        },
    ]


def render_md(rows_: list[dict[str, Any]], commit: str, tree: str) -> str:
    lines = ["# Brian original eight requirements (A–H) — final reconciliation", "",
             f"Candidate `{commit}` / tree `{tree}`.", ""]
    for r in rows_:
        lines += [f"## {r['id']}. {r['original_requirement'].split(':')[0]}", "",
                  f"- **Original requirement/date:** {r['original_requirement']} ({r['original_date']})",
                  f"- **Actual implementation:** {r['implementation']}",
                  f"- **Supporting research:** {r['supporting_research']}",
                  f"- **Source files:** {r['source_files']}",
                  f"- **Tests:** {r['tests']}",
                  f"- **Operational evidence:** {r['operational_evidence']}",
                  f"- **Exact archive location:** {r['archive_locations']}",
                  f"- **Remaining limitations:** {r['remaining_limitations']}",
                  f"- **Final acceptance classification:** **{r['classification']}**", ""]
    return "\n".join(lines) + "\n"


def render_html(rows_: list[dict[str, Any]], commit: str, tree: str) -> str:
    trs = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(r[k]))}</td>" for k in (
            "id", "original_requirement", "original_date", "implementation", "supporting_research",
            "source_files", "tests", "operational_evidence", "archive_locations",
            "remaining_limitations", "classification")) + "</tr>"
        for r in rows_)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Original eight requirements reconciliation — 20 December 2026</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#172b3a}}table{{border-collapse:collapse;width:100%;font-size:12px}}th,td{{border:1px solid #cbd5df;padding:6px;vertical-align:top}}th{{background:#e8eff3}}code{{font-family:Consolas,monospace}}</style></head><body>
<h1>Brian original eight requirements (A–H) — final reconciliation</h1>
<p>Candidate <code>{html.escape(commit)}</code> / tree <code>{html.escape(tree)}</code>. Each row records the original requirement/date, actual implementation, research, source, tests, operational evidence, exact archive location, limitations and final classification.</p>
<table><thead><tr><th>ID</th><th>Original requirement</th><th>Date</th><th>Implementation</th><th>Research</th><th>Source files</th><th>Tests</th><th>Operational evidence</th><th>Archive location</th><th>Limitations</th><th>Classification</th></tr></thead><tbody>{trs}</tbody></table>
<p>See also <a href="Requirements_Traceability_Matrix.html">30-requirement matrix</a>, <a href="Requirements_Closure_Before_After_20261220.html">before/after closure</a> and <a href="../START_HERE.html">START_HERE</a>.</p>
</body></html>"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--candidate-commit", required=True)
    ap.add_argument("--candidate-tree", required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args(argv)
    data = rows(args.candidate_commit, args.candidate_tree)
    payload = {
        "schema": SCHEMA,
        "created_at_utc": "2026-12-20T00:00:00Z",
        "candidate_commit": args.candidate_commit,
        "candidate_tree": args.candidate_tree,
        "classification": "FINAL_ORIGINAL_EIGHT_REQUIREMENT_RECONCILIATION",
        "rows": data,
        "counts": {c: sum(1 for r in data if r["classification"] == c) for c in sorted({r["classification"] for r in data})},
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, text in (
        ("Original_Eight_Requirements_Reconciliation.json", json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"),
        ("Original_Eight_Requirements_Reconciliation.md", render_md(data, args.candidate_commit, args.candidate_tree)),
        ("Original_Eight_Requirements_Reconciliation.html", render_html(data, args.candidate_commit, args.candidate_tree)),
    ):
        (args.out_dir / name).write_text(text, encoding="utf-8", newline="\n")
    print(json.dumps({"rows": len(data), "counts": payload["counts"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
