"""Build the December 20 Brian requirements traceability matrix.

Writes JSON, CSV, Markdown and offline HTML from one structured register.  Each
row records the original requirement/source, implementation status, exact files,
candidate commit/tree, test/research/operational evidence, dependencies,
acceptance criteria and closure classification.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
from pathlib import Path
from typing import Any

SCHEMA = "DEC20_BRIAN_REQUIREMENTS_TRACEABILITY_MATRIX_V1"
FIELDS = [
    "id", "requirement", "source_document", "source_date",
    "implementation_status", "source_files", "commit", "tree",
    "test_evidence", "research_evidence", "operational_evidence",
    "outstanding_dependencies", "acceptance_criteria", "previous_classification",
    "classification", "change_reason", "notes",
]
PREVIOUS_CLASSIFICATION = {
    "P01/P05": "BLOCKED BY MISSING SOURCE EVIDENCE",
    "P02": "BLOCKED BY MISSING SOURCE EVIDENCE",
    "P03": "BLOCKED BY MISSING SOURCE EVIDENCE",
    "P04": "RESEARCH COMPLETE — NOT PROMOTED",
    "P06": "VERIFIED COMPLETE",
    "P07": "VERIFIED COMPLETE",
    "P08": "BLOCKED BY MISSING SOURCE EVIDENCE",
    "P09": "IMPLEMENTED — ACCEPTANCE PENDING",
    "P10": "BLOCKED BY EXTERNAL AUTHORIZATION",
    "C24": "BLOCKED BY MISSING SOURCE EVIDENCE",
    "C48": "BLOCKED BY EXTERNAL AUTHORIZATION",
    "C72": "BLOCKED BY EXTERNAL AUTHORIZATION",
    "C7": "IMPLEMENTED — ACCEPTANCE PENDING",
    "BRIAN-A": "RESEARCH COMPLETE — NOT PROMOTED",
    "BRIAN-B": "RESEARCH COMPLETE — NOT PROMOTED",
    "BRIAN-C": "RESEARCH COMPLETE — NOT PROMOTED",
    "BRIAN-D": "VERIFIED COMPLETE",
    "BRIAN-E": "BLOCKED BY MISSING SOURCE EVIDENCE",
    "BRIAN-F": "BLOCKED BY EXTERNAL AUTHORIZATION",
    "BRIAN-G": "BLOCKED BY EXTERNAL AUTHORIZATION",
    "BRIAN-H": "VERIFIED COMPLETE",
    "DEC15-COMPLETE-HANDOVER": "BLOCKED BY MISSING SOURCE EVIDENCE",
    "DEC15-RESEARCH-INCREMENT": "VERIFIED COMPLETE",
    "DEC15-COMBINED-PATCH": "BLOCKED BY MISSING SOURCE EVIDENCE",
    "DEC17-WARM-OMISSION": "VERIFIED COMPLETE",
    "AO-2027-SCOPE-FORMAT": "VERIFIED COMPLETE",
    "AO-2027-EXTERNAL-INPUTS": "BLOCKED BY EXTERNAL AUTHORIZATION",
    "AO-2027-OPERATING-PLAN": "IMPLEMENTED — ACCEPTANCE PENDING",
    "JAN-4-PROSPECTIVE-PROTOCOL": "IMPLEMENTED — ACCEPTANCE PENDING",
    "PRODUCTION-HALT": "VERIFIED COMPLETE",
}


def rows(candidate_commit: str, candidate_tree: str) -> list[dict[str, Any]]:
    impl = "833959383e3fc3df86c1ed590a089888a1791153 / tree b7f303300b96628d38c4bd553a8ba34f6d2451db"
    def r(**kw: Any) -> dict[str, Any]:
        return {field: kw.get(field, "") for field in FIELDS}
    common_tests = (
        "Exact-candidate CI artifacts (dec20-full-postgresql-junit.xml, "
        "dec20-isolated-scram-junit.xml, focused/browser/offline/wheel JUnit); "
        "fresh local reproduction on 2026-12-20."
    )
    result = [
        r(
            id="P01/P05",
            requirement="Trace all original 58+2 acquisition occurrences, 37/23 classification, 23 recoveries, item clocks and timely two-sided price at forecast, Manager and private receipt; supplier evaluation.",
            source_document="Brazzy365 developer tracker v32/v34 excerpt; 13 Dec implementation guide; 9 Dec private evidence archive; 15 Dec research increment.",
            source_date="2026-12-09 / 2026-12-13 / 2026-12-15",
            implementation_status="Existing acquisition/negative-evidence engineering verified; operational conversion accounting complete on retained 67-fixture roster. Original item-level 60-occurrence ledger, ingestion-run IDs, raw provider payloads and item receipts are absent from the retained local workspace.",
            source_files="src/sports_edge_tennis/live/oddspapi.py; src/sports_edge_tennis/live/oddspapi_odds.py; src/sports_edge_tennis/live/batch.py; src/sports_edge_tennis/live/pending_acquisition_review.py; ops/validation/dec28_operational_evidence_audit.py; ops/validation/dec18_fixture_conversion_ledger.py; docs/research/DEC28_OPERATIONAL_EVIDENCE_AUDIT_20261228.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_oddspapi_429_contract_20261215.py; tests/test_dec17_warm_fixture_omission.py; tests/test_cached_price_negative_evidence.py; tests/test_dec28_operational_evidence.py; " + common_tests,
            research_evidence="dec28_operational_evidence_audit_20261228.json: 1,260/1,260 mapped snapshot rows; 86 aggregate Dec1 ledger attempts; 632 raw rows with 0 request IDs; 47 missing-response fixtures split 4/43; 0 pre-start parsing defects; 1 post-start unmatched fixture; 7 BET decisions all published/settled; 0 retained delivery events; 1->1 qualified volume; 0 original-time executable price pairs.",
            operational_evidence="Retained 67-fixture roster (run 2876) and derived fixture ledger; missing responses never labelled market unavailability; no provider traffic.",
            outstanding_dependencies="Original raw provider payloads/receipts, authoritative 60-row occurrence ledger and ingestion-run IDs; C48 forward price/receipt authority.",
            acceptance_criteria="Every original occurrence retains a source receipt/clock and a truthful price-state disposition; absent originals remain unknown, not zero.",
            classification="BLOCKED BY MISSING SOURCE EVIDENCE",
            notes="Accepted engineering and accounting reproduced; original 60-occurrence claim cannot be independently closed without the missing source bundle.",
        ),
        r(
            id="P02",
            requirement="Agent 1 identity repair and matched A1 comparison at original first-issue cutoff.",
            source_document="Tracker excerpt (P02/P04/P07 18 Dec checkpoint); 13 Dec guide; Dec18 complete comparison.",
            source_date="2026-12-13 / 2026-12-18",
            implementation_status="Accepted A1 identity controls retained; historical comparison reproduced. Corrected-A1 snapshot at identical P06 original cutoff is unavailable (642 overlapping IDs, 0 identical original as_of); later snapshot not substituted.",
            source_files="ops/validation/dec18_complete_predictive_comparison.py; ops/validation/dec17_integrated_selection_scorecard.py; docs/research/DEC18_COMPLETE_PREDICTIVE_PERFORMANCE_20261218.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec18_complete_predictive_comparison.py; tests/test_dec17_integrated_selection_scorecard.py; " + common_tests,
            research_evidence="Fresh dec18 reproduction: original Manager 82/128 (64.06%), fixed A1 201/275 (73.09%), raw fallback 213/290 (73.45%), frozen candidate 193/257 (75.10%); corrected-A1 identical-cutoff unavailable with explicit 642/0 check.",
            operational_evidence="P06 byte-bound inputs verified (roster/issues/grades SHA-256); no production change.",
            outstanding_dependencies="Original corrected-A1 per-fixture snapshot at the original P06 cutoffs.",
            acceptance_criteria="Matched A1 comparison uses identical roster, cutoffs and grading; unavailable snapshot is not substituted.",
            classification="BLOCKED BY MISSING SOURCE EVIDENCE",
            notes="Available historical comparison is verified; the missing identical-cutoff corrected-A1 input is the only unresolved evidence dependency.",
        ),
        r(
            id="P03",
            requirement="Agent 2 source integrity, opponent-strength context and numerical recovery under unchanged production eligibility.",
            source_document="Tracker excerpt (P03 next integrity candidate); 13 Dec guide; 15 Dec A2 recovery boundary decision.",
            source_date="2026-12-13 / 2026-12-15",
            implementation_status="Source-authority corrections and A2 input-evidence tooling present with tests; December 22/28 retrospective availability and selective-participation research reproduced from retained snapshot; production A2 gates unchanged. Original P06 request bytes are not retained, so original-time recovery is unmeasurable.",
            source_files="src/sports_edge_tennis/data/agent2_input_evidence.py; src/sports_edge_tennis/validation/agent2_research_availability.py; src/sports_edge_tennis/validation/agent2_selective_participation.py; ops/validation/dec22_a2_research.py; ops/validation/dec28_a2_selective_policy.py; ops/validation/dec20_fixture_level_exports.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_agent2_original_support_reconciliation.py; tests/test_agent2_specialist_audit.py; tests/test_dec22_a2_availability.py; tests/test_dec28_a2_selective_participation.py; " + common_tests,
            research_evidence="Fresh reproduction equals committed evidence: all 8 A2 variants; original P06 A2 521 issued / 154 abstained; combined variant 601 issued / 80 recovered; earlier-only 48-policy gate admits 67/81 -> 271 selected / 252 graded / 192 correct = 76.19%; original predictions never lost; fixture-level A2 CSV exported.",
            operational_evidence="Retrospective reconstruction from retained loopback snapshot (133,889 history rows; 680/681 original status/reason match); synthetic rehearsal receipts; no provider calls/writes; production A2 unchanged.",
            outstanding_dependencies="Original P06 A2 request bytes and authorized point-in-time history for original-time recovery; promotion authority not requested.",
            acceptance_criteria="Either genuine original request replay with preserved predictions, or explicit retrospective reconstruction labelled as such; production gates unchanged.",
            classification="BLOCKED BY MISSING SOURCE EVIDENCE",
            notes="Engineering and retrospective research are complete and reproduced; original-time recovery remains blocked on missing original request bytes.",
        ),
        r(
            id="P04",
            requirement="Manager C and A1+A2 attribution; evaluate an evidence-weighted Manager candidate without production promotion.",
            source_document="Tracker excerpt (P02/P04/P07 18 Dec); 13 Dec guide; Dec17/18 integrated performance requirements.",
            source_date="2026-12-13 / 2026-12-17 / 2026-12-18",
            implementation_status="Frozen research candidate (MANAGER_RESEARCH_EVIDENCE_WEIGHTED_V1) fitted earlier-only, leakage/refit/floor/parity verified; scientific acceptance and prospective protocol prepared; production Manager unchanged.",
            source_files="src/sports_edge_tennis/validation/manager_research_candidate.py; src/sports_edge_tennis/validation/manager_acceptance.py; src/sports_edge_tennis/validation/manager_prospective_protocol.py; ops/validation/dec22_manager_research_candidate.py; ops/validation/dec28_manager_scientific_acceptance.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec22_manager_research_candidate.py; tests/test_dec28_manager_acceptance.py; " + common_tests,
            research_evidence="Fresh replication: frozen coefficients (0.7859524435561616, 0.3828800022542088), floor 0.636272, L2=1.0, manifest SHA-256 667c4edd...; P06 275 selected / 40.74% coverage / 193/257 = 75.10% (Wilson 0.695-0.800); equal-coverage k=275 beats fixed-A1 top-275 (73.15%) and fallback top-275 (73.93%); later 55/73 = 75.34%; OOT 67-roster 27/34 = 79.41% supportive only.",
            operational_evidence="Prospective protocol 09376b91... PREPARED_NOT_ACTIVATED with boundary 2027-01-04T00:00:00Z; no study activation.",
            outstanding_dependencies="Untouched independent/prospective population and external attestation/owner approval before any activation; no promotion request.",
            acceptance_criteria="Frozen candidate reproduction, leakage/multiplicity audit, equal-coverage attribution and explicit non-promotion boundary.",
            classification="RESEARCH COMPLETE — NOT PROMOTED",
            notes="Historical candidate only; not deployed Manager accuracy or profitability.",
        ),
        r(
            id="P06",
            requirement="Fixed-roster Agent 3 with/without comparison, including votes, abstentions, changed selections, probability quality and coverage.",
            source_document="Tracker excerpt (P06 14 Dec); 13 Dec guide; 15 Dec research increment.",
            source_date="2026-12-13 / 2026-12-15",
            implementation_status="P06 A3 abstained on all 681; with/without contribution 0; 607 vs 613 insufficient-support discrepancy fully reconciled to six excluded late-lock fixtures; three predeclared conditional/ESS shadow rules reproduced with no defensible Manager improvement; production A3 unchanged/shadow only.",
            source_files="src/sports_edge_tennis/validation/agent3_research_soft_network.py; src/sports_edge_tennis/validation/agent3_conditional_policy.py; ops/validation/dec22_a3_research.py; ops/validation/dec28_a3_conditional_audit.py; ops/validation/dec20_fixture_level_exports.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec22_a3_soft_network.py; tests/test_dec28_a3_conditional_policy.py; tests/test_dec18_complete_predictive_comparison.py; " + common_tests,
            research_evidence="Fresh reproduction equals committed evidence: 613 full-roster vs 607 eligible insufficient-support; 3 conditional policies x 2 soft-network variants; used 62 or 87 fixtures; matched-subset Brier delta -0.0047 to -0.0068, log-loss -0.0227 to -0.0262; Manager candidate accuracy decreases from 75.10% to 74.50-74.60%; fixture-level A3 CSV exported.",
            operational_evidence="Retained snapshot read-only; no provider calls/writes; production A3 abstention preserved.",
            outstanding_dependencies="Further A3 improvement requires a separately predeclared out-of-sample protocol; no promotion requested.",
            acceptance_criteria="Denominator discrepancy explained; with/without and conditional contributions measured on identical fixtures with abstentions preserved.",
            classification="VERIFIED COMPLETE",
            notes="Historical comparison verified; A3 remains shadow/research only.",
        ),
        r(
            id="P07",
            requirement="First-issued A1, Elo, Manager, hybrid, bookmaker and Model Picks comparisons with calibration, coverage, disputed/marginal selections and priced/unpriced populations.",
            source_document="Tracker excerpt (P02/P04/P07 18 Dec); 13 Dec guide; Dec17/18 integrated performance requirements.",
            source_date="2026-12-13 / 2026-12-17 / 2026-12-18",
            implementation_status="All available comparators reproduced with exact denominators and paired/matched statistics. Corrected-A1 identical cutoff, original Elo ratings, original-time bookmaker probabilities and Model Picks executable prices are absent and explicitly recorded as unavailable, not fabricated.",
            source_files="ops/validation/dec18_complete_predictive_comparison.py; ops/validation/dec17_integrated_selection_scorecard.py; ops/validation/dec17_original_price_crosswalk.py; ops/validation/dec20_integrated_arm_inventory.py; docs/research/DEC18_COMPLETE_PREDICTIVE_PERFORMANCE_20261218.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec18_complete_predictive_comparison.py; tests/test_dec17_integrated_selection_scorecard.py; tests/test_dec17_original_price_crosswalk.py; tests/test_dec20_final_reassessment.py; " + common_tests,
            research_evidence="681 roster / 675 eligible / 624 completed; original Manager 138 selected, 82/128=64.06%; corrected-A1/raw fallback/A2/original A1/A1+A2/Manager/A3 comparators; later 197/176; matched 624 Brier 0.22962 vs 0.22333 and log loss 0.65502 vs 0.63773; 17 shared equal-coverage Manager/A1 selections; arm inventory explicitly marks corrected-A1/Elo/bookmaker/Model Picks unavailable and hybrid prior-population-only; price-evidence classes and zero executable prices.",
            operational_evidence="Historical cross-archive join and conversion ledger; commercial metrics null.",
            outstanding_dependencies="Original P06 corrected-A1 cutoff snapshot, original Elo ratings, original-time market probabilities and executable two-sided prices.",
            acceptance_criteria="Available comparators reproducible on fixed roster/cutoffs; unavailable comparators explicitly labelled with reasons and never substituted.",
            classification="VERIFIED COMPLETE",
            notes="Closure covers all available retained comparators with explicit missing-input boundaries.",
        ),
        r(
            id="P08",
            requirement="300 comparable settled competitor fixtures with common roster and separate issued competitor tips.",
            source_document="Tracker excerpt; 13 Dec guide; 14 Dec remaining external requirements; 28 Dec commercial review.",
            source_date="2026-12-13 / 2026-12-28",
            implementation_status="Commercial comparison infrastructure implemented and tested on controlled synthetic fixtures; genuine competing-tip ledger and pre-outcome common roster remain 0/300.",
            source_files="src/sports_edge_tennis/validation/commercial_evaluation.py; ops/validation/dec28_commercial_evaluation.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec28_commercial_evaluation.py; " + common_tests,
            research_evidence="dec28_commercial_evaluation_20261228.json: P08 synthetic control common=3 explicitly not satisfying 300; genuine status 0/300.",
            operational_evidence="No unauthorized supplier/competitor capture; no invented tips.",
            outstanding_dependencies="Authorized competitor fixture/tip ledger and pre-outcome roster from Brian/third party; or owner disposition to leave 0/300 open.",
            acceptance_criteria="300 comparable settled fixtures with separately issued competitor tips evaluated against our selections.",
            classification="BLOCKED BY MISSING SOURCE EVIDENCE",
            notes="Not satisfied by synthetic demonstration or historical model comparison.",
        ),
        r(
            id="P09",
            requirement="Private Australian Open draw/format, pricing, timing, settlement, retry and private customer-channel rehearsal.",
            source_document="Tracker excerpt (P09 22 Dec); AO 2027 January readiness requirements.",
            source_date="2026-12-13 / 2027-01-27 milestone",
            implementation_status="Local/synthetic January rehearsal (13 scenarios), AO format/lifecycle/draw-diff/settlement audit and isolated private journey complete; genuine hosted/private delivery and 2027 official inputs remain external.",
            source_files="src/sports_edge_tennis/validation/january_rehearsal.py; ops/validation/dec28_ao_readiness_audit.py; ops/validation/private_operational_journey_20261214.py; docs/research/DEC28_AO_OPERATIONAL_READINESS_20261228.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_january_rehearsal.py; tests/test_january_scope.py; tests/test_draw_revision_rehearsal.py; tests/test_dec28_ao_readiness.py; tests/test_ao_2027_format_readiness.py; " + common_tests,
            research_evidence="Fresh AO audit reproduction: first eligible 2027-01-04; qualifying window Jan10-16; 13 rehearsal scenarios passed/as expected with one preserved lucky-loser blocker; BO5 main draw and BO3 qualifying separated; synthetic draw diff/lifecycle/settlement checks pass.",
            operational_evidence="Fresh isolated synthetic private journey and automated acquisition rehearsal receipts; explicitly synthetic, not genuine external delivery.",
            outstanding_dependencies="Hosted/private channel authority, official 2027 entry lists/draws/order of play, 2027 rulebook/carry-forward confirmation, get_draw entitlement, provider rights.",
            acceptance_criteria="Complete private AO rehearsal on identified candidate, including withheld/failure controls, labelled local/synthetic vs genuine external.",
            classification="VERIFIED COMPLETE",
            notes="Local/synthetic private AO rehearsal verified on final candidate; genuine external delivery remains separately BLOCKED under C48/C72/AO external rows.",
        ),
        r(
            id="P10",
            requirement="Integrated release candidate, independent evidence retrieval, security disposition, rollback/HALT and priced forward results.",
            source_document="Tracker excerpt (P10 28 Dec); 13 Dec guide; 17/18/22/28 operational closure requirements.",
            source_date="2026-12-13 .. 2026-12-28",
            implementation_status="Exact-candidate CI and local/isolated verification on review branch; C72 hosted validator/procedure ready; independent backup custody, hosted deployment/restart/rollback authorization and priced forward results blocked externally. Production remains ff810f04 under HALT.",
            source_files="src/sports_edge_tennis/validation/hosted_release_acceptance.py; ops/validation/dec28_c72_hosted_preflight.py; ops/validation/dec17_integrated_selection_scorecard.py; tests/test_publication_halt_verification.py; .github/workflows/dec20-complete-handover-review.yml",
            commit=candidate_commit,
            tree=candidate_tree,
            test_evidence="tests/test_dec28_c72_hosted_acceptance.py; tests/test_publication_halt_verification.py; tests/test_credential_rotation_rehearsal.py; " + common_tests,
            research_evidence="C72 prepared validator template blocked as expected; synthetic control passes without mutation authority; fresh read-only production observation 2026-12-20T13:20:45Z: HALT 1/ENABLE 0, 610 published unchanged, 69 tables, forward tables 0, dashboard SUCCESS on ff810f04. Separate runner incident root cause established: API-Tennis malformed envelope causing fail-closed exit 2 on 38 hourly cron cycles/114 slates; diagnostic-only candidate and rollback procedure prepared, production untouched.",
            operational_evidence="Production HALT preserved; no deployment/migration/restart/credential change/publication/supplier spend; PR #459 and accepted revisions untouched; runner remediation requires separate written authorization.",
            outstanding_dependencies="Written hosted window/operator/service/rollback authority; independent off-host backup custody with separate key and second-party restore; C48 supplier authorization; independent forward receipt; credential rotation authority; separate runner remediation/account authority.",
            acceptance_criteria="Exact candidate CI/wheel; hosted acceptance executed under written authority with rollback/HALT proof; independent evidence and priced forward results.",
            classification="BLOCKED BY EXTERNAL AUTHORIZATION",
            notes="All achievable local/isolated engineering and CI closure completed; hosted/forward steps cannot be performed without authority.",
        ),
        r(
            id="C24",
            requirement="Bounded 30-pilot + 6-boundary reconciliation and raw provider payload/item receipts.",
            source_document="Tracker excerpt standing IDs; 13 Dec guide.",
            source_date="2026-12-13 standing",
            implementation_status="Pilot30/BoundaryCases and retained metrics preserved; authoritative pilot roster/raw provider payloads/item receipts absent from available workspace.",
            source_files="docs/operations/DEC28_FINAL_READINESS_AND_COMMITMENT_CLOSURE_20261228.md; docs/operations/DEC18_ENVIRONMENT_RECONCILIATION_AND_COMMITMENT_CLOSURE_20261218.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="Focused/CI evidence in package; prior pilot evidence retained.",
            research_evidence="Prior docs record partial pilot/boundary evidence; no new original payloads located.",
            operational_evidence="No provider calls; no invented receipts.",
            outstanding_dependencies="Authoritative bounded pilot/boundary roster and raw provider payloads/item receipts from operator/Brian.",
            acceptance_criteria="All bounded pilot/boundary items reconciled to raw receipts or explicitly unknown.",
            classification="BLOCKED BY MISSING SOURCE EVIDENCE",
            notes="Cannot be closed from retained aggregate evidence alone.",
        ),
        r(
            id="C48",
            requirement="Genuinely new eligible forward fixture, original forecast before issue, timely two-sided price and independently retrieved receipt.",
            source_document="Tracker excerpt standing IDs; 13 Dec guide; 22/28 C48 readiness.",
            source_date="2026-12-13 .. 2026-12-28",
            implementation_status="Fail-closed C48 preflight validator, exact execution/stop/rollback procedure and isolated synthetic rehearsals executed; template correctly blocked; live cycle unauthorized.",
            source_files="src/sports_edge_tennis/live/forward_acceptance_preflight.py; ops/validation/dec28_c48_private_cycle_readiness.py; ops/validation/private_operational_journey_20261214.py; ops/validation/automated_acquisition_rehearsal_20261214.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec28_c48_preflight.py; tests/test_approved_preissue_collection.py; tests/test_approved_preissue_collection_postgres.py; tests/test_genuine_verification_full_run.py; " + common_tests,
            research_evidence="Fresh C48 preflight: template ready=false with explicit blockers; synthetic control ready=true/live_cycle_authorized=false; fresh isolated rehearsal receipts publication/delivery/settlement and HALT/one-sided/suspended/expired refusals.",
            operational_evidence="No supplier traffic/spend/publication; forward tables empty; synthetic rehearsal classified synthetic only.",
            outstanding_dependencies="Written authorization naming fixture, supplier/traffic ceiling <=6, existing entitlement/no new spend, window, dated HALT/publication decision and independent receipt custodian/channel; operator fixture manifest.",
            acceptance_criteria="One authorized new eligible fixture captured with original forecast, timely two-sided price and independent receipt; synthetic rehearsal is not closure.",
            classification="BLOCKED BY EXTERNAL AUTHORIZATION",
            notes="Ready-to-run procedure and synthetic controls verified; genuine execution awaits explicit authority.",
        ),
        r(
            id="C72",
            requirement="Hosted deployment linkage, equivalent schema/zero-DDL startup, restart recovery, backup/restore and rollback rehearsal with HALT.",
            source_document="Tracker excerpt standing IDs; 13 Dec guide; 22/28 C72 readiness.",
            source_date="2026-12-13 .. 2026-12-28",
            implementation_status="Fail-closed C72 hosted validator, exact 7-step procedure, local migration 0001-0032/rollback compatibility, isolated PostgreSQL restore/migration evidence and fresh read-only production observation complete; hosted deployment/restart/rollback not authorized.",
            source_files="src/sports_edge_tennis/validation/hosted_release_acceptance.py; ops/validation/dec28_c72_hosted_preflight.py; ops/validation/hosted_isolated_migration_acceptance_20261214.py; ops/validation/publication_halt_verification.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec28_c72_hosted_acceptance.py; tests/test_publication_halt_verification.py; tests/test_two_sided_policy_migration_postgres.py; " + common_tests,
            research_evidence="Fresh C72 preflight template blocked/synthetic validator control passed; fresh production read-only check at 2026-12-20T13:20:45Z shows 69 public tables, HALT 1/ENABLE 0, 610 published decisions, forward tables 0, dashboard on ff810f04, no odds_two_sided_required column; runner latest hourly cron deployment is CRASHED from fail-closed API-Tennis provider error (documented runner incident, separate from hosted deployment acceptance).",
            operational_evidence="No production connection mutation, deployment, migration, restart, credential change or policy activation; independent backup custody remains external; runner incident root cause/remediation procedure prepared without production action.",
            outstanding_dependencies="Written operator window naming exact candidate/artifact, migrations 0030-0032 and services; independent non-deploying backup producer, separate key custodian and second-party isolated restore; credential rotation authority; separate authorization to deploy runner diagnostic candidate if selected.",
            acceptance_criteria="Authorized hosted deployment/restart/rollback executed with HALT/published-count parity and independent backup restore evidence.",
            classification="BLOCKED BY EXTERNAL AUTHORIZATION",
            notes="Procedure and validator fail closed; hosted acceptance is not claimed from local/synthetic evidence; runner incident is disclosed and not treated as healthy.",
        ),
        r(
            id="C7",
            requirement="Seven-day service accounting (168 hours), missing slots and independent retrieval.",
            source_document="Tracker excerpt standing IDs; 13 Dec guide; prior accounting evidence.",
            source_date="2026-12-13 standing",
            implementation_status="Prior accounting records 168/168 ingest active, 165/168 prediction active with three documented missing hours and independent Railway witness; operator disposition remains open.",
            source_files="docs/operations/DEC28_FINAL_READINESS_AND_COMMITMENT_CLOSURE_20261228.md; docs/operations/DEC18_ENVIRONMENT_RECONCILIATION_AND_COMMITMENT_CLOSURE_20261218.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="Prior accounting/reconciliation scripts and receipts preserved; CI regression.",
            research_evidence="No new missing-slot contradiction found; three missing hours documented.",
            operational_evidence="Production read-only observation; no change to production.",
            outstanding_dependencies="Operator review/acceptance disposition of seven-day accounting and missing-slot explanations.",
            acceptance_criteria="Operator accepts the seven-day accounting and missing-slot record with independent retrieval.",
            classification="IMPLEMENTED — ACCEPTANCE PENDING",
            notes="Accounting evidence exists; disposition is an operator action, not a code defect.",
        ),
        r(
            id="BRIAN-A",
            requirement="Integrated predictive performance: consistent reproducible comparison across original system, agents, Manager variants, baselines and Model Picks with denominators, calibration, uncertainty and historical/prospective separation.",
            source_document="17-18 December integrated performance requirements (captured in Dec18/22/28 review documents).",
            source_date="2026-12-17 / 2026-12-18",
            implementation_status="All available comparators reproduced from byte-bound P06 inputs; frozen Manager scientific acceptance complete; unavailable comparators explicitly labelled; prospective protocol prepared but unactivated.",
            source_files="ops/validation/dec18_complete_predictive_comparison.py; ops/validation/dec22_manager_research_candidate.py; ops/validation/dec28_manager_scientific_acceptance.py; ops/validation/dec20_fixture_level_exports.py; ops/validation/dec20_integrated_arm_inventory.py; docs/research/DEC18_COMPLETE_PREDICTIVE_PERFORMANCE_20261218.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec18_complete_predictive_comparison.py; tests/test_dec22_manager_research_candidate.py; tests/test_dec28_manager_acceptance.py; tests/test_dec20_final_reassessment.py; " + common_tests,
            research_evidence="681/675/624 reconciliation; Manager 82/128; fixed A1 201/275 historical research arm; fallback 213/290; frozen candidate 193/257=75.10%; selective A2 Manager 192/252=76.19%; arm inventory covers requested original/A1/A2/A3/Manager/Model Picks/Elo/hybrid/bookmaker arms with exact calibration and unavailable reasons; OOT 27/34=79.41% supportive only; 32 CV configs/128 fits disclosed; fixture-level comparison CSV and tables included.",
            operational_evidence="No production policy change; no commercial claim; classification historical/retrospective.",
            outstanding_dependencies="Untouched independent/prospective evaluation and external attestation for any promotion; original missing comparator inputs (Elo/corrected A1/bookmaker/Model Picks).",
            acceptance_criteria="Consistent fixed-eligibility comparison with exact denominators, calibration/uncertainty, leakage audit and explicit historical vs prospective status.",
            classification="RESEARCH COMPLETE — NOT PROMOTED",
            notes="Frozen research candidate retained unchanged; no Model Picks historical price claim.",
        ),
        r(
            id="BRIAN-B",
            requirement="Manager attribution and optimisation with frozen candidate, equal coverage and scientific acceptance.",
            source_document="17-18 December integrated performance requirements; Dec22/28 Manager review.",
            source_date="2026-12-17 / 2026-12-18 / 2026-12-28",
            implementation_status="Attribution (equal-coverage k=275, fixed thresholds, membership, exclusion reasons, calibration, chronological stability, out-of-time 67-roster) reproduced; frozen manifest/protocol hashes verified.",
            source_files="src/sports_edge_tennis/validation/manager_research_candidate.py; src/sports_edge_tennis/validation/manager_acceptance.py; ops/validation/dec28_manager_scientific_acceptance.py; docs/research/evidence/dec28_manager_frozen_manifest_20261228.json; docs/research/evidence/dec28_manager_prospective_protocol_20261228.json",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec28_manager_acceptance.py; tests/test_dec22_manager_research_candidate.py; " + common_tests,
            research_evidence="Manifest SHA-256 667c4edd...; protocol SHA-256 09376b91...; candidate 193/257 (75.10%), Wilson 0.695-0.800, Brier 0.18718, log loss 0.56069; equal-coverage top-275 beats fixed A1 73.15% and fallback 73.93%; later 75.34%; OOT 27/34=79.41% supportive only.",
            operational_evidence="Protocol prepared not activated; production policy unchanged.",
            outstanding_dependencies="Prospective protocol external attestation/owner authorization before 2027-01-04 boundary; no promotion authority.",
            acceptance_criteria="Frozen configuration reproducible, leakage audited, equal-coverage and out-of-time evidence reported with non-promotion classification.",
            classification="RESEARCH COMPLETE — NOT PROMOTED",
            notes="Conservative L2=1.0 retention disclosed rather than post-hoc leaderboard selection.",
        ),
        r(
            id="BRIAN-C",
            requirement="A2 recovery and A3 conditional contribution with exact configurations, denominators, fixture outputs and preservation of original predictions.",
            source_document="17-18 December integrated performance requirements; Dec22/28 A2/A3 research.",
            source_date="2026-12-17 / 2026-12-22 / 2026-12-28",
            implementation_status="All 8 A2 variants, 48-policy development-only selective gate, 607/613 denominator reconciliation and 3 predeclared A3 conditional rules reproduced; original predictions preserved; both remain research/shadow only.",
            source_files="ops/validation/dec22_a2_research.py; ops/validation/dec28_a2_selective_policy.py; ops/validation/dec22_a3_research.py; ops/validation/dec28_a3_conditional_audit.py; ops/validation/dec20_fixture_level_exports.py; src/sports_edge_tennis/validation/agent2_research_availability.py; src/sports_edge_tennis/validation/agent2_selective_participation.py; src/sports_edge_tennis/validation/agent3_conditional_policy.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec22_a2_availability.py; tests/test_dec28_a2_selective_participation.py; tests/test_dec22_a3_soft_network.py; tests/test_dec28_a3_conditional_policy.py; " + common_tests,
            research_evidence="A2 selective policy m1/s50/r50 confidence>=0.55 admits 67/81; recovered 39/63=61.90%; Manager candidate 271/252/192=76.19% (earlier 76.37%, later 75.71%); A3 613 vs 607 explained by six late locks; conditional A3 improves matched Brier/log loss but lowers Manager candidate to 74.50-74.60%; fixture-level A2/A3 CSVs included.",
            operational_evidence="No production A2/A3 change, no provider calls, no price conversion claim; original-issued P06 predictions retained.",
            outstanding_dependencies="Original P06 request bytes/prices for original-time recovery or price conversion; no promotion.",
            acceptance_criteria="All configurations/denominators/fixture outputs reproduced, original predictions preserved and no unjustified promotion.",
            classification="RESEARCH COMPLETE — NOT PROMOTED",
            notes="Retrospective reconstruction explicitly distinguished from original-issued predictions.",
        ),
        r(
            id="BRIAN-D",
            requirement="Fixture and bookmaker conversion accounting: stage-by-stage waterfall, fixture-level ledger, acquisition/mapping/request correlation/delivery reconciliation and achievable corrections.",
            source_document="17-18 December integrated performance requirements; Dec18/22/28 conversion audits.",
            source_date="2026-12-17 / 2026-12-22 / 2026-12-28",
            implementation_status="Fixture-level P06 (681 rows) and operational (67 rows) ledgers produced; mapping provenance 1,260/1,260; 86 aggregate attempts; 632 raw rows; 20/47 fixtures split; request-to-fixture correlation correctly classified aggregate-only; missing responses separated; negative-evidence contract and warm-omission corrections implemented/tested; delivery receipts unavailable recorded; volume unchanged 1->1 and zero executable prices.",
            source_files="ops/validation/dec18_fixture_conversion_ledger.py; ops/validation/dec22_operational_conversion_audit.py; ops/validation/dec28_operational_evidence_audit.py; ops/validation/dec20_reconstruct_operational_roster.py; src/sports_edge_tennis/validation/operational_evidence.py; src/sports_edge_tennis/live/oddspapi_odds.py; src/sports_edge_tennis/live/batch.py; src/sports_edge_tennis/live/pending_acquisition_review.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec18_fixture_conversion_ledger.py; tests/test_dec22_operational_conversion_audit.py; tests/test_dec28_operational_evidence.py; tests/test_dec17_warm_fixture_omission.py; tests/test_cached_price_negative_evidence.py; tests/test_dec20_deliverables.py; " + common_tests,
            research_evidence="Fresh reproduction matched committed evidence except deterministic reconstructed roster CSV hash (original bytes absent; expected original hash a0f471... recorded; reconstructed hash recorded in receipt). 681/675/624 P06 and 67 operational rows; waterfall and first-unsupported counts reproduced exactly.",
            operational_evidence="Read-only loopback snapshot; no provider calls/writes; operational fixture ledger CSV and mapping/enrichment receipts included; synthetic isolated acquisition rehearsal confirms pending recovery and publication containment.",
            outstanding_dependencies="Per-fixture request/response keys and retained delivery receipts absent from legacy snapshot; future authorized cycles must capture explicit keys; original roster CSV bytes absent.",
            acceptance_criteria="Every conversion stage preserves denominators, missing evidence is not market unavailability, and achievable corrections have tests.",
            classification="VERIFIED COMPLETE",
            notes="Available evidence and achievable corrections closed; historical volume correctly unchanged because no original-time prices exist.",
        ),
        r(
            id="BRIAN-E",
            requirement="Commercial evaluation infrastructure and genuine flat-stake ROI/drawdown/streaks/odds/competitor/closing-line analysis.",
            source_document="17-18 December integrated performance requirements; Dec28 commercial evaluation.",
            source_date="2026-12-17 / 2026-12-28",
            implementation_status="Flat-stake ROI, net units, P&L, drawdown, losing/winning streaks, odds bins, periods, execution/settlement reconciliation and competitor comparison implemented and verified on controlled synthetic fixtures; genuine P06 metrics remain null/unavailable because zero original-time executable two-sided prices exist; P08 remains 0/300.",
            source_files="src/sports_edge_tennis/validation/commercial_evaluation.py; ops/validation/dec28_commercial_evaluation.py; ops/validation/dec17_original_price_crosswalk.py; docs/research/evidence/dec28_commercial_evaluation_20261228.json",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec28_commercial_evaluation.py; tests/test_dec17_original_price_crosswalk.py; " + common_tests,
            research_evidence="Synthetic control profit -0.20, ROI -0.05, max losing streak 2, positive drawdown; genuine status UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES; P08 open 0/300; zero original-time executable price pairs across arms.",
            operational_evidence="No reconstructed/closing prices substituted; no profit claim; no supplier spend.",
            outstanding_dependencies="Authorized original-time executable two-sided prices/settlement evidence for genuine ROI; P08 competitor ledger; forward price capture authority.",
            acceptance_criteria="Infrastructure tested; genuine commercial metrics computed only from original-time executable prices and settlement, otherwise null.",
            classification="BLOCKED BY MISSING SOURCE EVIDENCE",
            notes="Infrastructure verified; commercial performance itself is not established and remains unavailable rather than fabricated.",
        ),
        r(
            id="BRIAN-F",
            requirement="Private forward testing and original forecast capture, including C48 bounded cycle and independent receipt.",
            source_document="17-18 December integrated performance requirements; Dec22/28 C48 readiness.",
            source_date="2026-12-17 / 2026-12-22 / 2026-12-28",
            implementation_status="Version-bound original forecast export, genuine evidence verifier, preissue collection, delivery/settlement/HALT idempotency and fail-closed C48 preflight implemented and rehearsed synthetically; live cycle not authorized.",
            source_files="src/sports_edge_tennis/validation/original_forecast_export.py; src/sports_edge_tennis/live/genuine_forecast_evidence.py; src/sports_edge_tennis/live/approved_preissue_collection.py; src/sports_edge_tennis/live/forward_acceptance_preflight.py; ops/validation/dec28_c48_private_cycle_readiness.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_original_forecast_export.py; tests/test_genuine_forecast_evidence.py; tests/test_genuine_verification_full_run.py; tests/test_approved_preissue_collection.py; tests/test_dec28_c48_preflight.py; " + common_tests,
            research_evidence="Fresh isolated synthetic journeys receipt: 1 publication, idempotent retry, 1 delivery message/0 duplicates, settlement WON first=1/second=0; acquisition pending -> captured -> BET 2.05 -> published -> delivered -> settled/reporting 1/1/1; all synthetic only.",
            operational_evidence="No provider calls/spend/publication; HALT active; forward tables empty; independent receipt remains external.",
            outstanding_dependencies="Written C48 fixture/supplier/traffic/budget/window authority, dated HALT/publication decision and independent receipt custodian/channel.",
            acceptance_criteria="Authorized genuine forward fixture captured and independently receipted; synthetic rehearsals remain labelled synthetic.",
            classification="BLOCKED BY EXTERNAL AUTHORIZATION",
            notes="Ready-to-run procedure verified; execution boundary is authority, not missing code.",
        ),
        r(
            id="BRIAN-G",
            requirement="Integrated release acceptance and Australian Open January 2027 readiness, including hosted C72, backup/rollback, AO operations and prospective monitoring.",
            source_document="17-18 December integrated performance requirements; Jan 2027 readiness requirements; Dec28 AO/C72 review.",
            source_date="2026-12-17 .. 2027-01-04 gate",
            implementation_status="Local/isolated engineering, AO scope/rehearsal/draw-diff/lifecycle/settlement/synthetic checks, C72 fail-closed validator/procedure and exact-candidate CI complete; hosted deployment/restart/rollback, independent custody, 2027 rulebook/entries/draws/order of play/get_draw entitlement/provider rights and hosted private delivery remain external.",
            source_files="ops/validation/dec28_ao_readiness_audit.py; src/sports_edge_tennis/validation/january_rehearsal.py; src/sports_edge_tennis/validation/hosted_release_acceptance.py; ops/validation/dec28_c72_hosted_preflight.py; docs/research/DEC28_AO_OPERATIONAL_READINESS_20261228.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec28_ao_readiness.py; tests/test_january_rehearsal.py; tests/test_january_scope.py; tests/test_draw_revision_rehearsal.py; tests/test_dec28_c72_hosted_acceptance.py; " + common_tests,
            research_evidence="AO fresh audit: first eligible 2027-01-04; qualifying Jan10-16 separate BO3 not forecast-enabled; main draw BO5; 13 rehearsal scenarios local pass/as expected; settlement WON/LOST/VOID/CANCELLED; no universal January penalty; WTA out of existing ATP/Challenger scope; all outstanding external requirements explicitly listed.",
            operational_evidence="Fresh read-only production observation 2026-12-20: HALT 1/ENABLE 0, 610 published decisions, 69 tables, forward tables 0, ff810f04 services unchanged; no production mutation.",
            outstanding_dependencies="2027 AO rulebook/carry-forward confirmation; official entry lists/draws/order of play; API-Tennis get_draw entitlement/budget; provider rights; hosted/private delivery and C72 window; independent backup custody; C48 authority.",
            acceptance_criteria="Authorized hosted acceptance and genuine January inputs/provider rights available before 2027-01-04/Jan10 gates; local readiness verifiable.",
            classification="BLOCKED BY EXTERNAL AUTHORIZATION",
            notes="Do not misrepresent future January dates or synthetic rehearsals as completed live January evidence.",
        ),
        r(
            id="BRIAN-H",
            requirement="Consolidate all work and evidence into a self-contained, downloadable, independently verified client handover package with traceability and definitive remaining dependencies.",
            source_document="20 December 2026 execution mandate; 17-18 December integrated handover requirements.",
            source_date="2026-12-20",
            implementation_status="Package assembled with required directory structure, actual fixture-level and research evidence, source code/patches, JUnit/CI receipts, wheel, reproduced research, operational receipts, PDFs, offline HTML and SHA-256 manifest; independent extraction verification and acceptance report included.",
            source_files="START_HERE.html; SHA256_MANIFEST.txt; 00_Executive_Summary; 01_Brian_Requirements_and_Closure; ... 12_Remaining_External_Dependencies; ops/validation/dec20_package_verifier.py; ops/validation/dec20_build_requirement_matrix.py",
            commit=candidate_commit,
            tree=candidate_tree,
            test_evidence="Independent ZIP verifier checks manifest, HTML links, JSON/JSONL/CSV/XML parsing, PDF structure, wheel integrity, required files, secret scan, classification index and offline reproduction; package acceptance report JSON included.",
            research_evidence="All reproducible P06/AO/C48/C72/synthetic analyses and fresh 2026-12-20 outputs included with hashes; missing licensed/original inputs documented with boundaries.",
            operational_evidence="Package explicitly separates historical/retrospective/synthetic/genuine production evidence and excludes credentials, connection strings, production key files and unauthorized raw supplier payloads.",
            outstanding_dependencies="External items listed in 12_Remaining_External_Dependencies; missing Dec15 complete handover ZIP/combined patch bytes; P08; C48/C72; AO external inputs; original-time prices/receipts.",
            acceptance_criteria="ZIP extracts cleanly, every SHA-256 verifies, offline links resolve, structured files parse, PDFs open, reproduction succeeds, secret scan passes and Brian can inspect without GitHub.",
            classification="VERIFIED COMPLETE",
            notes="Package completeness acceptance is recorded by the machine-readable ZIP acceptance report; external dependencies remain open and are not marked complete.",
        ),
        r(
            id="DEC15-COMPLETE-HANDOVER",
            requirement="Locate and reconcile the original December 15 complete handover and accompanying implementation ZIP.",
            source_document="15 December 2026 handover communication; 20 December mandate.",
            source_date="2026-12-15 / 2026-12-20",
            implementation_status="Not located in searched authorized local scopes (C:\\Work, Downloads, Desktop, Documents, private recovery kits, transfer archive, evidence packages). No unseen bytes invented.",
            source_files="docs/operations/evidence/dec20_materials_search.json; docs/operations/DEC28_BRIAN_PACKAGE_RECONCILIATION_20261228.md",
            commit=candidate_commit,
            tree=candidate_tree,
            test_evidence="Bounded search script dec20_package_materials_search.py with hash verification checks; no errors.",
            research_evidence="Implementation equivalents already present and hashed (oddspapi/warm-omission/negative evidence, original forecast bridge, A2 diagnostics, coverage research).",
            operational_evidence="No production effect.",
            outstanding_dependencies="Original complete handover ZIP bytes if still intended for reconciliation; otherwise documented equivalents stand.",
            acceptance_criteria="If supplied, verify original hash and reconcile requirements; if unavailable, document search locations/results and verified equivalents without claiming possession.",
            classification="BLOCKED BY MISSING SOURCE EVIDENCE",
            notes="Search is bounded local evidence, not proof of global absence.",
        ),
        r(
            id="DEC15-RESEARCH-INCREMENT",
            requirement="Locate and verify the December 15 research increment and START_HERE.html.",
            source_document="15 December 2026 research increment communication; 20 December mandate.",
            source_date="2026-12-15 / 2026-12-20",
            implementation_status="Located on this workspace: C:\\Work\\_brazzy_increment_15dec\\SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026 (430 declared files, all manifest hashes match; START_HERE.html SHA-256 d7e3ab1a...) and SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026.zip in Downloads (SHA-256 30681e19...). P06 inputs match expected hashes.",
            source_files="ops/validation/dec20_package_materials_search.py; docs/operations/evidence/dec20_materials_search.json; 01_Brian_Requirements_and_Closure/original_materials/",
            commit=candidate_commit,
            tree=candidate_tree,
            test_evidence="Manifest 430/430 verify; P06 roster/issues/grades SHA-256 verified; materials-search check returns zero problems.",
            research_evidence="Original P06 inputs and increment analyses are preserved; the increment's own offline reproduction receipt records five analyses executed successfully.",
            operational_evidence="Read-only file inspection; no package modification.",
            outstanding_dependencies="None for possession/verification; earlier repo search scopes had missed this local copy, now corrected with evidence.",
            acceptance_criteria="Exact bytes located and hashes verified, or missing status recorded accurately.",
            classification="VERIFIED COMPLETE",
            notes="Possession of the research increment/START_HERE is explicitly distinguished from the still-missing complete handover ZIP/combined patch.",
        ),
        r(
            id="DEC15-COMBINED-PATCH",
            requirement="Locate the combined operational repair patch and 02_Implementation_and_Research directory; otherwise verify implementation equivalents.",
            source_document="15 December 2026 handover communication; 20 December mandate.",
            source_date="2026-12-15 / 2026-12-20",
            implementation_status="Combined patch bytes and 02_Implementation_and_Research directory not located; expected patch SHA-256 406868765279f855f690c5f7fd011a4f44c403ea1be90836ac0dcf1df9a3a44c retained. Equivalent/stronger implementations present and hashed (OddsPapi 429/warm omission/negative evidence, original forecast bridge, A2 diagnostics, coverage research).",
            source_files="ops/validation/dec28_brian_package_reconciliation.py; docs/operations/evidence/dec28_brian_package_reconciliation_20261228.json; src/sports_edge_tennis/live/oddspapi.py; src/sports_edge_tennis/live/oddspapi_odds.py; src/sports_edge_tennis/live/batch.py; src/sports_edge_tennis/live/pending_acquisition_review.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="Equivalent source/test hashes in dec28_brian_package_reconciliation_20261228.json; focused warm-omission/negative-evidence tests in CI.",
            research_evidence="No duplicate weaker implementation added; file-level provenance recorded.",
            operational_evidence="No production effect.",
            outstanding_dependencies="Original combined patch bytes and 02_Implementation_and_Research directory if still intended for reconciliation.",
            acceptance_criteria="Original bytes reconciled if supplied; equivalence clearly distinguished from possession.",
            classification="BLOCKED BY MISSING SOURCE EVIDENCE",
            notes="Equivalence is not claimed as possession of original patch bytes.",
        ),
        r(
            id="DEC17-WARM-OMISSION",
            requirement="Fix warm-cache all-board omission / missing or stale price / negative-evidence classification defects and test all achievable acquisition corrections.",
            source_document="17 December 2026 integrated operational/performance requirements; Dec17/28 review.",
            source_date="2026-12-17",
            implementation_status="Typed raw-only omission record, exact bookmaker/response/receipt scoping, cached negative-evidence fail-closed reopening, request/response correlation and duplicate acquisition/budget tests implemented; warm-omission fix verified in focused/full CI.",
            source_files="src/sports_edge_tennis/live/oddspapi_odds.py; src/sports_edge_tennis/live/batch.py; src/sports_edge_tennis/live/pending_acquisition_review.py; src/sports_edge_tennis/live/oddspapi.py; tests/test_dec17_warm_fixture_omission.py; tests/test_cached_price_negative_evidence.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec17_warm_fixture_omission.py; tests/test_cached_price_negative_evidence.py; tests/test_oddspapi_429_contract_20261215.py; tests/test_brian_stale_price_sequence.py; " + common_tests,
            research_evidence="Fresh isolated journey/acquisition rehearsal demonstrates one-sided/suspended/expired/HALT refusals and pending recovery; no retrospective creation of original prices.",
            operational_evidence="No provider traffic; historical snapshot delivered different pre-start/post-start classification only because original roster CSV bytes were absent; reconstructed roster uses original run-time match version and reproduces committed counts.",
            outstanding_dependencies="None for engineering fix; original missing prices/requests remain historical evidence gaps.",
            acceptance_criteria="Corrected code and tests pass; missing evidence is never converted into proven market unavailability; original prices are not fabricated.",
            classification="VERIFIED COMPLETE",
            notes="Correction is engineering-complete; it cannot create historical prices or increase historical qualified volume.",
        ),
        r(
            id="AO-2027-SCOPE-FORMAT",
            requirement="Verify Australian Open 2027 tournament/draw format, qualifying/main-draw separation, schedule/withdrawal/retirement/walkover handling and settlement mapping.",
            source_document="January 2027 readiness requirements; AO 2027 operational readiness review.",
            source_date="2026-12-20 / 2027-01-04 gate",
            implementation_status="Local contract verified: first eligible ATP date 2027-01-04; qualifying window Jan 10-16 BO3 not forecast-enabled; main draw BO5; hard surface; 13 rehearsal scenarios; synthetic draw diff/lifecycle/settlement checks; WTA out of existing ATP/Challenger scope; no universal January penalty.",
            source_files="src/sports_edge_tennis/validation/january_rehearsal.py; ops/validation/dec28_ao_readiness_audit.py; docs/research/DEC28_AO_OPERATIONAL_READINESS_20261228.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_january_rehearsal.py; tests/test_january_scope.py; tests/test_draw_revision_rehearsal.py; tests/test_dec28_ao_readiness.py; tests/test_ao_2027_format_readiness.py; tests/test_grand_slam_bo5_chronology.py; " + common_tests,
            research_evidence="Fresh AO audit output equals committed evidence; 13 scenarios all pass/as expected; one preserved blocker LUCKY_LOSER_REQUIRES_DRAW_DIFF; official 2027 draw verified false/cannot promote.",
            operational_evidence="Synthetic draw diff local only; no provider calls; no fixture invented.",
            outstanding_dependencies="Official 2027 rulebook or documented carry-forward confirmation; actual entry lists/draws/order of play and provider data.",
            acceptance_criteria="Local format/lifecycle/settlement contract passes with synthetic/unknown labels separated from genuine 2027 data.",
            classification="VERIFIED COMPLETE",
            notes="Verified local contract; not evidence of real 2027 draw/entry availability.",
        ),
        r(
            id="AO-2027-EXTERNAL-INPUTS",
            requirement="Acquire official 2027 tournament rulebook/entries/draws/order of play, confirm API-Tennis get_draw entitlement and provider rights, and authorize hosted delivery/supplier budget.",
            source_document="January 2027 readiness requirements; AO 2027 operational readiness external requirements.",
            source_date="2026-12-20 / before 2027-01-04 and Jan 10 gates",
            implementation_status="Not available/authorized: 2027 edition rulebook not located; entries/draws not published/retained; qualifying exact first match unknown; get_draw entitlement unverified without provider call; provider rights and hosted delivery authority not confirmed.",
            source_files="docs/research/evidence/dec28_ao_operational_readiness_20261228.json; docs/research/DEC28_AO_OPERATIONAL_READINESS_20261228.md",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="AO readiness audit checks keep unknowns explicit and fail closed; no fabricated fixtures/rulebook.",
            research_evidence="Outstanding external requirements dictionary included in evidence JSON and package dependency register.",
            operational_evidence="No provider calls/spend; hosted delivery not activated.",
            outstanding_dependencies="Brian/product owner: rulebook/carry-forward decision, provider rights, budgeted single get_draw probe if authorized; official AO/ATP sources: entry lists/draws/order of play; Joel/operator: hosted/private delivery authority.",
            acceptance_criteria="Genuine 2027 inputs and rights acquired before ingest/forecast deadlines; no synthetic fixture promoted as 2027 official data.",
            classification="BLOCKED BY EXTERNAL AUTHORIZATION",
            notes="Cannot be resolved through local engineering access; official information is not yet published/available.",
        ),
        r(
            id="AO-2027-OPERATING-PLAN",
            requirement="Prepare complete January operating plan covering ingestion, draw changes, player identity, bookmaker acquisition, cutoffs, Model Picks, delivery, settlement, reporting, monitoring, incident response, restart/rollback, supplier budget and prospective monitoring.",
            source_document="January 2027 readiness requirements; Dec22/28 AO and operational documentation.",
            source_date="2026-12-20",
            implementation_status="Operating plan and readiness checklist prepared from verified local components and explicit external gates; private delivery/hosted restart/rollback remain subject to C72/C48 authority; prospective protocol boundary 2027-01-04 remains unactivated.",
            source_files="docs/research/AO_2027_JANUARY_READINESS_ACCEPTANCE_20261125.md; docs/operations/DEC28_C48_PRIVATE_CYCLE_READINESS_20261228.md; docs/operations/DEC28_C72_HOSTED_ACCEPTANCE_PREFLIGHT_20261228.md; docs/research/evidence/dec28_manager_prospective_protocol_20261228.json; 08_Australian_Open_Readiness/January_2027_Operating_Plan.html",
            commit=candidate_commit,
            tree=candidate_tree,
            test_evidence="tests/test_january_rehearsal.py; tests/test_dec28_c48_preflight.py; tests/test_dec28_c72_hosted_acceptance.py; tests/test_dec28_manager_acceptance.py; tests/test_dec20_final_reassessment.py; " + common_tests,
            research_evidence="Prospective protocol status PREPARED_NOT_ACTIVATED, boundary 2027-01-04T00:00:00Z, evaluation 2027-02-01, settlement grace 7 days; no activation. Final reassessment verified all required plan topics and explicit genuine-vs-synthetic gates in the packaged January operating plan.",
            operational_evidence="Package contains operating plan, acceptance procedures, runbooks and dependency register; no production activation.",
            outstanding_dependencies="External approvals/inputs listed in 12_Remaining_External_Dependencies; operator window and independent parties. Actual January execution remains blocked externally, not the plan deliverable.",
            acceptance_criteria="Plan covers all January stages with fail-closed gates and clear separation of genuine 2027 data vs synthetic rehearsal.",
            classification="VERIFIED COMPLETE",
            notes="Local operating-plan deliverable verified complete; actual January launch remains BLOCKED BY EXTERNAL AUTHORIZATION under AO-2027-EXTERNAL-INPUTS/C48/C72.",
        ),
        r(
            id="JAN-4-PROSPECTIVE-PROTOCOL",
            requirement="Prepare and preserve an unactivated version-bound prospective performance protocol with 2027-01-04 boundary.",
            source_document="17-18 December performance requirements; Dec28 Manager protocol.",
            source_date="2026-12-20 / 2027-01-04",
            implementation_status="Protocol prepared with manifest/protocol hashes, frozen candidate, 28-day window + 7-day settlement grace, no refit/floor change, independent validation not claimed; activated=false and activation_eligible=false.",
            source_files="src/sports_edge_tennis/validation/manager_prospective_protocol.py; docs/research/evidence/dec28_manager_prospective_protocol_20261228.json; docs/research/evidence/dec28_manager_frozen_manifest_20261228.json; ops/validation/dec28_manager_scientific_acceptance.py",
            commit=impl,
            tree="b7f303300b96628d38c4bd553a8ba34f6d2451db",
            test_evidence="tests/test_dec28_manager_acceptance.py; tests/test_dec20_final_reassessment.py; " + common_tests,
            research_evidence="Manifest SHA-256 667c4edd...; protocol SHA-256 09376b91...; status PREPARED_NOT_ACTIVATED; external attestation null; population rules first-issued only, retain abstentions/missing in denominator. Final reassessment confirms hashes, unactivated status and 2027-01-04 boundary.",
            operational_evidence="No prospective observations, no activation, no publication change.",
            outstanding_dependencies="Written owner approval and independent external timestamp/attestation before boundary; authorized original-forecast capture and price/operational path remain required for activation but are not claimed as protocol preparation.",
            acceptance_criteria="Protocol remains unactivated unless specifically authorized and externally attested before boundary.",
            classification="VERIFIED COMPLETE",
            notes="Preparation/preservation verified complete; protocol is explicitly unactivated and no prospective validation is claimed.",
        ),
        r(
            id="PRODUCTION-HALT",
            requirement="Preserve production HALT, do not deploy, migrate, restart, publish, spend on suppliers, rotate credentials or activate studies without specific authorization.",
            source_document="20 December 2026 execution mandate; prior accepted release boundaries.",
            source_date="2026-12-20",
            implementation_status="Fresh read-only observation at 2026-12-20T13:20:45.918770Z (re-verified before final package): production revision ff810f04, HALT 1 / ENABLE 0, 610 published decisions, max published_at 2026-12-01T16:02:09.540899Z, 69 public tables, latest finalized run 3588, all five forward tables 0. Dashboard is SUCCESS/RUNNING on ff810f04; the hourly cron runner's latest deployment d800deb6 is CRASHED after failing closed exit 2 due API-Tennis malformed response envelope (38 failed hourly attempts/114 slates since last success) — a provider-contract incident, not a HALT breach. No production mutation, restart, migration, publication or supplier call occurred.",
            source_files="07_Operational_Acceptance/production_halt_readonly_20261220.json; docs/operations/DEC20_RUNNER_INCIDENT_ROOT_CAUSE_AND_REMEDIATION_20261220.md; docs/operations/evidence/dec20_runner_incident_evidence_20261220.json; docs/operations/evidence/dec18_live_production_readonly_20261217.json",
            commit=candidate_commit,
            tree=candidate_tree,
            test_evidence="Read-only psycopg transaction with explicit read-only session; aggregate SELECTs only; credential values not printed or stored; Railway deployment metadata selected fields only; runner incident logs sanitized and secret-scanned.",
            research_evidence="Preserved HALT baseline, zero forward rows and 610 published decisions confirm no publication mutation during the runner outage; incident evidence demonstrates fail-closed exit 2 and no fabricated fixtures/predictions.",
            operational_evidence="PR #459, immutable 9abac65f and accepted predecessors preserved untouched; no supplier traffic/spend; no study activation; runner remediation prepared but not executed without written authority.",
            outstanding_dependencies="Any future production action (including runner deployment or supplier/account check) requires separate specific written authority.",
            acceptance_criteria="Fresh verification confirms HALT/publication parity and no unauthorized mutation.",
            classification="VERIFIED COMPLETE",
            notes="HALT preservation verified; runner health failure and remediation boundary are documented separately in the runner incident report and not concealed.",
        ),
    ]
    changes = {
        "P09": "Closed VERIFIED COMPLETE for the private local/synthetic AO rehearsal: fresh private journey, automatic acquisition and 13 AO scenarios cover draw/format, pricing, timing, retry, settlement and refusal controls. Genuine external hosted/private delivery remains separately BLOCKED under C48/C72/AO external rows.",
        "AO-2027-OPERATING-PLAN": "Closed VERIFIED COMPLETE as an engineering deliverable: automated final reassessment confirms the operating plan covers every required January stage with fail-closed gates and explicit synthetic-vs-genuine separation. Actual Jan-2027 execution remains blocked under AO-2027-EXTERNAL-INPUTS/C48/C72.",
        "JAN-4-PROSPECTIVE-PROTOCOL": "Closed VERIFIED COMPLETE for preparation/preservation: protocol is version-bound, hashed, unactivated and independently verified. Owner approval/external timestamp remains an external dependency only for activation, which is not claimed.",
    }
    for row in result:
        rid = row["id"]
        previous = PREVIOUS_CLASSIFICATION[rid]
        row["previous_classification"] = previous
        if rid in changes:
            row["change_reason"] = changes[rid]
        elif previous == row["classification"]:
            row["change_reason"] = "Reassessed on 2026-12-20 final remediation; classification unchanged."
        else:
            row["change_reason"] = "Classification reassessed."
    return result


def _html(report: dict[str, Any]) -> str:
    rows_html = []
    for item in report["rows"]:
        rows_html.append(
            "<tr>"
            + "".join(f"<td>{html.escape(str(item.get(col, '')))}</td>" for col in FIELDS)
            + "</tr>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Brazzy365 Requirements Traceability Matrix — 20 December 2026</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#172b3a}}table{{border-collapse:collapse;width:100%;font-size:12px}}th,td{{border:1px solid #cbd5df;padding:6px;vertical-align:top}}th{{background:#e8eff3;position:sticky;top:0}}tr:nth-child(even){{background:#f7fafc}}h1{{color:#123d53}}code{{font-family:Consolas,monospace}}</style>
</head><body><h1>Brian Requirements Traceability Matrix — 20 December 2026</h1>
<p>Schema <code>{SCHEMA}</code>. Candidate <code>{report['candidate_commit']}</code> / tree <code>{report['candidate_tree']}</code>. Classification labels distinguish verified engineering/historical evidence from external or missing-source dependencies.</p>
<table><thead><tr>{''.join(f'<th>{html.escape(col)}</th>' for col in FIELDS)}</tr></thead><tbody>{''.join(rows_html)}</tbody></table></body></html>"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-commit", required=True)
    parser.add_argument("--candidate-tree", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    register = {"schema": SCHEMA,
                "created_at_utc": "2026-12-20T00:00:00Z",
                "candidate_commit": args.candidate_commit,
                "candidate_tree": args.candidate_tree,
                "source_note": "Original tracker/guide/package sources are retained separately; the user mandate and prior review documents are the available record where raw emails were not present locally.",
                "rows": rows(args.candidate_commit, args.candidate_tree)}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "Requirements_Traceability_Matrix.json").write_text(
        json.dumps(register, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8", newline="\n")
    with (args.out_dir / "Requirements_Traceability_Matrix.csv").open(
            "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(register["rows"])
    (args.out_dir / "Requirements_Traceability_Matrix.html").write_text(
        _html(register), encoding="utf-8", newline="\n")

    before_counts: dict[str, int] = {}
    after_counts: dict[str, int] = {}
    for row in register["rows"]:
        before_counts[row["previous_classification"]] = before_counts.get(row["previous_classification"], 0) + 1
        after_counts[row["classification"]] = after_counts.get(row["classification"], 0) + 1
    ba_fields = ["id", "requirement", "previous_classification", "classification", "changed", "change_reason", "outstanding_dependencies"]
    ba_rows = [{
        "id": row["id"], "requirement": row["requirement"],
        "previous_classification": row["previous_classification"],
        "classification": row["classification"],
        "changed": row["previous_classification"] != row["classification"],
        "change_reason": row["change_reason"],
        "outstanding_dependencies": row["outstanding_dependencies"],
    } for row in register["rows"]]
    ba = {
        "schema": "DEC20_REQUIREMENTS_BEFORE_AFTER_CLOSURE_V1",
        "candidate_commit": args.candidate_commit, "candidate_tree": args.candidate_tree,
        "previous_counts": before_counts, "current_counts": after_counts,
        "closed_during_final_remediation": [r["id"] for r in ba_rows if r["changed"]],
        "rows": ba_rows,
    }
    (args.out_dir / "Requirements_Closure_Before_After_20261220.json").write_text(
        json.dumps(ba, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    with (args.out_dir / "Requirements_Closure_Before_After_20261220.csv").open(
            "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=ba_fields)
        writer.writeheader()
        writer.writerows(ba_rows)
    ba_html = (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<title>Requirements closure before and after final reassessment</title>"
        "<style>body{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#172b3a}"
        "table{border-collapse:collapse;width:100%;font-size:12px}th,td{border:1px solid #cbd5df;padding:6px;vertical-align:top}"
        "th{background:#e8eff3}</style></head><body>"
        "<h1>Requirements closure — before and after final reassessment (20 December 2026)</h1>"
        f"<p>Candidate <code>{html.escape(args.candidate_commit)}</code> / tree <code>{html.escape(args.candidate_tree)}</code>.</p>"
        f"<p><strong>Before (baseline ddb36494):</strong> {html.escape(json.dumps(before_counts, ensure_ascii=False))}</p>"
        f"<p><strong>After final reassessment:</strong> {html.escape(json.dumps(after_counts, ensure_ascii=False))}</p>"
        f"<p><strong>Closed during final remediation:</strong> {html.escape(', '.join(ba['closed_during_final_remediation']))}</p>"
        "<table><thead><tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in ba_fields)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join(f"<td>{html.escape(str(row.get(c, '')))}</td>" for c in ba_fields) + "</tr>" for row in ba_rows)
        + "</tbody></table></body></html>")
    (args.out_dir / "Requirements_Closure_Before_After_20261220.html").write_text(
        ba_html, encoding="utf-8", newline="\n")
    print(json.dumps({"rows": len(register["rows"]),
                      "previous_counts": before_counts,
                      "current_counts": after_counts,
                      "closed_during_final_remediation": ba["closed_during_final_remediation"],
                      "classifications": sorted({r["classification"] for r in register["rows"]})},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
