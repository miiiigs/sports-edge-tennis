# December 22 integrated performance, availability and evidence recovery review

**Classification:** previously inspected historical research, retrospective
reconstruction and operational reconciliation. Not prospective evidence, not an
independent validation, not a production policy change, not the live Manager
and not a commercial return claim. Production remains
`ff810f04d725fe7c98ddf246c6e847ad29778d84` under HALT; the immutable accepted
predecessor `839911253edbfbe26e6f2bdcdb5166dc0ae64927` and PR #459 were not
modified. No supplier request, production write, migration, publication,
deployment, credential change or study activation occurred.

Machine-readable evidence and scripts:

| Topic | Evidence JSON | Script / test |
|---|---|---|
| Manager research candidate | `docs/research/evidence/dec22_manager_research_candidate_20261222.json` | `ops/validation/dec22_manager_research_candidate.py`; `src/sports_edge_tennis/validation/manager_research_candidate.py`; `tests/test_dec22_manager_research_candidate.py` |
| Agent 2 availability | `docs/research/evidence/dec22_a2_research_availability_20261222.json` | `ops/validation/dec22_a2_research.py`; `src/sports_edge_tennis/validation/agent2_research_availability.py`; `tests/test_dec22_a2_availability.py` |
| Agent 3 soft network | `docs/research/evidence/dec22_a3_research_soft_network_20261222.json` | `ops/validation/dec22_a3_research.py`; `src/sports_edge_tennis/validation/agent3_research_soft_network.py`; `tests/test_dec22_a3_soft_network.py` |
| Operational conversion audit | `docs/research/evidence/dec22_operational_conversion_audit_20261222.json` | `ops/validation/dec22_operational_conversion_audit.py`; `tests/test_dec22_operational_conversion_audit.py` |
| Enriched operational ledger | `docs/research/evidence/dec22_fixture_conversion_ledger_product_enriched_20261222.json` | `ops/validation/dec18_fixture_conversion_ledger.py --enrichment-json ...`; `tests/test_dec22_operational_conversion_audit.py` |
| Missing evidence reconciliation | `docs/operations/evidence/dec22_missing_evidence_reconciliation_20261222.json` | `ops/validation/dec22_missing_evidence_reconciliation.py`; `tests/test_dec22_missing_evidence_reconciliation.py` |

Generated Markdown tables are alongside this narrative:
`DEC22_MANAGER_RESEARCH_CANDIDATE_20261222.md`,
`DEC22_A2_AVAILABILITY_RESEARCH_20261222.md`,
`DEC22_A3_SOFT_NETWORK_RESEARCH_20261222.md`,
`DEC22_OPERATIONAL_CONVERSION_AUDIT_20261222.md`,
`DEC22_FIXTURE_CONVERSION_LEDGER_PRODUCT_ENRICHED_20261222.md`, and
`docs/operations/DEC22_MISSING_EVIDENCE_RECONCILIATION_20261222.md`.

## 1. Data identity and populations

The P06 inputs were hash-verified before use: `roster.jsonl`
`01e85039548e570309b9e25114c05e6a2286caa751de44ee364b579951566b2b`,
`issues.jsonl`
`53283010f1ac2f02d3fe5b28284d7691bc5721aacc6a8465b153d4c4e8ae0e59`, and
`grades.jsonl`
`d360f2ba3597cbae393f2d47b922d47897189b245ab4558a2907863e667eeeb9`.
The fixed P06 roster is 681 fixtures; the 30-minute pre-match screen leaves
**675 eligible / 624 completed**. Historical split before
`2026-11-14T00:00:00Z`: **478 eligible / 448 completed**; later block:
**197 eligible / 176 completed**. Both blocks are previously inspected
historical development; the later block is **not independent validation**.

The operational snapshot is the retained read-only local PostgreSQL copy
through 2026-12-13 and the fixed 67-fixture product-account roster CSV (SHA-256
`a0f471b094d747e4358fe090af5006812b6000f8f0a66905f4ee425c5e984f65`). All
database scripts set `default_transaction_read_only=on` and restrict connections
to loopback snapshot databases.

## 2. Manager research candidate

Frozen candidate `MANAGER_RESEARCH_EVIDENCE_WEIGHTED_V1`:

- Features `[logit_a1, a2_active * (logit_a2 - logit_a1)]`; no intercept, so
  player-swap parity is exact.
- Coefficients `(0.7859524435561616, 0.3828800022542088)`, fitted by ridge
  logistic regression (`L2=1.0`) on the **earlier completed block only** and
  re-fit verified in the script.
- Selection floor `0.636272` from the declared rule
  `MAX_EARLIER_ACCURACY_SUBJECT_TO_40_50_COVERAGE`, quantized to six decimals.
- The full chronological CV leaderboard on the earlier block is disclosed. The
  predeclared moderate-ridge `a1_a2_diff` (`L2=1.0`) row has CV accuracy
  72.43% at 40.80% coverage (134/185); the top leaderboard row `L2=0.01` has
  73.12% at 41.00% coverage (136/186). The frozen choice was not tuned on the
  later block.

| Arm (675 eligible / 624 completed) | Selected (coverage) | Graded / correct | Accuracy | Wilson 95% | Brier | Log loss |
|---|---:|---:|---:|---|---:|---:|
| Actual original Manager v1 | 138 (20.44%) | 128 / 82 | 64.06% | 0.555-0.719 | 0.23632 | 0.66436 |
| Fixed A1 threshold (research) | 294 (43.56%) | 275 / 201 | 73.09% | 0.676-0.780 | 0.20153 | 0.60151 |
| Fixed raw A1/A2 fallback (research) | 311 (46.07%) | 290 / 213 | 73.45% | 0.681-0.782 | 0.19350 | 0.57543 |
| **Research Manager evidence-weighted v1** | **275 (40.74%)** | **257 / 193** | **75.10%** | 0.695-0.800 | **0.18718** | **0.56069** |

Earlier block: 194 selected (40.59%), 184 graded, 138 correct, 75.00%.
Later block: 81 selected (41.12%), 73 graded, 55 correct, **75.34%**.
Four chronological blocks selected 69/71/70/65 with accuracy
75.38%/75.00%/73.13%/77.19%; coverage range 3.55 points and accuracy range
4.06 points.

Probability quality on all 624 completed eligible fixtures: candidate Brier
0.222705 / log loss 0.635797 / 400 correct directions vs raw A1/A2 fallback
0.223325 / 0.637729 / 400, original A1 0.229616 / 0.655024 / 397, and original
A2 (484 completed issued) 0.235795 / 0.661639 / 292. Later-block completed
(176): candidate Brier 0.217350 / log loss 0.624777 / direction 67.61% vs
original A1 0.220113 / 0.636840 / 65.91%.

Membership: candidate vs actual Manager shares 43 fixtures (40 completed, 26
correct each); candidate-only 232 (217 completed, 167 correct); Manager-only
95 (88 completed, 56 correct). Candidate vs fixed A1 shares 233 (217 completed,
165 vs 164 correct); candidate-only 42 (40 completed, 28 correct); A1-only 61
(58 completed, 37 correct). Candidate vs raw fallback shares 272 (254 completed,
190 correct each); candidate-only 3 (all 3 correct); fallback-only 39 (36
completed, 23 correct). Candidate selection is not a side re-fit of the
fallback; it excludes lower-confidence fallback fixtures while retaining higher
accuracy.

The historical objective (approximately 72-75% graded accuracy at 40-50%
coverage) is met on this previously inspected historical population. **This is
not a promotion, live Manager accuracy or prospective claim**; production
Manager policy remains unchanged.

## 3. Agent 2 availability research (retrospective)

Original P06 A2: 521/675 issued (77.19%), 484 graded, 292 correct (60.33%),
Brier 0.235795, log loss 0.661639; 154 eligible abstentions.

Because original P06 request bytes are absent, a retrospective reconstruction
was built from retained point-in-time snapshot history (133,889 observation rows
loaded; 681 target metadata rows). It reproduced original status/reason on 680 of
681 rows (one mismatch: original PREDICTED vs reconstructed ABSTAINED
INSUFFICIENT_HISTORY); 525 predicted rows were comparable, 354/525 (67.4%)
matched stored confidence within `1e-6`, median absolute difference 0.0, maximum
0.084849. Every research variant uses this reconstruction only for fixtures the
original P06 A2 abstained on.

| Variant | A2 issued (of 675) | Recovered / completed | Recovered correct / accuracy | A1 accuracy on same recovered | Remaining abstained | Manager v1 added correct/graded | Manager candidate selected / accuracy before -> after |
|---|---:|---:|---:|---:|---:|---:|---|
| Unknown-surface overall fallback (standard minimums) | 540 | 19 / 16 | 10 / 62.50% | 56.25% | 135 | 1 / 1 | 275 / 75.10% -> 270 / 75.10% |
| Sparse `m1_s50_r50` | 579 | 58 / 55 | 34 / 61.82% | 72.73% | 96 | 5 / 7 | 275 / 75.10% -> 275 / 75.78% |
| Combined surface + sparse | 601 | 80 / 74 | 46 / 62.16% | 67.57% | 74 | 6 / 8 | 275 / 75.10% -> 268 / 76.00% |
| Sparse `m1_s20_r20` (least conservative) | 586 | 65 / 61 | 39 / 63.93% | 73.77% | 89 | 5 / 8 | 275 / 75.10% -> 277 / 75.88% |
| Sparse `m1_s100_r100` / `m2_s100_r100` | 560 | 39 / 37 | 22 / 59.46% | 72.97% | 115 | 3 / 5 | 274 / 76.08% |
| Sparse `m2_s50_r50` | 566 | 45 / 43 | 26 / 60.47% | 74.42% | 109 | 4 / 6 | 275 / 76.17% |
| Sparse `m3_s100_r100` | 550 | 29 / 27 | 15 / 55.56% | 77.78% | 125 | 1 / 3 | 275 / 75.78% |

All A2 variants preserve the original issued predictions (zero lost), preserve
scoring-rule/PIT abstentions and still abstain on 74-135 of 675 fixtures. The
surface-unknown fallback recovers 19 fixtures where overall history already
meets production minimums; sparse variants add conservative support gates.
Recovered A2 accuracy is 55.6-63.9%, and on sparse recoveries A1 is generally
more accurate (72.7-77.8% vs 55.6-63.9%), which explains the small Manager
effect. Manager research-candidate accuracy changes only modestly (and selected
count can fall because including A2 shifts combined probabilities); no variant
is promoted. Price-qualified incremental conversion is `null`: no original-time
executable P06 prices exist, so commercial conversion increment is unmeasurable,
not zero.

The production A2 gate and thresholds are unchanged. This is **not** genuine
original-time recovery, and the retrospective reconstruction is labelled as such
in the evidence JSON.

## 4. Agent 3 soft common-opponent research

Production P06 A3 abstained on every fixture. The A3 snapshot records 681
roster reason rows: 613 `INSUFFICIENT_MATCHUP_SUPPORT`, 65 `UNKNOWN_SURFACE`, 3
`WEAK_SIGNAL`; all 675 eligible fixtures abstained.

A transparent soft common-opponent network was built from 128,253 visible
completed historical matches (recency half-life 730 days, lookback 1,460 days,
0.65 cross-surface weight, opponent-strength residual, Kish effective sample
size, neutral shrinkage and confidence floor). Variants issued predictions on
70-99 of 675 fixtures (10.4-14.7%):

| Variant | A3 issued | A3 accuracy | A3 Brier | A3 log loss | A1 Brier on same | Equal-blend Brier delta | Manager v1 added correct/graded |
|---|---:|---:|---:|---:|---:|---:|---:|
| Conservative edge 0.50 / 2 shared / ESS 1 | 70 | 70.77% | 0.23525 | 0.66358 | 0.21419 | +0.000236 (worse) | 0 / 0 |
| Conservative, unknown surface allowed | 95 | 71.59% | 0.23446 | 0.66201 | 0.21008 | -0.000091 (negligible) | 0 / 0 |
| Relaxed edge 0.25 / 2 shared / ESS 1 | 99 | 75.00% | 0.23120 | 0.65546 | 0.20402 | +0.003103 (worse) | 1 / 1 |
| Strict edge 0.50 / 3 shared / ESS 2 | 70 | 70.77% | 0.23525 | 0.66358 | 0.21419 | +0.000236 (worse) | 0 / 0 |

A one-parameter logistic scale fitted on the earlier block only changes the
picture for probability quality on the issued subset: calibrated A3 Brier is
0.21010 / 0.20868 / 0.18900 vs A1 0.21419 / 0.21008 / 0.20402 on the same
completed issued fixtures (calibrated blend Brier deltas -0.00799 / -0.00618 /
-0.01299; log-loss deltas -0.02675 / -0.02456 / -0.04111). However, when that
calibrated A3 blend replaces A1 in the **Manager research candidate**, selected
count and accuracy both decrease: 275 / 75.10% becomes 268 / 74.40%
(conservative and strict), 264 / 74.49% (unknown allowed) or 264 / 73.98%
(relaxed). Manager v1 itself changes 55-80 decisions but adds at most 1
selection (1 correct/graded in relaxed).

**Conclusion:** soft A3 shows a modest probability-quality signal on its issued
subset, but no defensible incremental contribution to Manager selection or to
the Manager research candidate; blending into the candidate degrades accuracy
and coverage. Production A3 remains unchanged, abstention is preserved where
evidence is insufficient, and the negative Manager-contribution finding is
retained rather than suppressed.

## 5. Operational conversion audit and enriched ledger

The 67-fixture operational roster was reconciled against the read-only snapshot:

- 20 fixtures have retained raw odds observations: 632 raw rows mapped to 1,260
  normalized snapshot rows across two or three bookmakers; all 19 have every
  retained raw row normalized and the 20th has 2 unmatched raw rows received
  **after** scheduled start (post-start, inadmissible; **zero pre-start
  parsing/mapping defects**).
- 47 fixtures have no retained raw response. The request ledger records
  endpoint/bookmaker/correlation but has no canonical fixture key, so these are
  `NO_RAW_RESPONSE_RETAINED_REQUEST_LEDGER_NOT_FIXTURE_LINKABLE`, not proof of
  market or acquisition unavailability. Of these, 4 are manager-ever-selected
  (acquisition attempt not proven) and 43 were never manager-selected.
- December 1 request-ledger aggregate (day-level, not fixture-attributed): 86
  attempts = 85 `SUCCESS/200` and 1 `FAILURE/404 (HTTP_404)` for 1xbet
  tournament odds.
- Enriched ledger stage 9-11 labels now distinguish raw retained, acquisition
  attempt not proven, never-selected-not-proof, no raw response, all raw
  normalized, post-start unmatched, and exact mapped bookmakers
  (`1XBET:OFFERED,BET365:OFFERED,PINNACLE:SHARP` for 10; 2-book variant for 10;
  none for 47). All other stage counts and transitions are unchanged: 10
  first-issue Manager selections (11 ever), 20 open two-sided sharp snapshots,
  1 price-qualified `BET`, 1 published fixture, 67 delivery-receipt-unavailable
  (not zero), 1 settlement, and first-unsupported stages
  `MANAGER_SELECTION 56`, `PRICE_QUALIFICATION 6`, `BOOKMAKER_ACQUISITION 4`,
  `DELIVERY_RECEIPT_UNAVAILABLE 1`.

The enrichments are aggregate/classification evidence only. The fixture-level
enrichment map is retained outside the public repository at
`C:\dev\private-evidence\dec22_operational_conversion_enrichment_20261222.json`
(SHA-256 `e7830d1e71248254d4ca72ab8c43c349273ecb61a7069f3b6a4dd8af2564a4e0`)
and its digest is recorded in the committed ledger JSON.

## 6. Missing-evidence reconciliation

Bounded search over the supplied local roots (`C:\dev\private-evidence`,
`C:\dev\brian-handover`, Downloads, Desktop, Documents, OneDrive; ignored
dependency/VCS caches; depth 6) found:

- **Missing:** `Brazzy365_Joel_Complete_Handover_15_Dec_2026.zip`,
  `SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026.zip`,
  `START_HERE.html`, `02_Implementation_and_Research`, and
  `Combined_Operational_Repair_5e571335.patch` (expected SHA-256
  `406868765279f855f690c5f7fd011a4f44c403ea1be90836ac0dcf1df9a3a44c`). No
  unseen package content is invented.
- **P06 packages inventoried:** the two P06 graph replay exports contain
  `roster.jsonl`, `issues.jsonl`, `grades.jsonl` (plus graph reports/seals);
  their own `export_summary.json` declares exactly those three data files. No
  request-, payload-, odds-, price- or receipt-named file is present.
- **Snapshot Agent 2 evidence:** `private_agent2_input_evidence` retains 346
  rows from runs 3355-3400 (2026-12-11 to 2026-12-13), not P06. P06 uses 124
  distinct run ids from 1810 to 2421, and **0** have rows in that table.
- **Other supplied items:** the retained `simple_overall_elo.json` is an
  aggregate on the separate prior 656/618 population, not original P06
  per-fixture rating pairs; original-time executable P06 two-sided prices are
  absent as established by the December 17 crosswalk; independent forward
  receipts are absent from retained evidence. These are not substituted or
  synthesized.

## 7. Commercial boundary

Status remains `UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES`. Flat-stake
ROI, units risked/returned, drawdown, streaks, odds distribution, delivered
fills and independent receipts remain `null`/unavailable, not zero. The
historical 75.10% research selection accuracy is not deployed Manager or Model
Picks accuracy and not a profitability claim. Forward capture readiness and
commercial activation gates are in
`docs/operations/DEC22_FORWARD_TESTING_AND_C72_AO_READINESS_20261222.md`.

## 8. Reproduction

```powershell
# Manager: one P06 input read, no database/provider calls
python ops/validation/dec22_manager_research_candidate.py `
  --p06-dir <retained-P06> `
  --out-json docs/research/evidence/dec22_manager_research_candidate_20261222.json `
  --out-markdown docs/research/DEC22_MANAGER_RESEARCH_CANDIDATE_20261222.md --check

# A2 and A3: loopback retained snapshot only, read-only transaction
python ops/validation/dec22_a2_research.py --dsn <loopback-snapshot-dsn> `
  --p06-dir <retained-P06> `
  --out-json docs/research/evidence/dec22_a2_research_availability_20261222.json `
  --out-markdown docs/research/DEC22_A2_AVAILABILITY_RESEARCH_20261222.md --check
python ops/validation/dec22_a3_research.py --dsn <loopback-snapshot-dsn> `
  --p06-dir <retained-P06> `
  --out-json docs/research/evidence/dec22_a3_research_soft_network_20261222.json `
  --out-markdown docs/research/DEC22_A3_SOFT_NETWORK_RESEARCH_20261222.md --check

# Operational conversion audit and enriched ledger
python ops/validation/dec22_operational_conversion_audit.py --dsn <loopback-snapshot-dsn> `
  --product-account-csv <retained-roster-csv> `
  --out-json docs/research/evidence/dec22_operational_conversion_audit_20261222.json `
  --out-markdown docs/research/DEC22_OPERATIONAL_CONVERSION_AUDIT_20261222.md `
  --out-enrichment-json <private-enrichment-json> --check
python ops/validation/dec18_fixture_conversion_ledger.py `
  --product-account-csv <retained-roster-csv> --enrichment-json <private-enrichment-json> `
  --out-json docs/research/evidence/dec22_fixture_conversion_ledger_product_enriched_20261222.json `
  --out-markdown docs/research/DEC22_FIXTURE_CONVERSION_LEDGER_PRODUCT_ENRICHED_20261222.md --check

# Bounded missing-evidence search
python ops/validation/dec22_missing_evidence_reconciliation.py `
  --root <supplied-root> ... --dsn <loopback-snapshot-dsn> --p06-issues <retained-P06>/issues.jsonl `
  --out-json docs/operations/evidence/dec22_missing_evidence_reconciliation_20261222.json `
  --out-markdown docs/operations/DEC22_MISSING_EVIDENCE_RECONCILIATION_20261222.md --check
```

All `--check` runs reported zero consistency problems. Deterministic outputs were
regenerated from the same inputs; committed evidence files contain aggregate
counts/hashes, not raw player names or private provider payloads.
