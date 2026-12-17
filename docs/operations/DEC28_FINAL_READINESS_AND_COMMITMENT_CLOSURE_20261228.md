# December 28 final readiness, integrated acceptance and commitment closure

**Status:** successor review candidate on branch
`review/dec28-final-readiness-closure`, based on accepted predecessor
`358293fd29ca550de2a161a890e0b626986427f6` (tree
`fda06a9755a6a786ffe951ae3aa9564de38c1a8a`). Production remains
`ff810f04d725fe7c98ddf246c6e847ad29778d84` under **HALT**. Immutable
`9abac65f5b4ba319b9aaccc69cf7b3f474b99e8f`, predecessor `8399112` and PR #459
head `41ab593688671f4dab11b149f85a6a98631f24b8` are preserved untouched. No
production deployment, migration, restart, publication, supplier traffic,
spend, credential rotation, policy promotion, study activation or backup
mutation occurred.

New implementation source is committed at
`833959383e3fc3df86c1ed590a089888a1791153` (tree
`b7f303300b96628d38c4bd553a8ba34f6d2451db`); this document/evidence commit is
the final review head whose exact-candidate CI receipts are reported in the
final handoff.

Retained last live read-only production observation remains the 2026-12-17
check `docs/operations/evidence/dec18_live_production_readonly_20261217.json`:
HALT 1 / ENABLE 0, 610 published decisions unchanged, latest finalized run 3544,
69 public tables, no `odds_two_sided_required` column, runner/dashboard on
`ff810f04`, all five forward evidence tables empty. No fresh hosted readback was
performed in this increment.

## 1. Newly completed development since `358293f`

| Workstream | New implementation / evidence |
|---|---|
| Manager scientific acceptance | `manager_acceptance.py`, `manager_prospective_protocol.py`, `ops/validation/dec28_manager_scientific_acceptance.py`; frozen manifest, prospective protocol and full acceptance evidence |
| A2 selective integration | `agent2_selective_participation.py`, `ops/validation/dec28_a2_selective_policy.py`; all 8 variant configs/denominators/accuracy/coverage plus 48-policy earlier-only selective research policy |
| A3 conditional contribution | `agent3_conditional_policy.py`, `ops/validation/dec28_a3_conditional_audit.py`; 607 vs 613 denominator reconciliation and 3 predeclared conditional/ESS shadow rules |
| Brian package reconciliation | expanded bounded search evidence and `dec28_brian_package_reconciliation.py` file-level hashes of existing equivalents |
| Operational evidence | `operational_evidence.py`, `ops/validation/dec28_operational_evidence_audit.py`; mapping provenance, request correlation, missing-response classes, negative evidence contract, delivery/settlement correlation, volume boundary |
| Commercial evaluation | `commercial_evaluation.py`, `ops/validation/dec28_commercial_evaluation.py`; flat-stake ROI/units/drawdown/streak/odds/period/execution/competitor infrastructure plus controlled synthetic demonstration |
| C48 forward readiness | `forward_acceptance_preflight.py`, `ops/validation/dec28_c48_private_cycle_readiness.py`; fail-closed authorization/fixture/model/budget/receipt/HALT controls and exact cycle procedure |
| C72 hosted acceptance | `hosted_release_acceptance.py`, `ops/validation/dec28_c72_hosted_preflight.py`; fail-closed hosted release/restart/rollback validator and exact procedure |
| AO 2027 readiness | `ops/validation/dec28_ao_readiness_audit.py`; scope, rehearsal, draw diff, lifecycle, settlement and outstanding external gates |
| Isolated rehearsals | Executed private operational journey and automated acquisition rehearsal on disposable loopback PostgreSQL 18; receipt summary `docs/operations/evidence/dec28_isolated_rehearsals_20261228.json` (explicitly synthetic) |
| Tests and CI | 9 new synthetic test files (`tests/test_dec28_*.py`, 36 new tests) and `.github/workflows/dec28-final-readiness-closure-review.yml` with offline, focused lifecycle, full PostgreSQL, SCRAM, Chromium and wheel jobs |

All new modules/scripts passed local compile/tests and `--check` evidence runs.
No new production runtime path was activated.

## 2. Scientific and operational conclusions

### 2.1 Frozen Manager scientific acceptance

Exact frozen config retained: coefficients `(0.7859524435561616,
0.3828800022542088)`, floor `Decimal("0.636272")`, ridge `L2=1.0`,
six-decimal quantization, earlier-only fit/threshold, exact swap parity.

- Manifest SHA-256:
  `667c4edd84e7467d94982a67e28a57fe3be42418db63c6dd035c0d28945650bd`.
- Prospective protocol SHA-256:
  `09376b91b3acffcf8cd9e87c9712a249b4e4d680ae6cdd6a8ac208ed919a5cfc`,
  status `PREPARED_NOT_ACTIVATED`, boundary `2027-01-04T00:00:00Z`.
- Leakage audit: no outcome/future feature; later block never used for fit or
  threshold; refit/floor verify true; player-swap parity exact; P06 previously
  inspected across Dec17/18/22; no independent validation available.
- Multiplicity: earlier CV inspected 8 families × 4 ridge values × 4 folds = 32
  configurations / 128 fits. `L2=0.01` nominal CV accuracy 73.12% vs frozen
  `L2=1.0` 72.43%, difference +0.69 pts (best higher in 3 folds, equal in 1).
  Frozen candidate retained unchanged to avoid post-hoc winner's-curse
  selection; this is a predeclared conservative choice, not a claim `L2=1.0`
  was empirically superior.
- P06: 275 selected / 40.74% coverage, 257 graded, 193 correct, 75.10% accuracy
  (Wilson 0.6947-0.7999, bootstrap 0.6965-0.8016); later block 55/73 = 75.34%
  at 41.12%; four-block accuracy 73.13-77.19%; equal-coverage k=275 candidate
  75.10% vs fixed-A1 top-275 73.15% and fallback top-275 73.93%; selected
  calibration mostly within 1.4-5.8 pts except tiny 4-fixture top bin.
- Out-of-time operational 2026-12-01 cohort (previously inspected for
  operations, not used to fit/select): 67 roster / 61 completed / 6 retired;
  candidate 34 selected / 34 graded / 27 correct = 79.41% (Wilson
  0.632-0.897), all cutoff checks passed. Supportive only, not independent
  prospective validation.
- No untouched authorized population found; version-bound prospective protocol
  prepared but not activated.

### 2.2 A2 exact variant and selective participation results

All retrospective reconstruction, original P06 issued predictions never lost,
production A2 gates unchanged. Exact configs/results are in
`docs/research/evidence/dec28_a2_selective_policy_20261228.json`:

| Variant | Issued / coverage | Graded / correct / acc | Recovered / completed / correct / acc | Candidate after sel / acc |
|---|---:|---:|---|---|
| Surface-unknown overall fallback | 540 / 80.00% | 500 / 302 / 60.40% | 19 / 16 / 10 / 62.50% | 270 / 75.10% |
| Combined surface + sparse m1/s50/r50 | 601 / 89.04% | 558 / 338 / 60.57% | 80 / 74 / 46 / 62.16% | 268 / 76.00% |
| Sparse m1/s20/r20 | 586 / 86.81% | 545 / 331 / 60.73% | 65 / 61 / 39 / 63.93% | 277 / 75.88% |
| Sparse m1/s50/r50 | 579 / 85.78% | 539 / 326 / 60.48% | 58 / 55 / 34 / 61.82% | 275 / 75.78% |
| Sparse m1/s100/r100 | 560 / 82.96% | 521 / 314 / 60.27% | 39 / 37 / 22 / 59.46% | 274 / 76.08% |
| Sparse m2/s50/r50 | 566 / 83.85% | 527 / 318 / 60.34% | 45 / 43 / 26 / 60.47% | 275 / 76.17% |
| Sparse m2/s100/r100 | 560 / 82.96% | 521 / 314 / 60.27% | 39 / 37 / 22 / 59.46% | 274 / 76.08% |
| Sparse m3/s100/r100 | 550 / 81.48% | 511 / 307 / 60.08% | 29 / 27 / 15 / 55.56% | 275 / 75.78% |

Development-only (earlier block) 48-policy selective gate selected
`min_matches=1`, `min_service/return=50`, `min_confidence=0.55`, no spread or
A1-agreement requirement; 67/81 recovered admitted (14 below confidence).
All: 67 recovered / 63 completed / 39 correct = 61.90%; Manager candidate
271 selected / 40.15% coverage / 252 graded / 192 correct = 76.19%. Earlier
76.37% (139/182); later 75.71% (53/70). Not promoted; no original-time price
conversion claim (`null`).

### 2.3 A3 conditional and denominator results

- **607 vs 613 reconciled:** 613 is the full 681-row roster count, 607 is the
  675-eligible 30-minute-cutoff count; difference is exactly six late-lock
  fixtures, all `INSUFFICIENT_MATCHUP_SUPPORT` (133490, 133505, 133723,
  133729, 133730, 133748). No unexplained difference.
- Three predeclared agreement/ESS shadow rules use 62-87 fixtures depending on
  variant; matched-subset Brier improves by 0.0047-0.0068 and log loss by
  0.0227-0.0262, but Manager research candidate accuracy **decreases** from
  275 / 75.10% to 265-270 / 74.50-74.60% and Manager v1 adds 0 correct / 1
  graded. No defensible Manager improvement; A3 remains shadow/research only,
  production unchanged, abstention preserved.

### 2.4 Evidence, operational conversion and commercial boundary

- Missing Brian Dec15 companion ZIPs, `START_HERE.html`,
  `02_Implementation_and_Research` and combined patch remain missing; expected
  patch SHA-256 unchanged. P06 exports contain only roster/issues/grades/graph
  files; `private_agent2_input_evidence` has 0/124 P06 runs. Equivalents for
  repair, original-forecast bridge, A2 diagnostics and coverage research are
  present, hashed and preserved without duplicate weaker implementations.
- Operational audit: 1,260/1,260 snapshot rows mapped with valid provenance
  (0 unmapped, 0 class mismatch); 86 Dec1 ledger attempts aggregate-only with
  0 explicit shared keys; 632 raw rows have response ids but 0 request ids and
  ledger has no response/fixture key; 20 raw fixtures, 47 missing response
  (4 acquisition-attempt-not-proven, 43 never-selected-not-proof), 0 pre-start
  parsing defects, 1 fixture with 2 post-start unmatched rows; 7 BET decisions
  all published and settled, 0 retained delivery events (unavailable, not zero);
  price-qualified volume unchanged (1 -> 1, delta 0) and 0 original-time
  executable price pairs.
- Commercial infrastructure computes flat-stake ROI/units/drawdown/streaks/
  odds/periods/execution/competitor on controlled synthetic fixtures
  (profit -0.20, ROI -0.05, streak 2, drawdown positive) but genuine P06
  metrics remain `null`/unavailable. P08 remains 0/300.
- C48 preflight template blocked as expected; complete synthetic control passes
  validator only; live cycle unauthorized. Local disposable PostgreSQL 18
  rehearsals executed: private journey (consensus -> admissible price ->
  exactly one publication/idempotent retry -> one delivery message/0 duplicates
  -> settlement WON first=1/second=0; one-sided/suspended/expired/HALT all
  refused, published rows remain 1); automated acquisition rehearsal (cycle 1
  durable pending 1 / odds 0; cycle 2 simulated pair persisted 2 odds snapshots
  -> BET qualified price 2.05 -> published 1 -> delivery states
  PENDING/DELIVERY_UNCERTAIN/DELIVERED with 1 message/0 duplicates -> settlement
  first=1/second=0 -> reporting 1/1/1). All explicitly synthetic.
- C72 validator template blocked; synthetic control passes; no production
  mutation. Exact 7-step hosted readback/artifact/backup/migration/start/
  post-release/rollback procedure prepared.
- AO local readiness: first eligible 2027-01-04, qualifying window Jan10-16,
  13 rehearsal scenarios passed/as expected (1 blocked lucky-loser requires
  draw diff), synthetic draw diff/lifecycle/settlement checks pass, no
  universal January penalty; all 2027 rulebook/entries/draws/order-of-play/
  get_draw/provider-rights/hosted gaps retained external and WTA out of existing
  ATP/Challenger scope.

## 3. Commitment closure matrix

### 3.1 Brian eight requirements A–H (updated)

| Req | Original requirement | Newly completed since `358293f` | Supporting evidence | Status | Remaining dependency | Responsible | Next executable action |
|---|---|---|---|---|---|---|---|
| A | Integrated predictive performance / validate Manager candidate | Frozen manifest, leakage/repeated-inspection audit, L2 rationale, uncertainty/calibration/equal-coverage, out-of-time operational check, prepared protocol | `dec28_manager_*` evidence, `DEC28_SCIENTIFIC...md` | **Historical research accepted with limits; no promotion** | Untouched independent/prospective population unavailable | Brian/operator for protocol attestation/window | Externally attest prepared protocol before 2027-01-04; do not activate without authority |
| B | Manager attribution/optimisation | Exact 275/40.74%/75.10% reproduced; equal-coverage k=275 comparison; calibration/stability; out-of-time 34/27/79.41% supportive | Manager acceptance JSON/MD | **Completed available historical analysis; no promotion** | Prospective validation | Brian/operator | Run prepared protocol after attestation/authorization |
| C | A2 recovery and A3 contribution | All 8 A2 configs/denominators; earlier-only selective policy 67 recoveries -> candidate 76.19%; A3 607/613 reconciled; 3 conditional rules no Manager improvement | A2/A3 evidence JSON/MD | **Completed retrospective research; production unchanged** | Original P06 request bytes/prices; no promotion authority | Brian/operator for original bytes/price authorization | Keep research/shadow; do not promote on retrospective accuracy |
| D | Fixture conversion / operational conversion | Mapping provenance 1260/1260; request correlation classification; missing-response split; negative evidence contract; delivery/settlement correlation; volume boundary | Operational audit JSON/MD | **Completed available accounting; evidence completeness improved, volume unchanged** | Per-fixture request/response key absent; delivery receipts absent | Brian/operator to capture request/response ids in future design/cycle | Future authorized cycle records request/response/fixture keys |
| E | Commercial performance | Full flat-stake evaluation infrastructure + controlled synthetic verification | Commercial evidence JSON/MD | **Infrastructure complete; genuine ROI unavailable/null** | No original-time executable prices | Brian for authorized forward prices; operator for P08 evidence | Evaluate only authenticated original-time price evidence when supplied |
| F | Private forward testing / original forecast | C48 fail-closed preflight validator, exact command/receipt/rollback plan, isolated synthetic rehearsals executed | C48 evidence JSON/MD + isolated rehearsal receipt | **Prepared and locally rehearsed; not activated** | Written fixture/supplier authority, dated HALT release, independent receipt | Brian/account holder + operator + independent third party | Populate private manifest from template, run preflight, then bounded cycle only after authority |
| G | Integrated release / AO readiness | C72 hosted validator/procedure, AO audit, exact-candidate CI with full PG/SCRAM/Chromium/wheel/lifecycle | C72/AO evidence + CI workflow | **Local/isolated complete; hosted/forward blocked** | Hosted window, independent custody, rulebook/draw/provider rights | Joel/operator + Brian | Execute C72 checklist when authorized; resolve AO external inputs before Jan4 |
| H | Commitments / roadmap closure | This closure matrix, updated research/operations docs, exact operator actions and client message | This document | **Closure matrix updated; external open items remain open** | External authorities listed section 4 | Brian/Joel/third parties | Execute listed actions; no item marked closed without evidence |

### 3.2 P01–P10 matrix

| ID | Original requirement (short) | Newly completed | Evidence | Status | Remaining dependency | Responsible | Next executable action |
|---|---|---|---|---|---|---|---|
| P01/P05 | Original occurrence trace, classification, recoveries, timely two-sided price | Mapping provenance/request correlation/missing-response classes/volume boundary | `dec28_operational_evidence_audit_*` | **PARTIAL - BLOCKED EXTERNAL** | Raw receipts/input membership/executable prices/entitlement | Brian/operator | Supply raw receipts/entitlement; future cycle captures keys |
| P02 | A1 identity repair and matched comparison | Preserved prior controls; P06 cutoff unavailability reconfirmed | Prior evidence + Dec28 research doc | **COMPLETED HISTORICAL; P06 CODED-CUTOFF UNAVAILABLE** | Original-cutoff corrected A1 absent | Brian/operator | Do not substitute later snapshot; retain unavailable |
| P03 | A2 source integrity / opponent strength / recovery | Selective availability research + diagnostics extended; production gates unchanged | A2 evidence + existing migration 0030 tests | **COMPLETED ENGINEERING; RETROSPECTIVE AVAILABILITY; ORIGINAL-BYTE RECOVERY UNMEASURABLE** | Original P06 request bytes; authorized point history | Brian/operator | Supply original bytes/history; no threshold change |
| P04 | Manager C / A1+A2 attribution | Frozen acceptance + out-of-time operational check; no promotion | Manager evidence | **COMPLETED HISTORICAL; PROSPECTIVE PENDING** | Independent/prospective evaluation | Brian/operator | Attest/activate protocol only with authority |
| P06 | Fixed-roster A3 with/without | Denominator reconciled; conditional shadow rules tested; no Manager gain | A3 evidence | **COMPLETED P06/SHADOW; NO MANAGER IMPROVEMENT** | Further improvement requires predeclared out-of-sample protocol | Brian/operator | Keep A3 shadow/abstained |
| P07 | Hybrid/model comparisons | All available comparators retained; missing original Elo/corrected A1/bookmaker/Model Picks explicitly unavailable | Dec18/28 evidence | **COMPLETED AVAILABLE; LIMITS RECORDED** | Missing original ratings/prices/populations | Brian/operator | Supply missing original data; no substitution |
| P08 | 300 comparable settled competitor fixtures/tips | Infrastructure competitor comparison tested synthetically only | Commercial evidence | **OPEN / BLOCKED EXTERNAL 0/300** | Competitor fixture/tip ledger + pre-outcome roster | Brian/third party | Supply authorized evidence; never fabricate |
| P09 | AO private rehearsal | Local scope/rehearsal/draw/lifecycle/settlement audit complete | AO evidence | **PARTIAL - LOCAL COMPLETE; HOSTED/FORWARD BLOCKED** | 2027 rulebook, entries/draws, get_draw, provider rights, hosted authority | Brian + Joel/operator | Complete external inputs before Jan4 gate |
| P10 | Integrated release/independent evidence/security/rollback/HALT/forward-priced | Exact-candidate CI/workflow, C72 validator/procedure, C48 preflight/rehearsals | CI + C48/C72 evidence | **PARTIAL - LOCAL/ISOLATED VERIFIED; HOSTED/FORWARD BLOCKED** | Hosted authority, independent custody, forward prices/receipts | Joel/operator + Brian + third parties | Execute authorized C72 and C48 windows |

### 3.3 Standing IDs and milestones

| ID / milestone | Requirement | Newly completed | Status | Remaining dependency / responsible | Next executable action |
|---|---|---|---|---|---|
| C24 | Bounded 30-pilot + 6-boundary reconciliation/raw receipts | Evidence preserved; expanded search/docs | **PARTIAL / OPEN** | Authoritative roster/raw provider payloads/item receipts — Brian/operator | Supply roster/receipts; no closure claim |
| C48 | New eligible forward fixture, original forecast, timely price, independent receipt | Fail-closed preflight, exact procedure, synthetic isolated rehearsals | **OPEN / BLOCKED** | Written fixture/supplier authority, dated HALT release, independent receipt — Brian/operator/third party | Populate private manifest; preflight; bounded cycle after authority |
| C72 | Equivalent schema, zero-DDL startup, HALT rollback | Hosted fail-closed validator + exact readback/artifact/backup/migration/restart/rollback procedure | **PARTIAL - LOCAL/ISOLATED VERIFIED; HOSTED BLOCKED** | Operator window/authority + independent custody — Joel/operator | Run prepared C72 checklist only when authorized |
| C7 | Seven-day accounting/missing slots/independent retrieval | Prior 168/168 ingest, 165/168 prediction accounting retained | **PARTIAL - OPERATOR REVIEW OPEN** | Operator disposition — Joel/operator | Review/accept accounting and missing-slot explanation |
| P08 | 300 competitor settled fixtures | Commercial evaluator supports comparison; synthetic control only | **OPEN / BLOCKED** | Competitor data — Brian/third party | Supply evidence; keep 0/300 |
| Foundation checklist | Separate artifact absent | Recorded via standing IDs, no duplicate tracker | **RECORDED** | Original artifact if supplied — Brian | Attach if available; otherwise use standing IDs |
| Dec 18 milestone | Complete predictive comparison/attribution/ledger | Preserved at `8399112` / `358293f` | **VERIFIED PRIOR** | None for historical scope | Read-only reference |
| Dec 22 milestone | Manager/A2/A3 research, evidence/ledger, readiness | Preserved at `358293f`; CI 50084089269 green | **VERIFIED PRIOR** | None for historical scope | Read-only reference |
| Dec 28 integrated acceptance | Consolidate work, full exact-candidate acceptance, closure | New code/evidence/docs; exact CI workflow on final head | **LOCAL/ISOLATED COMPLETE; EXACT-CANDIDATE CI RUN ON FINAL HEAD** | External authorities for hosted/forward only | Read CI receipt in final handoff |
| January AO readiness | Operational readiness before Jan4/Jan10 | Scope/rehearsal/draw/lifecycle/settlement local audit | **LOCAL CONTRACT READY; EXTERNAL INPUTS OPEN** | Rulebook/draws/order of play/get_draw/provider rights/hosted authority — Brian/Joel | Resolve external inputs before 2027-01-04 gate |

## 4. Remaining external dependencies and exact operator actions

### 4.1 Joel / operator actions

1. **C72 hosted window:** authorise one maintenance window naming exact candidate
   commit/artifact, migrations `0030`-`0032`, services `tennis-live-runner` and
   `tennis-dashboard`, and rollback target `ff810f04`. Populate
   `docs/operations/evidence/dec28_c72_hosted_acceptance_preflight_20261228.json`
   template or supply manifest to `dec28_c72_hosted_preflight.py --manifest`,
   obtain passing preflight, then execute its 7 steps. Do not rotate credentials
   or activate `v3-two-sided`.
2. **Independent backup custody:** arrange non-deploying producer, separate key
   custodian and second-party restore into isolated PostgreSQL 18; verify 69
   tables / 48 sequences / HALT 1-ENABLE 0 / 610 published decisions and sign
   digest receipt.
3. **Credential rotation (separate authority):** two named operators, window,
   off-host snapshot, break-glass path, paused dependents; run existing SCRAM
   rehearsal and `OPERATOR_RUNBOOK_20261214.md` procedure.
4. **C7 disposition:** review and accept seven-day accounting (168/168 ingest,
   165/168 prediction, three documented missing prediction hours).
5. **C24:** supply authoritative bounded pilot/boundary roster and raw provider
   payloads/item receipts; current retained evidence cannot close it.
6. **C48 publication decision:** confirm whether a dated HALT release is granted
   for the one authorized publication step; otherwise the cycle can collect and
   qualify but must stop at HALT.

### 4.2 Brian / product owner actions

1. **C48:** provide written authorization naming one fixture, supplier traffic
   ceiling (≤6 requests, existing entitlement, no new spend), window and
   allocation of an independent receipt custodian/channel. Populate template
   from `dec28_c48_private_cycle_readiness_20261228.json` and run
   `dec28_c48_private_cycle_readiness.py --manifest ... --check` before any
   live call.
2. **Missing Dec15 package:** supply
   `Brazzy365_Joel_Complete_Handover_15_Dec_2026.zip`,
   `SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026.zip`,
   `START_HERE.html`, `02_Implementation_and_Research` and combined patch bytes
   (expected patch SHA-256
   `406868765279f855f690c5f7fd011a4f44c403ea1be90836ac0dcf1df9a3a44c`) if still
   intended for reconciliation.
3. **P08:** supply authorized competitor fixture/tip evidence and pre-outcome
   roster, or record disposition to leave 0/300 open.
4. **AO 2027:** locate 2027 edition rulebook or confirm documented carry-forward
   decision; supply/authorize entry lists/draws/order-of-play ingestion; decide
   single budgeted API-Tennis `get_draw` probe; confirm provider rights.
5. **Research promotion:** no policy promotion is requested; any future
   promotion requires separate normal acceptance beyond these research results.

### 4.3 Independent third parties

Supply RFC3161/proofing timestamp or independent archive receipt, separate
backup custodian/restorer and independent forward receipt. Neither application
nor team can substitute for independence.

## 5. Updated concise message to Brian

> Brian - we completed the December 28 technical closure work on
> `review/dec28-final-readiness-closure` from accepted `358293f`. Production is
> still `ff810f04` under HALT, PR #459 and prior accepted revisions are
> untouched, and no production mutation or supplier traffic occurred.
>
> Manager: the frozen candidate was not changed (manifest
> `667c4edd...`, coefficients/floor/L2/quantum verified by refit). The scientific
> audit confirms no future/outcome leakage, earlier-only fit and threshold,
> 32 CV configurations/128 earlier-block fits disclosed, and later block not
> used for selection. `L2=1.0` was predeclared moderate shrinkage; `L2=0.01`
> showed 73.12% vs 72.43% earlier CV (+0.69 pts, higher in 3 folds, equal in 1),
> so we retained the frozen configuration rather than select the leaderboard
> maximum post hoc. P06 remains 275 selected / 40.74% coverage / 193 of 257 /
> 75.10% (Wilson 0.695-0.800), later 55/73 = 75.34%; equal-coverage k=275
> candidate 75.10% vs fixed-A1 top-275 73.15% and fallback top-275 73.93%. On
> the 67-fixture 2026-12-01 operational roster (not used for fitting/selection,
> previously inspected operationally, 61 completed/6 retired), the candidate
> selected 34 and went 27/34 = 79.41% (Wilson 0.632-0.897), with all cutoff
> checks passed; we treat that only as small supportive out-of-time evidence.
> No untouched independent population exists in retained data, so we prepared a
> version-bound 28-day protocol (`09376b91...`, boundary 2027-01-04) and did not
> activate it.
>
> A2: exact configurations/denominators for all eight variants are recorded.
> The earlier-only 48-policy selective gate (m1/s50/r50, confidence >=0.55)
> admits 67 of 81 recovered fixtures; recovered A2 accuracy is 61.90% (39/63)
> and the Manager research candidate becomes 271 selected / 40.15% coverage /
> 192 of 252 = 76.19% (earlier 76.37%, later 75.71%). This remains retrospective
> research; production A2 gates are unchanged and no original-time price
> conversion is claimed. A3: the 613 vs 607 insufficient-support discrepancy is
> fully explained by the six late-lock fixtures excluded from the 675-eligible
> denominator. Three predeclared agreement/ESS conditional rules improve
> matched-subset Brier by 0.0047-0.0068 but reduce the Manager candidate to
> 74.5-74.6% and add only one graded (incorrect) Manager v1 selection, so there
> is no defensible Manager improvement; A3 remains shadow/research and
> production is unchanged.
>
> Operationally, all 1,260 snapshot rows now have verified mapping provenance
> (0 unmapped/mismatch); 86 Dec1 ledger attempts are aggregate-only with no
> fixture/request key (not guessed to fixtures); 20/67 fixtures have raw odds
> (632 raw -> 1,260 normalized), 47 missing responses split into 4
> acquisition-attempt-not-proven and 43 never-selected-not-proof, zero pre-start
> parsing defects, one fixture with two post-start unmatched rows. Seven BET
> decisions are published and settled, but retained delivery events are 0
> (unavailable, not zero); evidence completeness improved while price-qualified
> volume stayed 1 with zero original-time executable prices. Commercial
> evaluation infrastructure (ROI/units/drawdown/streaks/odds/periods/execution/
> competitor) is implemented and verified only on controlled synthetic fixtures
> (profit -0.20, ROI -0.05), not presented as performance; P08 remains 0/300.
>
> C48 preflight template correctly blocks without written authority/fixture/
> receipt/budget, while a label-clearly synthetic control passes; we also ran
> isolated disposable-PostgreSQL synthetic rehearsals: private journey
> publication/delivery/settlement idempotency with one-sided/suspended/expired/
> HALT refusals, and automated acquisition pending->captured->BET->delivery->
> settlement (1/1/1). No live cycle is authorized. C72 hosted validator and
> exact readback/artifact/independent-backup/migration/restart/rollback
> procedure are prepared and fail-closed; no hosted mutation occurred. AO local
> readiness passes all 13 rehearsal scenarios and synthetic draw/lifecycle/
> settlement checks (first eligible 4 Jan, qualifying 10-16 Jan), while 2027
> rulebook, entries/draws, qualifying order of play, `get_draw` entitlement,
> provider rights and hosted delivery remain external; WTA remains out of the
> existing ATP/Challenger scope.
>
> We reconfirmed the Dec15 companion ZIPs/START_HERE/patch bytes are still
> missing and hashed the existing stronger equivalents. Exact-candidate CI
> (offline, focused lifecycle, full PostgreSQL, SCRAM, Chromium and wheel) is
> run on the pushed head, with exact commit/tree/test counts/wheel hash in the
> handoff. The only remaining blockers are the external authorities and
> independent parties listed in the handoff; no production action is requested
> without those specific approvals.

## 6. Non-claims and boundaries

- Manager/A2/A3 findings are historical or retrospective research, not
  independent prospective validation, deployed policy or profitability claims.
- Synthetic controlled fixtures and isolated local rehearsals are labelled
  synthetic and are not genuine external delivery or C48 closure.
- Missing acquisition evidence is not market unavailability; unavailable
  delivery receipts are not zero delivery; missing prices are null, not zero.
- No production connection, deployment, migration, restart, publication,
  supplier request, spend, credential change, policy activation or prospective
  study activation occurred.
