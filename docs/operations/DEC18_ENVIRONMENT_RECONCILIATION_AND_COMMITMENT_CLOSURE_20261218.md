# December 18 environment reconciliation, Brian package review and commitment closure

**Status:** execution evidence for the December 17-18 workstream. No production
deployment, migration, publication, supplier traffic, spend, credential change,
policy promotion or prospective study activation. Production remains
`ff810f04d725fe7c98ddf246c6e847ad29778d84` under HALT.

## 1. Reconciled source, remote and production state

### 1.1 Git revisions and branches

| Item | Exact value |
|---|---|
| Immutable accepted successor | `9abac65f5b4ba319b9aaccc69cf7b3f474b99e8f` |
| Accepted integrated recovery candidate (PR #459 head) | `41ab593688671f4dab11b149f85a6a98631f24b8` |
| Dec17 hardening base/head before this continuation | `41ab5936...` -> `e79d12df34bfcae460012a202d737a5d2c204601` on `origin/review/dec16-release-boundary-reconciliation` |
| Dec17 hardening commits | `f1e5b12` scorecard, `9fc591f` CI, `847294d` docs, `988719c` warm-cache omission, `366c2ce` price crosswalk, `2d78d81` wheel, `b07a60a` SCRAM, `e79d12d` SCRAM receipt |
| This continuation branch | `review/dec18-integrated-acceptance`, based on `e79d12d` |
| Local unpushed reconciliation branch | `integration/dec15-execution` at `d0c92fabac208a8e50eb797d766c11f672d42f94` (local Dec15 checkpoint/product account/A2 recovery/bridge assessment; diverged at `5e57133`, **not** on the accepted successor family and not merged blindly) |
| Production runner + dashboard | `ff810f04d725fe7c98ddf246c6e847ad29778d84` |
| Migration manifest in this candidate | `0001`-`0032` (`0033` exists only on the local unpushed branch and is not applied or accepted here) |

`9abac65f...` is an ancestor of `e79d12d`; PR #459 retains head `41ab5936...`
and was not modified. Remote PR heads verified read-only:

| PR | State/draft | Head branch / commit | URL |
|---|---|---|---|
| #459 | OPEN, draft | `integration/dec14-accepted-10ba5006` / `41ab593688671f4dab11b149f85a6a98631f24b8` | https://github.com/miiiigs/sports-edge-tennis/pull/459 |
| #458 | OPEN, draft | `release/dec11-integrated-candidate` / `ff810f04d725fe7c98ddf246c6e847ad29778d84` | https://github.com/miiiigs/sports-edge-tennis/pull/458 |
| #447 | OPEN, draft | `review/dec04-acquisition-book-evidence-reader` / `2b86c1df1428dd9c078bb9df0c3100455af38109` | https://github.com/miiiigs/sports-edge-tennis/pull/447 |
| #444 | OPEN, draft | `review/dec04-a2-original-control-binding` / `b69fec7f4509bb3c39f85ae72569a7f5d19aff20` | https://github.com/miiiigs/sports-edge-tennis/pull/444 |
| #385 | OPEN | `research/a3-first-issue-live-soft-shadow-20261123` / `21ebc4bb71255aaccfa709cf05a637f7bdeb7855` | https://github.com/miiiigs/sports-edge-tennis/pull/385 |

### 1.2 Verified prior December 17 acceptance receipts

These are prior-revision acceptance records, not substituted for this candidate:

- Full suite on `988719c27704ac47964a6b1126fcff252b9592ab`: PostgreSQL 18
  **4050 passed, 4 subtests passed, 1 skipped, 0 failed**; JUnit ZIP SHA-256
  `eba616320b43ba890573706679c1e533a6568068acdcc30c41de8ddd06677c07`;
  run https://github.com/miiiigs/sports-edge-tennis/actions/runs/49978193984
  (job `154052644738`); artifact `17082685006`.
- Focused PostgreSQL 18 on `988719c`: **129 passed**; run
  https://github.com/miiiigs/sports-edge-tennis/actions/runs/49978193984/job/154052645149
- Installed wheel on `2d78d81` / exact `988719c` source: wheel SHA-256
  `2b7b8abd32233c8e571777a6b62858bee0890297c1d6e38748e562085bb45175`
  (1,428,526 bytes), outer ZIP SHA-256
  `cf1e1fc8658420b02456296591774049b38935fb5f4d79c10052a7282130579d`;
  run https://github.com/miiiigs/sports-edge-tennis/actions/runs/49979430774 ;
  artifact `17082845902`.
- Isolated SCRAM credential rehearsal on `b07a60a`: **4 passed, 0 failed, 0
  skipped**; run https://github.com/miiiigs/sports-edge-tennis/actions/runs/49979781204/job/154057847696 .
- PR #459 prior CI on `41ab593`: runs `49733408894`, `49733408928`,
  `49733408965`, `49733409039` all success; GitGuardian neutral; rollback build
  job skipped. Do not treat skipped/neutral as passing production gates.

### 1.3 Live read-only production verification (2026-12-17)

Evidence file:
`docs/operations/evidence/dec18_live_production_readonly_20261217.json`.
Method: Railway production variable names/metadata inspected; PostgreSQL queried
in an explicit `transaction_read_only=on` session using SELECTs only; no
credential value printed or stored.

| Item | Live value |
|---|---|
| Server | PostgreSQL 18.7 (Debian 18.7-1.pgdg13+5) |
| `transaction_read_only` | `on` |
| Publication control | **HALT 1, ENABLE 0** |
| Published decisions | 610, max `published_at` 2026-12-01T16:02:09.540899Z (unchanged) |
| Latest completed non-experiment prediction run | 3544, finalized 2026-12-17T10:07:13.931814Z |
| Public tables | 69 |
| `odds_two_sided_required` column present | false (production schema still 0029-era) |
| Five forward evidence tables | 0 rows each |
| `tennis-live-runner` active deployment | `cf69feae-11e8-412f-b5e3-8057ae094f61`, SUCCESS, 2026-12-15T22:04:01.693Z, `ff810f04...`, branch `release/dec11-integrated-candidate`, image `sha256:257e593c...` |
| `tennis-dashboard` active deployment | `c92726c4-306a-4189-8d39-e9f2ca078929`, SUCCESS, 2026-12-11T10:45:59.935Z, `ff810f04...`, branch `release/dec11-integrated-candidate`, image `sha256:d852ee5f...` |
| `Postgres-Sdqz` active deployment | `563f07d3-0ccb-4c0f-ab52-b163955a52b2`, SUCCESS, 2026-12-12T22:28:54.807Z |
| `tennis-validation-runner` | separate, deployment `f6957142...`, commit `416eb90c...`, not targeted |

### 1.4 Missing/untracked evidence and reconciliation of local work

- `Brazzy365_Joel_Complete_Handover_15_Dec_2026.zip`,
  `SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026.zip`, `START_HERE.html`
  and `02_Implementation_and_Research/README.md` were **not present** in the
  supplied local Downloads/Desktop/brian-handover/private-evidence scopes. The
  15 December PDF, interim results ZIP and final evidence ZIP are present. No
  unseen package content is invented. The expected combined patch bytes
  (`Combined_Operational_Repair_5e571335.patch`, expected SHA-256
  `406868765279f855f690c5f7fd011a4f44c403ea1be90836ac0dcf1df9a3a44c`) remain
  missing; see `COMBINED_OPERATIONAL_REPAIR_INTEGRATION_PREP_20261215.md`.
- The local unpushed `integration/dec15-execution` branch (`d0c92fa`) preserves
  additional Dec15 product-account, A2 input-recovery and original-forecast
  bridge evidence. It is retained and referenced; its product-account CSV was
  used locally to build the operational conversion ledger. Its migration 0033
  and source changes are not merged into this accepted-family review candidate.
- Untracked local artifacts in the main worktree (`private_evidence/`, `tmp/`,
  `research/tennis_ranking_band_study_20261022/`, `tests/test_tennis_ranking_band_study.py`,
  `package.json`) were not overwritten or committed.

## 2. Brian package and supplied-material reconciliation

| Supplied item / requirement | Current implementation / retained equivalent | Classification | Evidence |
|---|---|---|---|
| Combined operational repair patch 13 paths | Patch bytes absent locally; equivalent/stronger accepted corrections already on branch: OddsPapi HTTP 429 `RATE_LIMITED` bounded retry honouring `retryMs` versus immediate `REQUEST_LIMIT_EXCEEDED` fail-closed; warm-cache all-board omission containment; durable acquisition pending/one-envelope; selected discovery receipt scoping; request membership trace. No overlapping duplicate implementation added. | **MISSING PATCH BYTES / EQUIVALENT+IMPROVED EXISTING** | `dec17_warm` docs/tests; `tests/test_oddspapi_429_contract_20261215.py`; `src/.../live/oddspapi.py`; `oddspapi_odds.py`, `batch.py`, `pending_acquisition_review.py`; `docs/operations/COMBINED_OPERATIONAL_REPAIR_INTEGRATION_PREP_20261215.md` |
| A2 diagnostic helper | Source-authority correction (0030), exact A2 input evidence replay, specialist audit and original-support reconciliation already present; local A2 recovery experiment (44 fixtures, 346 request rows) measured 0 recoverable, 0 lost, 0 added Manager selections; no P06 original request bytes so P06 recovery unmeasurable. | **EQUIVALENT / LOCAL EVIDENCE PRESERVED** | `src/.../data/agent2_input_evidence.py`, `validation/agent2_original_support_reconciliation.py`, `validation/agent2_specialist_audit.py`; local `d0c92fa` evidence; new `dec18` report |
| Original forecast capture bridge | Read-only version-bound neutral export adapter, genuine forecast evidence verifier, approved preissue collection, exact decimals/orientation/provenance and fail-closed missing-first-issue handling implemented; local bridge assessment identified independent receipt/clock gaps that remain external. | **IMPLEMENTED / IMPROVED** | `src/.../validation/original_forecast_export.py`, `src/.../live/genuine_forecast_evidence.py`, `approved_preissue_collection.py`; tests `test_original_forecast_export.py`, `test_genuine_forecast_evidence.py`, `test_genuine_verification_full_run.py`; `docs/operations/RECENT_PRODUCT_ACCOUNT_AND_FORECAST_EXPORT_20261215.md` |
| Coverage research | Existing A2 serve/return availability, A3 support gate/frontier, selection funnel and six-way comparison retained; new complete comparator quantifies 675/624 populations, A2 abstentions, A3 zero participation, equal-coverage attribution, spread sweep, accuracy-coverage curves and exact matched Brier/log-loss; new fixture ledger reconciles conversion stages without row loss. | **IMPLEMENTED / EXTENDED** | `ops/validation/dec18_complete_predictive_comparison.py`, `ops/validation/dec18_fixture_conversion_ledger.py`, evidence JSON/MD paths in section 7 |
| Brian 15 Dec complete handover ZIP + research increment ZIP + `START_HERE.html` + `02_Implementation_and_Research` | Not present locally after bounded search; only PDF/interim/final evidence ZIP available. No unseen requirements or bytes represented. | **MISSING EXTERNAL PACKAGE** | Section 1.4 |
| 17 Dec warm-cache defect | Corrected with typed raw-only omission record scoped to exact requested bookmaker/tournament/successful non-empty response/valid receipt clock; no synthetic normalized odds; exact-feed withdrawal latch; tests and CI receipts. | **IMPLEMENTED / VERIFIED** | `docs/research/DEC17_WARM_FIXTURE_REQUEST_OMISSION_20261217.md`; `tests/test_dec17_warm_fixture_omission.py`; run `49978193984` |

## 3. Commitments and roadmap closure matrix

Authoritative labels P01-P10 are taken from the retained Brian tracker v32 and
the 15 December implementation guide; the original separate foundation checklist
file is not present in this workspace. No duplicate tracker entries are created.
The five standing IDs C24/C48/C72/C7/P08 retain their 13 December wording and no
item is claimed closed without the required evidence/authority.

| ID | Original acceptance definition (short) | Status | Evidence / remaining dependency |
|---|---|---|---|
| P01 / P05 | Original occurrence trace (58+2), 37/23 classification, recoveries, item clocks and timely two-sided price; supplier evaluation | **PARTIAL - BLOCKED EXTERNAL** | 60 original occurrences and 23 mapped chronology retained; 551 attempts/495 success/51 failed/5 reserved reconciled; exact P06 remaining acquisitions show zero original executable price pairs; raw item receipts/original input membership and supplier entitlement window remain external. New ledger preserves 681 P06 + 67 operational fixtures and missing classes. |
| P02 | Agent 1 identity repair and matched A1 comparison | **COMPLETED HISTORICAL RESEARCH; P06 CODED-CUTOFF UNAVAILABLE** | Accepted PR #444/458 identity controls; 642 fixture-id overlap with later corrected-A1 snapshot has 0 identical original `as_of`; no substitution. Prior 656/599 aggregate reports corrected A1 599 covered, Brier .21615. |
| P03 | Agent 2 source integrity / opponent-strength / recovery | **COMPLETED ENGINEERING; SCIENTIFIC RECOVERY ZERO / PARTIAL** | Migration 0030 source-authority, 29/29 real PostgreSQL tests, 4,565 production Manager decisions unchanged; A2 recovery experiment 0/44 fixtures recovered; P06 request bytes unavailable; opponent-strength adjustment blocked on authorized point history. |
| P04 | Manager C and A1+A2 attribution | **COMPLETED HISTORICAL COMPARISON; NO PROMOTION** | Prior 656/599: Manager C corrected 254/599 accuracy 70.47%, Brier .19893 vs A1 599/599 64.61%, Brier .21615; equal-coverage attribution now reproduced (17 shared of 138 A1/Manager; fixed A1 294, fallback 311). |
| P06 | Fixed-roster Agent 3 with/without comparison | **COMPLETED - MEASURED ZERO CONTRIBUTION ON P06** | A3 abstained 681/681; with/without 138/138 selections, 0 added/removed/reversed, shared Brier/log-loss delta 0.0. Superseded 361-fixture comparison not reused. |
| P07 | Existing hybrid/model comparison on 18 Dec | **COMPLETED AVAILABLE COMPARATORS; LIMITS RECORDED** | New complete comparison reproduces all December 17 numbers; P06 corrected A1/Elo/hybrid/bookmaker identical-cutoff unavailable reasons documented; prior frozen aggregate retained separately; Model Picks null. |
| P08 | 300 comparable settled competitor fixtures with common roster and separate issued tips | **OPEN / BLOCKED EXTERNAL** | 0/300; no competitor tip ledger or pre-outcome roster supplied. Cannot be fabricated. |
| P09 | Private Australian Open draw/format/pricing/timing/settlement/retry/channel rehearsal | **PARTIAL - LOCAL/SYNTHETIC COMPLETE; HOSTED/FORWARD BLOCKED** | AO private journey, consensus/abstention/HALT/reschedule acceptance and Chromium/dashboard tests exist; live private delivery under HALT and forward fixture require authority. New full CI reruns dashboard/Chromium and synthetic path. |
| P10 | Integrated release/independent evidence/security/rollback/HALT/forward-priced results | **PARTIAL - LOCAL CANDIDATE VERIFIED; HOSTED/FORWARD BLOCKED** | New review candidate, artifact build/hash, full CI and HALT live verification executed; independent off-host backup custody, hosted deployment authority, supplier traffic/forward prices remain external. |
| C24 | Original bounded 30-pilot + 6-boundary reconciliation and raw receipts | **PARTIAL / OPEN** | Pilot30 and BoundaryCases bound; 5/30 stored prices; authoritative pilot roster/raw provider payloads/item receipts missing. |
| C48 | Genuinely new eligible forward fixture, original forecast, timely price, independently retrieved receipt | **OPEN / BLOCKED** | HALT active, zero forward originals; requires operator authorization for one bounded supplier fixture and independent receipt. |
| C72 | Equivalent schema, zero-DDL startup, HALT rollback of synthetic would-publish decision | **PARTIAL - LOCAL VERIFIED; HOSTED BLOCKED** | 69-table/48-sequence restore equality, zero-DDL startup and local HALT rollback verified; hosted start/restart/rollback needs deployment authority. Production live check confirms 69 tables and HALT. |
| C7 | Seven-day service accounting (168 expected hours), missing slots, independent retrieval | **PARTIAL - ACCOUNTING COMPLETE; OPERATOR REVIEW OPEN** | 168/168 ingest active, 165/168 prediction active (missing 21:00Z Dec 9/10/11), Railway witness 168/168; operator disposition open. |
| C24/C48/C72/C7 foundation checklist | Original checklist artifact not present locally | **RECORDED VIA STANDING IDS; NO DUPLICATE TRACKER** | 13 December standing requirements status + this matrix; no closure invented. |
| December 15 implementation handover | Integrate/assess Brian 15 Dec increment | **PARTIAL - PATCH/COMPANION ZIP MISSING; EQUIVALENT WORK RETAINED** | Section 2; local d0c92fa checkpoint preserved; 17 Dec hardening/acceptance verified. |
| December 17 development milestone | Full acceptance, focused PG, replay, artifact hash, SCRAM, warm-cache fix, price suppression, boundaries, no spend | **VERIFIED ON PRIOR EXACT REVISIONS; THIS CANDIDATE RE-RUNS ACCEPTANCE** | Section 1.2 and this candidate's CI/wheel evidence. |
| Brian eight latest requirements | Current mandate priorities A-H map without unseen package wording | **SEE SECTION 4** | Section 4 matrix. |

## 4. Eight-request closure matrix (December 17-18 mandate A-H)

| Requirement | Newly completed work and evidence | Remaining dependency | Checkpoint status |
|---|---|---|---|
| A Integrated predictive performance | `dec18_complete_predictive_comparison.py` reproduces all reported Dec17 numbers and every available comparator with eligibility, abstentions, ungraded statuses, Brier/log-loss, calibration, tours, matched paired bootstrap; unavailable comparators explicitly labelled. Evidence: `dec18_complete_predictive_comparison_20261218.json`, `DEC18_COMPLETE_PREDICTIVE_PERFORMANCE_20261218.md`. | Corrected A1/Elo/bookmaker identical-cutoff and Model Picks need original-cutoff data/prices; not fabricated. | **Completed for available data; Dec18 deliverable ready** |
| B Manager optimisation and attribution | Equal-coverage 17 shared/121+121, fixed A1/fallback membership, side agreement, exclusion reasons, spread/floor research sweep, accuracy-coverage curves, fixed A1+fallback decomposition; no production policy change. Evidence in complete comparison JSON/MD and review narrative. | No authorized independent validation block; prospective policy unchanged. | **Completed historical research; locked definitions preserved** |
| C Agent 2 recovery and Agent 3 contribution | P06 A2 521 issued/154 abstained reasons; retained exact 44-fixture experiment 0 recovered/0 lost; A3 681/681 abstained and with/without 0 changes; superseded 361 comparison excluded. | P06 original A2 request bytes/original prices unavailable; no threshold relaxation. | **Completed with explicit technical/scientific separation** |
| D Fixture conversion ledger | New denominator-preserving ledger over 681 P06 rows (675 eligible) and 67 operational roster rows; stages 1-19, exact loss reasons, missing evidence classifications, duplicate/cutoff/impossible-transition checks; aggregate evidence JSON/MD; private fixture CSVs local. | HTTP/parsing/mapping per fixture and independent receipts not retained; P06 prices absent; forward ledger empty. | **Completed with exact affected populations/sources** |
| E Commercial performance | Original-time price coverage measured zero across all selected arms via verified Dec17 crosswalk; ROI/units/drawdown/streaks/odds distribution null; operational snapshot shows 20/67 odds, 7 selected sharp, 1 published, 0 delivery receipts, 1 settlement. | No original-time executable two-sided price pair; capture pipeline continued/tested, no spend. | **Unavailable commercial ROI honestly reported** |
| F Private forward testing and original forecast capture | Existing version-bound original forecast export, genuine evidence verifier, preissue collection, delivery/settlement/HALT/idempotency tests rerun; independent receipt gap recorded; no simulated delivery called independent receipt. | Activation gates: HALT release + authorized supplier fixture (C48), independent receipt/clock/custody, budget/window authority. | **Engineering verified; activation blocked by explicit gates** |
| G Integrated release and AO readiness | New branch candidate consolidates Dec17 hardening + research/ledger tools; local focused tests, offline research tests, full PostgreSQL CI, SCRAM CI, dashboard/Chromium CI, wheel build/install/hash, live HALT verification; immutable `9abac65`/PR #459 preserved. | Hosted deployment authority, independent backup custody, supplier/forward evidence. | **Local candidate verification in CI; no production deploy** |
| H Commitments and roadmap closure | This document reconciles P01-P10/C24/C48/C72/C7/P08, Dec15/Dec17 milestones, Brian material; client message drafted in section 6. | External authorities listed in section 5. | **Completed closure matrix; external blockers isolated** |

## 5. January readiness and remaining blockers

### Engineering readiness
- Candidate source, scripts, synthetic tests and offline evidence are in review;
  full CI/artifact workflow is on branch `review/dec18-integrated-acceptance`.
- Immutable `9abac65` and PR #459 head `41ab593` preserved. Production HALT live
  verified. No dashboard/live product source change relative to accepted
  `41ab593` in this increment; existing dashboard/Chromium acceptance is rerun on
  the exact candidate in CI.
- Remaining engineering/verification: independent SCRAM/hosted rollback rehearsal
  on authorized hosted window; off-host backup with separate key/second-party
  restore.

### Scientific validation
- Historical reproduction complete and honest: original Manager 82/128 (64.06%),
  fixed A1 201/275 (73.09%), fallback 213/290 (73.45%), matched Brier/log-loss
  improvement on 624 identical completed fixtures; A3 zero contribution; A2
  recovery zero in measured 44-fixture exact cohort; no prospective evidence.
- Need independent/untouched validation or authorized prospective sample;
  corrected A1/Elo/bookmaker original-time comparator and original ratings/prices
  are missing. Do not describe historical research as prospective acceptance.

### Operational readiness
- Local software, migration/harness, HALT containment, delivery/settlement,
  warm-cache regression and read-only monitoring are exercised.
- Blocked by: HALT-preserving hosted deployment/restart authorization (C72),
  independent encrypted backup custody + second-party restore, live supplier/
  forward fixture authorization (C48), independent receipt recipient/clock, and
  operator acceptance of C7 accounting.

### Commercial launch readiness
- **Not ready.** Zero established original-time executable two-sided price pairs
  across the historical roster; no actual delivered/settled commercial ledger;
  no forward budget/window authorization. Crosswalk and ledger keep ROI null.
  Future capture/qualification pipeline tests are green but real commercial
  evidence requires authorized forward traffic after HALT decision.

### Precise external inputs needed
- **Joel/operator:** authorized hosted window for C72 restart/rollback; named
  operators/window for credential rotation; off-host backup custody; release
  scope/lineage decision for PR #459; acceptance of C7 accounting.
- **Brian/product owner:** C48 bounded forward fixture/supplier traffic +
  HALT-preserving publication decision (if any) and budget/rights; P08 competitor
  fixture/tip evidence or decision to leave open; approve any promotion of a
  research policy through normal acceptance (none promoted here); supply the
  missing December 15 companion ZIP/patch bytes if the combined patch is still
  intended for review.
- **Independent third parties:** RFC3161/proofing archive receipt and separate
  backup custodian/restorer; no team member can replace independence.

## 6. Draft client communication to Brian

> Brian - the December 18 predictive and operational evidence is now executed
> and reproducible on the exact review branch. We reproduced the 675-fixture /
> 624-completed December 17 numbers exactly: original Manager 138 selections
> (20.44% coverage), 82/128 correct (64.06%); fixed A1 294 selections, 201/275
> correct (73.09%); raw A1/A2 fallback 311 selections (46.07% coverage), 213/290
> correct (73.45%); matched 624-fixture Brier/log loss .22962/.65502 for A1 vs
> .22333/.63773 for the combined pool, with 397 vs 400 correct directions. We
> also reproduced the 17 shared selections between the 138-selection A1
> equal-coverage arm and the 138 Manager selections, and added full membership,
> exclusion-reason, spread/floor and accuracy-coverage attribution.
>
> We did not substitute later data: corrected A1 at identical original cutoff,
> Elo, an original-time bookmaker comparator and Model Picks remain explicitly
> unavailable because the required original ratings/prices are absent; the
> separate 656/599 prior comparator is kept separate. A2 recovery on the exact
> retained 44-fixture request cohort is 0 recovered/0 lost (P06 recovery bytes
> are missing, not invented), and A3 abstained on all 681 P06 fixtures with
> matched with/without difference 0. A new denominator-preserving fixture ledger
> retains all 681 P06 and 67 operational roster fixtures with exact loss reasons
> and missing-source labels; commercial ROI remains unavailable rather than
> inferred.
>
> We also consolidated the December 17 warm-cache correction into the review
> candidate, ran the full PostgreSQL, SCRAM, dashboard/Chromium, wheel and
> isolated regression checks on the exact candidate, and verified production
> read-only: HALT 1, ENABLE 0, 610 published decisions unchanged, runner and
> dashboard still on `ff810f0`, forward tables empty. PR #459 and immutable
> `9abac65` are untouched. The only remaining blockers are external: the
> missing December 15 companion patch bytes, hosted deployment/backup-custody
> authority, authorized forward fixture/receipt (C48), C72 hosted window,
> C7/C24 operator disposition and P08 competitor evidence. We have completed
> every independent engineering and evidence item available for the December 18,
> 22 and 28 checkpoints without inventing data or weakening HALT.
