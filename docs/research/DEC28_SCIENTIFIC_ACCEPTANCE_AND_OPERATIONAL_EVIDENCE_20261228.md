# December 28 scientific acceptance, selective participation and operational evidence review

**Classification:** previously inspected historical research, retrospective
reconstruction, controlled synthetic infrastructure tests and local readiness
checks. Not independent prospective validation, not a production policy change,
not a commercial return claim and not live January evidence. Production remains
`ff810f04d725fe7c98ddf246c6e847ad29778d84` under HALT. The accepted predecessor
`358293fd29ca550de2a161a890e0b626986427f6` (tree
`fda06a9755a6a786ffe951ae3aa9564de38c1a8a`), earlier accepted revisions and PR
#459 were not modified. No production write, deployment, migration,
publication, supplier request, spend, credential rotation or study activation
occurred.

New source code for this successor is bound at
`833959383e3fc3df86c1ed590a089888a1791153` / tree
`b7f303300b96628d38c4bd553a8ba34f6d2451db`; the final documentation/evidence
commit and exact-candidate CI receipts are reported in the final handoff.

## 1. Frozen Manager scientific acceptance (Priority 1)

### 1.1 Exact freeze

Frozen configuration remains exactly:

- Version `MANAGER_RESEARCH_EVIDENCE_WEIGHTED_V1`
- Features `[logit_a1, a2_active * (logit_a2 - logit_a1)]`, no intercept
- Coefficients `(0.7859524435561616, 0.3828800022542088)`
- Selection floor `Decimal("0.636272")`
- Ridge `L2 = 1.0`
- Six-decimal quantization `0.000001`
- Earlier-only fit, earlier-only threshold rule, exact swap parity

Manifest:
`docs/research/evidence/dec28_manager_frozen_manifest_20261228.json`
(manifest SHA-256
`667c4edd84e7467d94982a67e28a57fe3be42418db63c6dd035c0d28945650bd`,
source commit `8339593...`). The manifest separately binds hashes of the
manager source files and byte-bound P06 inputs. The candidate was **not**
altered.

### 1.2 Leakage and repeated-inspection audit

| Audit item | Result |
|---|---|
| Features use original first-issue A1/A2 probabilities only | yes; no outcome/future feature |
| Fit population | earlier P06 completed block only (`lock < 2026-11-14T00:00:00Z`) |
| Threshold fitted on | earlier P06 block under declared rule |
| Later block used for fit/threshold | **false** |
| Refit equals frozen coefficients | **true** |
| Floor equals declared rule | **true** |
| Player-swap parity | exact |
| Repeated historical inspection | P06 inspected across Dec 17/18/22 cycles; later block previously seen in aggregate |
| Independent validation available | **false** |

The earlier-block chronological CV evaluated **8 families × 4 ridge values ×
4 folds = 32 grid configurations and 128 model fits**, with threshold selection
inside each training fold. This multiplicity is disclosed, not hidden.

### 1.3 Why `L2=1.0` was retained when `L2=0.01` had slightly higher CV

`L2=1.0` was the predeclared moderate-ridge value for the two-feature
parity-invariant family, intended to shrink coefficients on the small earlier
block and avoid winner's-curse selection from an inspected leaderboard.

| Earlier-block CV row | Accuracy | Coverage | Correct/graded | Fold accuracies |
|---|---:|---:|---:|---|
| `a1_a2_diff`, `L2=0.01` (nominal leader) | 73.12% | 41.00% | 136/186 | 72.00, 77.27, 70.00, 73.81% |
| `a1_a2_diff`, `L2=1.0` (frozen) | 72.43% | 40.80% | 134/185 | 70.59, 77.27, 69.39, 73.17% |

The nominal difference is `+0.69` percentage points (best minus frozen); the
best row was higher in 3 folds and equal in 1. It is within ordinary small-fold
variability, and choosing it after inspecting the grid would add selection bias.
The frozen candidate was therefore not altered. This is an explicit
conservative choice, not a claim that `L2=1.0` was empirically superior on CV.

### 1.4 Evaluation, uncertainty, calibration and equal coverage

P06 population: 675 eligible / 624 completed; earlier 478/448; later 197/176.

| Arm | Selected / coverage | Graded / correct / accuracy | Wilson 95% | Brier | Log loss |
|---|---:|---:|---|---:|---:|
| Actual Manager v1 | 138 / 20.44% | 128 / 82 / 64.06% | 0.555-0.719 | 0.23632 | 0.66436 |
| Fixed A1 threshold | 294 / 43.56% | 275 / 201 / 73.09% | 0.676-0.780 | 0.20153 | 0.60151 |
| Fixed raw A1/A2 fallback | 311 / 46.07% | 290 / 213 / 73.45% | 0.681-0.782 | 0.19350 | 0.57543 |
| **Frozen research candidate** | **275 / 40.74%** | **257 / 193 / 75.10%** | **0.695-0.800** | **0.18718** | **0.56069** |

- All-block accuracy bootstrap 95% CI `[0.696498, 0.801556]`; Wilson 95%
  `[0.694666, 0.799887]`.
- Later block: 81 selected (41.12%), 73 graded, 55 correct (75.34%), Wilson
  `[0.643556, 0.837955]`.
- Four chronological blocks: selected 69/71/70/65; accuracy
  75.38%/75.00%/73.13%/77.19%; coverage 41.07%/42.01%/41.42%/38.46%.
- Probability-quality Brier on all 624 completed is 0.222705 / log loss 0.635797
  vs raw fallback 0.223325 / 0.637729; bootstrap Brier interval for the candidate
  probability on completed fixtures is `[0.212559, 0.233063]`.
- Equal coverage at `k=275`: candidate **193/257 = 75.10%**, fixed-A1 top-275
  **188/257 = 73.15%**, fallback top-275 **190/257 = 73.93%**, actual Manager
  82/128 = 64.06%.
- Paired all-completed accuracy differences (treating unselected as not correct,
  so they also reflect coverage): candidate minus fixed A1 `-0.01282`, 95% CI
  `[-0.03846, +0.01282]`; candidate minus raw fallback `-0.03205`, 95% CI
  `[-0.04808, -0.01763]`. These are not equal-coverage accuracy deltas; the
  equal-coverage table above is the appropriate selection comparison.
- Selected calibration: 0.6-0.7 bin 129 fixtures, 72.09% observed vs 66.34%
  mean confidence (gap -5.75 pts); 0.7-0.8 96 fixtures, 77.08% vs 74.35% (gap
  -2.73 pts); 0.8-0.9 28 fixtures, 82.14% vs 83.57% (gap +1.42 pts);
  0.9-1.01 only 4 fixtures, 75% vs 91.2% (gap +16.2 pts, tiny sample).
  At 0.5-0.6 there are no selected fixtures because the floor is 0.636272.

### 1.5 Out-of-time operational cohort and independent-population status

The 67-fixture `2026-12-01` operational roster was **not used to fit or select**
the candidate and all 67 first predictions passed the 30-minute cutoff check
(`cutoff_boundary_problems = []`). Outcome statuses: 61 COMPLETED, 6 RETIRED.

| Arm on 67-fixture roster | Selected / coverage | Graded / correct / accuracy | Wilson 95% |
|---|---:|---:|---|
| Frozen research candidate | 34 / 50.75% | 34 / 27 / **79.41%** | 0.632-0.897 |
| All A1 | 67 / 100% | 61 / 39 / 63.93% | 0.514-0.748 |
| All A2 | 36 / 53.73% | 32 / 24 / 75.00% | 0.579-0.867 |

This is small, previously inspected for operational conversion, and **not
independent prospective validation**; it is supportive out-of-time evidence
only.

No untouched authorized evaluation population was found in the searched fixed
P06 export, prior 656/599 comparator, retained snapshot or supplied archives.
A version-bound prospective protocol was therefore prepared and **not
activated**:
`docs/research/evidence/dec28_manager_prospective_protocol_20261228.json`
(protocol SHA-256
`09376b91b3acffcf8cd9e87c9712a249b4e4d680ae6cdd6a8ac208ed919a5cfc`,
status `PREPARED_NOT_ACTIVATED`, freeze boundary `2027-01-04T00:00:00Z`,
28-day window plus 7-day settlement grace, no refit/floor change, external
attestation null).

## 2. Selective Agent 2 integration (Priority 2)

All results are retrospective snapshot reconstructions, never original-issued
P06 predictions. Production A2 gates are unchanged.

| Variant config | Issued / coverage | Graded / correct / accuracy | Recovered / completed / correct / rec acc | Remaining abstained | Candidate after selected / acc |
|---|---:|---:|---|---:|---|
| unknown surface overall fallback (production minimums preserved) | 540 / 80.00% | 500 / 302 / 60.40% | 19 / 16 / 10 / 62.50% | 135 | 270 / 75.10% |
| combined surface + sparse m1/s50/r50 | 601 / 89.04% | 558 / 338 / 60.57% | 80 / 74 / 46 / 62.16% | 74 | 268 / 76.00% |
| sparse m1/s20/r20 | 586 / 86.81% | 545 / 331 / 60.73% | 65 / 61 / 39 / 63.93% | 89 | 277 / 75.88% |
| sparse m1/s50/r50 | 579 / 85.78% | 539 / 326 / 60.48% | 58 / 55 / 34 / 61.82% | 96 | 275 / 75.78% |
| sparse m1/s100/r100 | 560 / 82.96% | 521 / 314 / 60.27% | 39 / 37 / 22 / 59.46% | 115 | 274 / 76.08% |
| sparse m2/s50/r50 | 566 / 83.85% | 527 / 318 / 60.34% | 45 / 43 / 26 / 60.47% | 109 | 275 / 76.17% |
| sparse m2/s100/r100 | 560 / 82.96% | 521 / 314 / 60.27% | 39 / 37 / 22 / 59.46% | 115 | 274 / 76.08% |
| sparse m3/s100/r100 | 550 / 81.48% | 511 / 307 / 60.08% | 29 / 27 / 15 / 55.56% | 125 | 275 / 75.78% |

All variants preserve the original 521 issued predictions (never lost).

A small **48-policy development grid** was evaluated on the **earlier block
only** using the combined surface+sparse base variant. The selected/frozen
research participation policy is:

- `min_matches = 1`, `min_service_points = 50`, `min_return_points = 50`
- `min_confidence = 0.55`
- `max_spread = None`, `require_a1_agreement = False`

It admits 67 of 81 recovered candidates; 14 fail the confidence gate. Exact
outcomes:

| Split | Recovered / completed / correct / accuracy | Manager research candidate selected / graded / correct / accuracy |
|---|---|---:|
| Earlier | 38 / 37 / 22 / 59.46% | 192 / 182 / 139 / 76.37% |
| All | 67 / 63 / 39 / 61.90% | 271 / 252 / 192 / **76.19%** (coverage 40.15%) |
| Later | 29 / 26 / 17 / 65.38% | 79 / 70 / 53 / 75.71% |

Other grid rows around the selected policy are close (earlier accuracy
75.96-76.37%), so this should be treated as a small development-only research
result, not a promoted threshold. The policy and all grid configs are in
`docs/research/evidence/dec28_a2_selective_policy_20261228.json` (checks pass).
Price-qualified incremental conversion remains `null` because original-time
P06 prices are absent.

## 3. Agent 3 conditional contribution and 607 vs 613 reconciliation (Priority 3)

### 3.1 Denominator reconciliation

The discrepancy is fully explained by the 30-minute eligibility screen:

- Full 681-row roster: `INSUFFICIENT_MATCHUP_SUPPORT 613`,
  `UNKNOWN_SURFACE 65`, `WEAK_SIGNAL 3`.
- Eligible 675-row population: `INSUFFICIENT_MATCHUP_SUPPORT 607`,
  `UNKNOWN_SURFACE 65`, `WEAK_SIGNAL 3`.
- Six excluded late-lock fixtures are all `INSUFFICIENT_MATCHUP_SUPPORT`
  (fixtures 133490, 133505, 133723, 133729, 133730, 133748; all Challenger,
  locked after the 30-minute pre-match cutoff). No unexplained difference
  remains.

### 3.2 Predeclared conditional shadow rules

No new P06 threshold search was performed. Three predeclared scientific rules
were evaluated on the conservative and unknown-surface-allowed soft-network
reconstructions (earlier-block calibration slopes 4.309692 and 3.828259):
A3 only participates when its side agrees with A1; weight is either fixed 0.5 or
Kish-ESS shrinkage `ess / (ess + 8)` / `(ess + 4)`, capped at 0.5.

| Variant / policy | Used / completed | A1 Brier on used | Blend Brier | Brier delta | Log-loss delta | Manager candidate before -> after | Manager v1 added correct/graded |
|---|---:|---:|---:|---:|---:|---|---:|
| conservative / equal weight | 62 / 57 | 0.206268 | 0.200020 | -0.006247 | -0.024476 | 275/75.10% -> 269/74.50% | 0 / 1 |
| conservative / ESS k8 | 62 / 57 | 0.206268 | 0.199501 | -0.006767 | -0.026150 | 275/75.10% -> 270/74.60% | 0 / 1 |
| conservative / ESS k4 | 62 / 57 | 0.206268 | 0.200039 | -0.006228 | -0.024396 | 275/75.10% -> 269/74.50% | 0 / 1 |
| unknown-surface allowed / equal | 87 / 80 | 0.204025 | 0.199291 | -0.004734 | -0.022665 | 275/75.10% -> 265/74.60% | 0 / 1 |
| unknown-surface allowed / ESS k8 | 87 / 80 | 0.204025 | 0.198533 | -0.005492 | -0.024767 | 275/75.10% -> 266/74.60% | 0 / 1 |
| unknown-surface allowed / ESS k4 | 87 / 80 | 0.204025 | 0.199240 | -0.004786 | -0.022761 | 275/75.10% -> 265/74.60% | 0 / 1 |

Conditional A3 improves matched probability Brier/log loss on the small subset
where it agrees with A1, but **every rule reduces Manager research-candidate
accuracy** and adds only one graded (incorrect) Manager v1 selection. There is
no defensible Manager improvement; A3 remains research/shadow only, production
A3 is unchanged and abstention is preserved. Evidence:
`docs/research/evidence/dec28_a3_conditional_and_denominator_20261228.json`.

## 4. Brian package reconciliation and operational evidence (Priorities 4-5)

### 4.1 Package search/reconciliation

Expanded bounded search (private-evidence, brian-handover, worktrees,
Downloads, Desktop, Documents, OneDrive and temp workspace; depth 5) again
found the December 15 companion ZIPs, `START_HERE.html`,
`02_Implementation_and_Research` and combined operational repair patch
**missing**; SHA-256 for the expected patch remains
`406868765279f855f690c5f7fd011a4f44c403ea1be90836ac0dcf1df9a3a44c`. The two
P06 graph replay exports contain only roster/issues/grades plus graph files.
The snapshot `private_agent2_input_evidence` has 346 rows from runs 3355-3400
only, with `0/124` P06 runs.

File-level equivalents already present (hashed in
`docs/operations/evidence/dec28_brian_package_reconciliation_20261228.json`):
combined operational repair equivalents (`oddspapi.py`, `oddspapi_odds.py`,
`batch.py`, `pending_acquisition_review.py` and their focused tests); original
forecast capture bridge (`original_forecast_export.py`,
`genuine_forecast_evidence.py`, `approved_preissue_collection.py` and tests);
A2 diagnostic/research tools; coverage research scripts and ledgers. No unseen
package bytes were invented and no duplicate weaker implementation was added.

### 4.2 Operational evidence accountability

Retained 67-fixture roster audit (`dec28_operational_evidence_audit_20261228.json`,
checks pass):

- **Mapping provenance:** all 1,260 normalized snapshot rows have a mapping ID
  and effective mapping identity (`mapped_rows=1260`, `unmapped=0`,
  `class_mismatch=0`; bookmakers `1XBET:OFFERED`, `BET365:OFFERED`,
  `PINNACLE:SHARP`; 18 provider mapping rows).
- **Request-to-fixture correlation:** 86 ledger attempts on Dec 1 are aggregate
  only; 0 explicit common keys; raw observations have 632 `provider_response_id`
  values and 0 `provider_request_id`/fixture keys, while the legacy ledger has
  no response-id/fixture key. Correctly classified
  `AGGREGATE_ONLY_NOT_FIXTURE_LINKABLE`; no fixture was assigned by timestamp
  guessing.
- **Missing response classes:** 20 fixtures with raw observations (632 raw rows
  -> 1,260 normalized), 47 without retained raw responses split into 4
  `NO_RAW_RESPONSE_ACQUISITION_ATTEMPT_NOT_PROVEN` (manager-ever-selected) and
  43 `NO_RAW_RESPONSE_NEVER_SELECTED_NOT_ACQUISITION_PROOF`; zero pre-start
  parsing/mapping defects; one fixture with 2 post-start unmatched rows only.
- **Negative evidence contract:** `REQUESTED_BOOK_ABSENT` is valid only with a
  successful covering response, returned rows and requested-book absence;
  HTTP 404/empty/unknown responses are rejected as proof of absence. Existing
  runtime tests cover cached negative evidence and warm-fixture omission.
- **Delivery/settlement correlation:** 2,469 decision rows across 67 fixtures
  include 7 BET decisions (all published); 7 settlements exist, 0 retained
  delivery events (unavailable evidence, not zero delivery). Correlation maps
  by match_id to BET decisions and flags the 7 settled-without-retained-delivery-
  receipt decisions explicitly.
- **Completeness vs volume:** classification/accounting completeness improved,
  but price-qualified selection volume is unchanged (`before=1`, `after=1`,
  `delta=0`; 0 original-time executable price pairs). Missing acquisition
  evidence is never called market unavailability.

## 5. Commercial infrastructure and C48/C72/AO readiness (Priorities 6-9)

### 5.1 Commercial evaluation

Implemented and tested flat-stake ROI, units risked/returned, drawdown, losing
and winning streaks, odds distribution bins, period breakdown, execution/
settlement reconciliation and competitor-arm comparison
(`commercial_evaluation.py`, `tests/test_dec28_commercial_evaluation.py`).

Genuine P06 commercial status remains `UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES`
with every metric `null` (not zero). Controlled synthetic fixtures verify the
arithmetic (`profit -0.20`, ROI `-0.05`, max losing streak 2, positive drawdown,
synthetic competitor comparison common=3 not P08 300) and are explicitly
labelled `CONTROLLED_SYNTHETIC_FIXTURES_NOT_REAL_PERFORMANCE`. P08 remains
0/300 and blocked external. Evidence:
`docs/research/evidence/dec28_commercial_evaluation_20261228.json`.

### 5.2 C48 private forward-cycle readiness

`docs/operations/DEC28_C48_PRIVATE_CYCLE_READINESS_20261228.md` and
`dec28_c48_private_cycle_readiness_20261228.json`:

- Fail-closed preflight validator (`forward_acceptance_preflight.py`) checks
  written authorization, fixture identity/scope/main-draw/not-previously-used,
  exact candidate artifact and model/policy revisions, existing entitlement only,
  request ceiling (max 6), monthly budget/reserve, >=90-minute lead, HALT active,
  public publication forbidden, independent receipt plan, expected receipts,
  stop conditions and rollback steps.
- Unpopulated template is blocked (expected). Synthetic complete control passes
  but is clearly labelled synthetic and `live_cycle_authorized=false`.
- Executed isolated local rehearsals on disposable loopback PostgreSQL 18
  (`dec28_isolated_rehearsals_20261228.json`):
  - private journey: real pipeline consensus, admissible two-sided price,
    1 published row, idempotent second publication, delivery message 1 with
    0 duplicates and idempotent retry, settlement WON first=1/second=0;
    one-sided, other-side-suspended, expired-offer and HALT publication
    containment all refused with published rows remaining 1;
  - automated acquisition rehearsal: cycle 1 supplier returned nothing -> 1
    durable pending and 0 odds snapshots; cycle 2 new connection supplier pair
    -> 2 odds snapshots, market BET qualified 1 at `2.050000`, 1 publication,
    delivery states PENDING->DELIVERY_UNCERTAIN->DELIVERED with 1 message and
    0 duplicates, settlement first=1/second=0, reporting 1/1/1.
  These are synthetic supplier rehearsals, not genuine external delivery or C48
  closure.

### 5.3 C72 hosted acceptance preparation

`docs/operations/DEC28_C72_HOSTED_ACCEPTANCE_PREFLIGHT_20261228.md` and
`dec28_c72_hosted_acceptance_preflight_20261228.json`:

- Fail-closed manifest validator covers current production revision readback
  (`ff810f04`), fresh HALT 1/ENABLE 0 baseline, candidate wheel SHA-256 and
  clean artifact verification, ordered migration plan `0030`-`0032` with
  checksums and runtime-object preservation, independent backup custody
  (non-deploying producer, separate key, second-party isolated PG18 restore of
  69 tables/48 sequences, signed receipt), runner pause/no in-flight work,
  dashboard health check, credential isolation, no credential rotation, no
  policy activation, HALT/no-publication postconditions, rollback to `ff810f04`
  with criteria/steps/evidence, and post-release acceptance evidence list.
- Template blocked as expected; synthetic validator control passes;
  `production_mutation_performed=false`, `execution_authorized=false`.
- No production connection, migration, restart, deployment or credential change
  occurred.

### 5.4 Australian Open 2027 readiness

`docs/research/DEC28_AO_OPERATIONAL_READINESS_20261228.md` and evidence JSON:

- Scope validated: first eligible date **2027-01-04**; qualifying window
  **2027-01-10..16**; AO main draw BO5, qualifying BO3 separate and not
  forecast-enabled; readiness boundary passes before 2027-01-04 and fails closed
  at the boundary.
- Existing January rehearsal: 13 scenarios, all passed/as expected, with one
  preserved blocked scenario (`LUCKY_LOSER_REQUIRES_DRAW_DIFF`); unknowns remain
  `ao_2027_edition_rulebook=NOT_LOCATED`, entries/draws not published,
  qualifying exact first match unknown, draw entitlement unverified.
- Synthetic draw diff detects participant replacement, declared lucky loser and
  reschedule without promoting actual 2027 draw; fixture lifecycle retains
  original start through reschedule/cancellation; settlement maps
  WON/LOST/VOID/VOID/CANCELLED correctly; no universal January penalty.
- WTA remains outside the repository's existing authorized ATP/Challenger scope;
  no WTA entitlement or fixture is invented.
- External blockers retained: 2027 rulebook/carry-forward decision, official
  entry lists/draws, qualifying order of play, API-Tennis `get_draw` entitlement
  (no call made), provider rights for January, hosted/private delivery
  authority.

## 6. Reproduction commands

All new scripts accept `--check` and zero-problem output; evidence files are
aggregate/hash-only with no raw player names or provider payloads.

```powershell
python ops/validation/dec28_manager_scientific_acceptance.py --p06-dir <P06> ^
  --source-commit <code-sha> --source-tree <code-tree> ^
  --product-account-csv <roster-csv> --dsn <loopback-snapshot> ^
  --out-json docs/research/evidence/dec28_manager_scientific_acceptance_20261228.json ^
  --out-markdown docs/research/DEC28_MANAGER_SCIENTIFIC_ACCEPTANCE_20261228.md ^
  --out-manifest-json docs/research/evidence/dec28_manager_frozen_manifest_20261228.json ^
  --out-protocol-json docs/research/evidence/dec28_manager_prospective_protocol_20261228.json --check
python ops/validation/dec28_a2_selective_policy.py --dsn <loopback-snapshot> --p06-dir <P06> ^
  --out-json docs/research/evidence/dec28_a2_selective_policy_20261228.json ^
  --out-markdown docs/research/DEC28_A2_SELECTIVE_POLICY_20261228.md --check
python ops/validation/dec28_a3_conditional_audit.py --dsn <loopback-snapshot> --p06-dir <P06> ^
  --out-json docs/research/evidence/dec28_a3_conditional_and_denominator_20261228.json ^
  --out-markdown docs/research/DEC28_A3_CONDITIONAL_AND_DENOMINATOR_20261228.md --check
python ops/validation/dec28_operational_evidence_audit.py --dsn <loopback-snapshot> ^
  --product-account-csv <roster-csv> ^
  --out-json docs/research/evidence/dec28_operational_evidence_audit_20261228.json ^
  --out-markdown docs/research/DEC28_OPERATIONAL_EVIDENCE_AUDIT_20261228.md --check
python ops/validation/dec28_commercial_evaluation.py ^
  --crosswalk-json docs/research/evidence/dec17_original_price_crosswalk_20261217.json ^
  --out-json docs/research/evidence/dec28_commercial_evaluation_20261228.json ^
  --out-markdown docs/research/DEC28_COMMERCIAL_EVALUATION_INFRASTRUCTURE_20261228.md --check
python ops/validation/dec22_missing_evidence_reconciliation.py --root <supplied-root> ... ^
  --dsn <loopback-snapshot> --p06-issues <P06>/issues.jsonl ^
  --out-json docs/operations/evidence/dec28_missing_evidence_reconciliation_20261228.json ^
  --out-markdown docs/operations/DEC28_MISSING_EVIDENCE_RECONCILIATION_20261228.md --check
python ops/validation/dec28_brian_package_reconciliation.py ^
  --missing-evidence-json docs/operations/evidence/dec28_missing_evidence_reconciliation_20261228.json ^
  --out-json docs/operations/evidence/dec28_brian_package_reconciliation_20261228.json ^
  --out-markdown docs/operations/DEC28_BRIAN_PACKAGE_RECONCILIATION_20261228.md --check
python ops/validation/dec28_c48_private_cycle_readiness.py --candidate-commit <code-sha> ^
  --candidate-tree <code-tree> --out-json <json> --out-markdown <md> --check
python ops/validation/dec28_c72_hosted_preflight.py --candidate-commit <code-sha> ^
  --candidate-tree <code-tree> --out-json <json> --out-markdown <md> --check
python ops/validation/dec28_ao_readiness_audit.py --out-json <json> --out-markdown <md> --check
```
