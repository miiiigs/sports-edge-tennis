# December 22 performance, availability, operational closure and final handoff

**Status:** successor review candidate on branch
`review/dec22-performance-operational-closure`, based on immutable accepted
predecessor `839911253edbfbe26e6f2bdcdb5166dc0ae64927`. Production remains
`ff810f04d725fe7c98ddf246c6e847ad29778d84` under **HALT**. No production
deployment, migration, restart, publication, supplier traffic, spend,
credential change, policy promotion, study activation or backup mutation was
performed. Immutable `9abac65f5b4ba319b9aaccc69cf7b3f474b99e8f` and PR #459
head `41ab593688671f4dab11b149f85a6a98631f24b8` are preserved and were not
modified or merged.

Retained production read-only verification (2026-12-17, before this candidate):
`docs/operations/evidence/dec18_live_production_readonly_20261217.json` — HALT
1 / ENABLE 0, 610 published decisions unchanged, latest finalized run 3544, 69
public tables, no `odds_two_sided_required` column, runner/dashboard still on
`ff810f04...`, all five forward evidence tables empty. No fresh hosted readback
or production mutation was performed in this increment.

## 1. What this successor adds

| Area | Added in this successor | Evidence |
|---|---|---|
| Manager research candidate | Frozen parity-invariant evidence-weighted model fitted only on earlier P06 block; full before/after, CV, calibration, uncertainty, membership, stability, target check | `docs/research/DEC22_INTEGRATED_PERFORMANCE_AND_AVAILABILITY_REVIEW_20261222.md`; `docs/research/evidence/dec22_manager_research_candidate_20261222.json`; `src/sports_edge_tennis/validation/manager_research_candidate.py`; `ops/validation/dec22_manager_research_candidate.py` |
| Agent 2 availability | Retrospective P06 point-in-time reconstruction with explicit mismatch accounting; surface-unknown and conservative sparse-history research variants; original predictions never lost; no production gate change | `docs/research/evidence/dec22_a2_research_availability_20261222.json`; `src/sports_edge_tennis/validation/agent2_research_availability.py`; `ops/validation/dec22_a2_research.py` |
| Agent 3 contribution | Soft common-opponent network with PIT visibility, recency/Kish/shrinkage gates, earlier-block calibration and Manager/candidate incremental measurement; negative Manager contribution preserved | `docs/research/evidence/dec22_a3_research_soft_network_20261222.json`; `src/sports_edge_tennis/validation/agent3_research_soft_network.py`; `ops/validation/dec22_a3_research.py` |
| Evidence recovery | Bounded search for missing December 15 Brian packages/patch, P06 package inventory, archive member scan and snapshot Agent 2 evidence-run check | `docs/operations/evidence/dec22_missing_evidence_reconciliation_20261222.json`; `docs/operations/DEC22_MISSING_EVIDENCE_RECONCILIATION_20261222.md`; `ops/validation/dec22_missing_evidence_reconciliation.py` |
| Operational conversion | Raw-to-fixture linkage audit; exact pre-start vs post-start parsing classification; enriched operational ledger avoiding false market-unavailability claims | `docs/research/evidence/dec22_operational_conversion_audit_20261222.json`; `docs/research/evidence/dec22_fixture_conversion_ledger_product_enriched_20261222.json`; `ops/validation/dec22_operational_conversion_audit.py`; `ops/validation/dec18_fixture_conversion_ledger.py` |
| Forward/C72/AO readiness | Consolidated activation gates, hosted/rollback/custody/AO checklists | `docs/operations/DEC22_FORWARD_TESTING_AND_C72_AO_READINESS_20261222.md` |
| Tests and CI | Synthetic regression tests for every new module/script; exact-candidate CI workflow | `tests/test_dec22_*.py`; `.github/workflows/dec22-performance-operational-closure-review.yml` |

All new predictive research is explicitly labelled previously inspected
historical or retrospective reconstruction, not independent validation or
prospective evidence.

## 2. A-K closure and handoff matrix

### A. Integrated Manager performance

Frozen candidate `MANAGER_RESEARCH_EVIDENCE_WEIGHTED_V1` uses
`[logit_a1, a2_active*(logit_a2-logit_a1)]`, coefficients
`(0.7859524435561616, 0.3828800022542088)`, floor `0.636272`, ridge `L2=1.0`,
earlier-only fit verified by refit, six-decimal quantization.

- All 675 eligible / 624 completed: **275 selected (40.74% coverage), 257
  graded, 193 correct, 75.10% accuracy**, Wilson 95% 0.695-0.800, Brier
  0.18718, log loss 0.56069.
- Earlier 478/448: 194 selected (40.59%), 184 graded, 138 correct (75.00%).
- Later 197/176: 81 selected (41.12%), 73 graded, 55 correct (**75.34%**).
- Actual production Manager v1 remains 138 selected (20.44%), 128 graded, 82
  correct (64.06%). Fixed A1 remains 294/43.56%/73.09%; raw fallback
  311/46.07%/73.45%.
- Probability quality on all 624 completed: candidate Brier 0.22271 / log loss
  0.63580 vs raw fallback 0.22333 / 0.63773; candidate later-block Brier
  0.21735 / log loss 0.62478 vs A1 0.22011 / 0.63684.
- Four chronological blocks: selection 69/71/70/65, accuracy
  75.38%/75.00%/73.13%/77.19%; coverage range 3.55 pts, accuracy range 4.06
  pts. Membership and spread/floor context in the research review.
- **Status: historical target met on this previously inspected population; no
  promotion, no independent validation, no live/commercial claim.** Production
  Manager policy unchanged.

### B. Agent 2 availability

- Retrospective reconstruction from 133,889 retained snapshot history rows
  reproduced original P06 A2 status/reason on 680/681 (one mismatch); 354/525
  predicted rows matched stored confidence within `1e-6` (median difference 0,
  max 0.08485). Original P06 request bytes are absent; this is not genuine
  original-time recovery.
- Original P06 A2: 521/675 issued (77.19%), 484 graded, 292 correct (60.33%),
  Brier 0.23580 / log loss 0.66164; 154 eligible abstentions.
- Research variants recovered 19 (unknown-surface overall fallback), 58 (sparse
  `m1_s50_r50`), or 80 (combined) fixtures beyond original abstentions, with
  recovered completed accuracy 62.5% / 61.8% / 62.2%; on the same fixtures A1
  accuracy was 56.25% / 72.73% / 67.57%. Remaining A2 abstentions 74-135.
- Manager v1 added 1/1, 5/8 or 6/8 correct/graded selections. Manager research
  candidate moved from 275/75.10% to 270/75.10%, 275/75.78%, or 268/76.00%
  depending on variant; other sparse variants reached 274-277 selected with
  75.78-76.17%.
- **Status: availability increased in retrospective research; no production
  gate/threshold relaxation; price-qualified conversion increment `null`
  (unmeasurable, not zero).**

### C. Agent 3 contribution

- Production A3 abstained on every P06 fixture (681 roster reason rows: 613
  insufficient matchup support, 65 unknown surface, 3 weak signal).
- Soft common-opponent variants issued 70-99 of 675 (10.4-14.7%) at
  70.77-75.00% accuracy; equal blend Brier delta +0.000236 (worse), -0.000091
  (negligible) or +0.003103 (worse). Manager v1 added 0-1 selections.
- Earlier-block calibration improved A3's own issued-subset probability quality
  (Brier 0.189-0.210 vs A1 0.204-0.214; blend deltas -0.006 to -0.013) but
  degraded the Manager research candidate from 275/75.10% to 264-268 /
  73.98-74.49%.
- **Status: no defensible Manager/candidate incremental contribution
  demonstrated; negative finding preserved; production A3 unchanged; unsupported
  pairs remain abstained.**

### D. Missing-evidence recovery and reconciliation

- Bounded local supplied-material search: December 15 companion ZIPs,
  `START_HERE.html`, `02_Implementation_and_Research`, and combined operational
  repair patch bytes remain **missing**. No unseen content invented.
- Both P06 graph-replay exports contain only `roster.jsonl`, `issues.jsonl`,
  `grades.jsonl` and graph summaries; no request/price/payload files.
- Retained snapshot `private_agent2_input_evidence` has 346 rows from runs
  3355-3400 only; P06 runs 1810-2421 (124 distinct) have 0 rows there.
- `simple_overall_elo.json` is an aggregate on a separate prior 656/618
  population, not P06 per-fixture rating pairs. Original-time executable P06
  price pairs remain zero; independent forward receipts remain unavailable.
- **Status: reconciled and preserved as unavailable; no substitution or
  fabrication.**

### E. Operational conversion and ledger

- 67-fixture roster reconciled without row loss: 20 fixtures / 632 raw rows /
  1,260 normalized snapshot rows; 47 fixtures without raw response are
  `REQUEST_LEDGER_NOT_FIXTURE_LINKABLE`, not market unavailability; 4 are
  manager-ever-selected attempt-not-proven, 43 never selected.
- Zero pre-start parsing/mapping defects; one fixture has 2 unmatched raw rows
  received only post-start (inadmissible). December 1 day-level request ledger:
  86 attempts (85 SUCCESS/200, 1 FAILURE/404 HTTP_404).
- Enriched waterline: 10 first-issue Manager selections (11 ever), 20 open
  two-sided sharp snapshots, 1 price-qualified `BET`, 1 published fixture (7
  evaluations, settled canonical LOST), 67 delivery-receipt-unavailable (not
  zero delivery), 1 settlement. First unsupported stage: Manager selection 56,
  price qualification 6, bookmaker acquisition 4, delivery receipt 1.
- **Status: conversion accounting and evidence labels improved; private
  fixture-level enrichment retained outside repo; all consistency checks
  pass.**

### F. Commercial performance and boundary

- **Status: `UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES`.** Zero
  original-time executable two-sided offered/sharp price pairs across P06
  arms. ROI, units, drawdown, streaks, odds distribution, delivered fills and
  independent receipts remain `null`/unavailable, not zero and not inferred.
- One operational published fixture is retained history, but no individual
  delivery receipt or independent receipt makes it commercial proof. Model
  Picks remain unavailable for the historical populations.

### G. Forward testing and C48 preparation

- Prepared activation gates, deterministic fixture rule, request ceiling
  (4-6, no new spend), HALT decision requirement, original-forecast ordering,
  independent receipt requirement, stop conditions and evidence checklist in
  `DEC22_FORWARD_TESTING_AND_C72_AO_READINESS_20261222.md`.
- Existing preissue planner, raw-first storage, two-sided lifecycle,
  delayed-receipt recovery, publication gate, delivery and settlement
  idempotency remain locally verified; candidate CI re-runs relevant suites.
- **Status: prepared, not activated. HALT active; forward tables 0 rows;
  28-day prospective protocols remain unactivated (0 observations); C48 open
  blocked on written fixture/supplier authority and independent receipt.**

### H. Australian Open, C72 and backup-custody readiness

- AO 2027 main draw 17-31 Jan 2027, HARD BO5 `BO5_DECIDER_TB10_AT_6_6`;
  qualifying separate BO3 window 10-16 Jan; first eligible event 4 Jan 2027.
- Local isolated acceptance executed genuine Manager consensus → exactly one
  publication and exactly-once settlement; genuine abstention → zero decisions,
  zero publications, trigger-refused synthetic BET; HALT rollback of would-publish
  decision; private dashboard/delivery/settlement parity. Suites cover AO format,
  BO5, draw revision, January rehearsal, reschedule, settlement, publication and
  HALT.
- C72 local evidence: schema restore equality (69 tables, 48 sequences, HALT and
  610 publications equal), zero-DDL startup, isolated migrations 0001-0032 and
  rollback/re-upgrade, restricted-role sentinels. Hosted start/restart/rollback
  remains blocked on operator authority/window and exact candidate binding.
- Backup custody remains external: independent producer, separate key,
  second-party restore to isolated PostgreSQL 18, signed digest/operator
  receipt; same-project Railway snapshot is not independent custody.
- **Status: local/synthetic AO and C72 contract acceptance complete; hosted,
  independent custody, 2027 rulebook/draws, provider entitlement and live
  January forward evidence blocked. No January fixture/forecast/ROI claimed.**

### I. Release acceptance and CI

- New branch `review/dec22-performance-operational-closure` starts from
  `8399112`; predecessor branch `review/dec18-integrated-acceptance` remains
  untouched.
- New synthetic tests cover feature/parity/frozen-floor/ridge behavior,
  A2 fallback gates/unknown-surface/sparse/no-mutation, A3 PIT/cross-surface/
  calibration/symmetry, operational audit classification/enrichment, and
  missing-evidence scan/guard.
- `.github/workflows/dec22-performance-operational-closure-review.yml` reruns
  on the exact pushed head: offline research regressions, complete PostgreSQL
  full suite, isolated SCRAM credential rehearsal, dashboard/Chromium routes,
  exact wheel build/install/under-constraint `pip check`/installed-artifact
  tests. Exact commit/tree, CI run/job links, test counts and wheel SHA-256 are
  reported in the final handoff after push; no production deploy occurs.
- **Status: local focused tests pass; exact-candidate remote CI/receipt pending
  at document commit time; no production release authorized.**

### J. Commitments and roadmap closure matrix

Authoritative IDs retained from the 13 December Brian tracker; no duplicate
tracker entries created.

| ID | Requirement (short) | Status | Evidence / remaining dependency |
|---|---|---|---|
| P01 / P05 | Original occurrence trace, classification, recoveries and timely two-sided price | **PARTIAL - BLOCKED EXTERNAL** | 60 original occurrences/23 mapped chronology retained; 551 attempts/495 success/51 failed/5 reserved reconciled; new enriched operational ledger; original receipts/input membership/executable price pairs and supplier entitlement remain external |
| P02 | A1 identity repair and matched A1 comparison | **COMPLETED HISTORICAL RESEARCH; P06 CODED-CUTOFF UNAVAILABLE** | Accepted identity controls; corrected-A1 snapshot has 0 identical P06 original `as_of`; not substituted; prior 656/599 aggregate retained separately |
| P03 | A2 source integrity / opponent strength / recovery | **COMPLETED ENGINEERING; RETROSPECTIVE AVAILABILITY RESEARCH; ORIGINAL-BYTE RECOVERY UNMEASURABLE** | Migration 0030 source authority, real PG tests and 4,565 production Manager decisions unchanged; new retrospective variants recover 19-80 fixtures with explicit mismatch labels; P06 request bytes absent; no production gate change |
| P04 | Manager C and A1/A2 attribution | **COMPLETED HISTORICAL COMPARISON; NEW FROZEN RESEARCH CANDIDATE; NO PROMOTION** | Prior 656/599 Manager C corrected 70.47%, Brier .19893; new P06 early-only frozen candidate 275 selected/40.74%/75.10% (later 75.34%) vs actual Manager 64.06%/20.44%, fixed A1 73.09%, fallback 73.45%; no independent validation |
| P06 | Fixed-roster A3 with/without | **COMPLETED P06 ZERO; SOFT-NETWORK INCREMENTAL CONTRIBUTION NOT DEMONSTRATED** | A3 abstained 681/681; soft variants issued 70-99 with 70.8-75% accuracy but no Manager improvement; calibrated blend degrades candidate; superseded 361 comparison not reused |
| P07 | Existing hybrid/model comparison | **COMPLETED AVAILABLE COMPARATORS; LIMITS RECORDED** | Dec18 complete comparison retained; P06 corrected A1/Elo/bookmaker identical-cutoff unavailable reasons reconfirmed; Model Picks null |
| P08 | 300 comparable settled competitor fixtures/tips | **OPEN / BLOCKED EXTERNAL** | 0/300; no competitor tip ledger or pre-outcome roster; not fabricated |
| P09 | Private AO draw/format/pricing/timing/settlement/retry/channel rehearsal | **PARTIAL - LOCAL/SYNTHETIC COMPLETE; HOSTED/FORWARD BLOCKED** | Isolated acceptance and private journey verified; 2027 rulebook/entry lists/draws/get_draw entitlement/hosted delivery need external action; readiness doc updated |
| P10 | Integrated release/independent evidence/security/rollback/HALT/forward-priced results | **PARTIAL - LOCAL CANDIDATE VERIFIED IN CI; HOSTED/FORWARD BLOCKED** | Exact candidate branch/CI/wheel acceptance; independent off-host custody, hosted authority, supplier traffic/forward prices remain external |
| C24 | Original bounded 30-pilot + 6-boundary reconciliation and raw receipts | **PARTIAL / OPEN** | Pilot30/BoundaryCases bound; 5/30 stored prices; authoritative pilot roster/raw provider payloads/item receipts missing |
| C48 | New eligible forward fixture, original forecast, timely price, independently retrieved receipt | **OPEN / BLOCKED** | HALT active; zero forward originals; requires written fixture/supplier authority and independent receipt; activation gates documented |
| C72 | Equivalent schema, zero-DDL startup, HALT rollback of synthetic would-publish decision | **PARTIAL - LOCAL VERIFIED; HOSTED BLOCKED** | 69-table/48-sequence restore equality, zero-DDL startup, local HALT rollback, isolated migrations verified; hosted window/restart/rollback needs deployment authority |
| C7 | Seven-day service accounting (168 hours), missing slots, independent retrieval | **PARTIAL - ACCOUNTING COMPLETE; OPERATOR REVIEW OPEN** | 168/168 ingest active, 165/168 prediction active (3 missing hours), Railway witness 168/168; operator disposition open |
| Dec 15 implementation handover | Integrate/assess Brian Dec15 increment | **PARTIAL - COMPANION ZIP/PATCH MISSING; EQUIVALENT WORK RETAINED** | New bounded search reconfirms missing package items; no unseen content invented; equivalent/stronger accepted corrections remain |
| Dec 17/18 milestones | Acceptance, PG, replay, artifact, SCRAM, warm-cache, price suppression, ledgers | **PRIOR VERIFIED; DEC22 CANDIDATE RE-RUNS EXACT ACCEPTANCE** | Prior Dec18 CI `50030653770` green (4072 passed, 1 skipped, 4 subtests; SCRAM 4/4; dashboard 38; offline 51); Dec22 CI receipts in final handoff |

### K. Remaining external inputs and final handoff

**Joel/operator:** hosted C72 window and exact candidate/service/migration
authority; independent off-host backup custodian and second-party restore; two
named operators and window for credential rotation; C7 accounting disposition;
C24 bounded pilot roster/raw receipts; confirmation of any credential/secret
handling. **Brian/product owner:** C48 one-fixture supplier authorization and
request ceiling; dated HALT decision for any publication step; P08 competitor
evidence or disposition; missing December 15 companion ZIP/`START_HERE.html`/
`02_Implementation_and_Research`/combined patch bytes if intended; AO 2027
rulebook carry-forward decision; provider rights and `get_draw` probe decision;
any decision to promote a research policy through normal acceptance (none
promoted here). **Independent third parties:** separate backup custodian/restorer,
RFC3161/proofing archive receipt, independent forward receipt. **Not validated:**
independent/untouched P06-like validation, prospective forward evidence,
commercial ROI, hosted deployment/restart/rollback, independent custody,
2027 draws/rulebook/entitlement, P08.

## 3. Exact boundaries and non-claims

- No production database write, migration, deployment, restart, publication,
  supplier call, spend, credential retrieval/rotation, policy activation or
  study activation occurred.
- Manager research candidate is historical and previously inspected; A2/A3
  results are retrospective reconstruction; none is original issued evidence or
  production behavior.
- No raw player names, provider payloads, credentials or fixture-level private
  rows are committed; only aggregate counts/hashes and fixture-level
  enrichment/private CSV paths outside the repository.
- Local snapshot PostgreSQL is read-only loopback; no remote database was
  modified.

## 4. Draft client message to Brian

> Brian - the December 22 successor work is complete on
> `review/dec22-performance-operational-closure` (based on accepted
> `8399112`), with production still `ff810f0` under HALT and PR #459 untouched.
>
> Manager: we fitted and froze a research-only parity-invariant model on the
> earlier historical block only (coefficients re-fit verified; floor
> 0.636272), then evaluated the later block separately. On the 675 eligible /
> 624 completed P06 fixtures it selects 275 (40.74% coverage) with 257 graded
> and 193 correct (75.10%), later block 55/73 (75.34% at 41.12%); actual
> production Manager remains 82/128 (64.06% at 20.44%). It also improves Brier
> and log loss on the 624 identical completed fixtures, with four-block
> coverage/accuracy stability and explicit membership attribution. This is
> previously inspected historical research, not independent validation, and we
> did not promote it.
>
> A2: because original P06 request bytes are missing, we built a clearly
> labelled retrospective reconstruction (680/681 status/reason match; 354/525
> exact confidence matches) and tested surface-unknown and conservative sparse
> history fallbacks. They recover 19, 58 or 80 P06 fixtures with 60-62%
> recovered A2 accuracy; Manager candidate accuracy moves to 75.8-76.2% with
> slight selection trade-offs. No production A2 threshold was relaxed and no
> original-time recovery or price-qualified conversion is claimed. A3: soft
> common-opponent variants issue on 70-99 fixtures (70.8-75% accuracy) and show
> a modest calibrated probability signal on their issued subset, but adding
> them to the Manager candidate reduces accuracy (74.0-74.5%) and Manager v1
> adds at most one selection. We retain that negative contribution finding and
> leave A3 unchanged.
>
> We also completed the operational conversion audit: 20/67 fixtures have
> retained raw odds rows (632 raw -> 1,260 normalized; zero pre-start
> parsing/mapping defects; one fixture has two post-start unmatched rows only),
> 47/67 lack fixture-linkable raw responses and are labelled not-proof rather
> than market unavailability; enriched ledger keeps 1 price-qualified
> published historical fixture and 1 settlement, while delivery receipts remain
> unavailable (not zero). Commercial ROI remains unavailable because no
> original-time executable two-sided prices exist. Bounded search reconfirmed
> that the December 15 companion ZIPs, START_HERE.html,
> 02_Implementation_and_Research and combined patch bytes are still missing;
> the P06 exports contain only roster/issues/grades and
> private_agent2_input_evidence covers runs 3355-3400 only, not P06.
>
> Forward/C72/AO readiness is consolidated with unchecked activation gates:
> production HALT, zero forward rows, and no supplier traffic; AO local/synthetic
> acceptance is complete (real Manager consensus/abstention, HALT rollback,
> dashboard/delivery/settlement parity) while hosted deployment, independent
> backup custody, 2027 rulebook/draws, provider entitlement and C48/P08 remain
> external. Exact candidate CI/wheel acceptance is being run on the pushed
> head. No production action is requested until you/Joel approve the specific
> gates listed in the handoff.
