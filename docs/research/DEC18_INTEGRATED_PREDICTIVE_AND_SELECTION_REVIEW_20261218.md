# December 18 integrated predictive performance and selection attribution review

**Classification:** previously inspected historical research and decision-layer
reproduction. Not prospective evidence, not a new deployed model, not the
current live Manager, and not a commercial return claim. The accepted immutable
successor `9abac65f5b4ba319b9aaccc69cf7b3f474b99e8f`, PR #459 head
`41ab593688671f4dab11b149f85a6a98631f24b8`, production `ff810f04...` and HALT
were not modified. No supplier, production database write, publication,
migration, or study activation occurred.

Machine-readable report:
`docs/research/evidence/dec18_complete_predictive_comparison_20261218.json`.
Generated tables: `docs/research/DEC18_COMPLETE_PREDICTIVE_PERFORMANCE_20261218.md`.
Reproduction script: `ops/validation/dec18_complete_predictive_comparison.py`.
Synthetic regression: `tests/test_dec18_complete_predictive_comparison.py`.

## 1. Data identity and populations

The three byte-bound P06 inputs were verified before analysis:

| Input | SHA-256 |
|---|---|
| `roster.jsonl` | `01e85039548e570309b9e25114c05e6a2286caa751de44ee364b579951566b2b` |
| `issues.jsonl` | `53283010f1ac2f02d3fe5b28284d7691bc5721aacc6a8465b153d4c4e8ae0e59` |
| `grades.jsonl` | `d360f2ba3597cbae393f2d47b922d47897189b245ab4558a2907863e667eeeb9` |

Testing dates: 2026-11-04T02:00:00Z to 2026-11-21T23:30:00Z. Roster 681
(76 ATP_MAIN, 605 CHALLENGER), 681 original issues, 663 retained grades. The
30-minute pre-match screen excludes 6 late locks, leaving **675 eligible**
fixtures. The original grade cutoff is 2026-12-13T00:00:00Z. On eligible
fixtures: **624 completed**, 641 outcome-bearing (including RETIRED/WALKOVER),
16 CANCELLED, 15 RETIRED, 2 WALKOVER, 18 missing grade rows. Later historical
development block (lock on/after 2026-11-14T00:00:00Z): **197 eligible, 176
completed**.

The population is previously inspected historical development data. It is not
independent validation and not prospective evidence.

## 2. Exact reproduction of the December 17 reported results

| Reported item | Reproduced value | Match |
|---|---:|---|
| Original eligible fixtures | 675 | exact |
| Original Manager selections / coverage | 138 / 20.44% | exact |
| Original Manager graded / correct / accuracy | 128 / 82 / 64.0625% | exact |
| Fixed A1 research selections / graded / correct / accuracy | 294 / 275 / 201 / 73.0909% | exact |
| Raw A1/A2 fallback selections / coverage | 311 / 46.0741% | exact |
| Raw fallback graded / correct / accuracy | 290 / 213 / 73.4483% | exact |
| Later block fallback coverage / graded / correct / accuracy | 48.2234% (95/197) / 86 / 66 / 76.7442% | exact |
| Matched completed fixtures | 624 | exact |
| Matched A1 Brier / log loss / correct direction | 0.22962 / 0.65502 / 397 | exact |
| Matched combined Brier / log loss / correct direction | 0.22333 / 0.63773 / 400 | exact |
| A1 vs Manager equal-coverage shared selections (138 each) | 17 | exact |

Configuration: original Manager policy v1 (three-agent spread 0.08, A3
abstention spread 0.06, minimum active probability 0.50), native exact-Decimal
replay agrees with all 681 stored decisions (zero status/reason/side/confidence
mismatches). Fixed research thresholds are unchanged from the accepted
December 17 review: A1 `0.692287`, raw fallback `0.6478905`, A1 fallback used
only on explicit A2 abstention. A2 abstained on 154 eligible fixtures (89
INSUFFICIENT_HISTORY, 65 UNKNOWN_SURFACE); A3 abstained on all 681.

## 3. Complete available comparator picture

### 3.1 Selection layer on 675 eligible / 624 completed

| Arm | Selected | Coverage | Graded | Correct | Wrong | Unselected/ungraded | Accuracy | Wilson 95% | Brier | Log loss |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| Actual original Manager v1 | 138 | 20.44% | 128 | 82 | 46 | 10 ungraded | 64.06% | 0.555-0.719 | 0.23632 | 0.66436 |
| Native v1 replay | 138 | 20.44% | 128 | 82 | 46 | 10 | 64.06% | 0.555-0.719 | 0.23632 | 0.66436 |
| Fixed A1 (research only) | 294 | 43.56% | 275 | 201 | 74 | 19 | 73.09% | 0.676-0.780 | 0.20153 | 0.60151 |
| Fixed raw A1/A2 fallback (research only) | 311 | 46.07% | 290 | 213 | 77 | 21 | 73.45% | 0.681-0.782 | 0.19350 | 0.57543 |
| Research A1/A2 mean + fallback, floor 0.60 | 421 | 62.37% | 393 | 269 | 124 | 28 | 68.45% | 0.637-0.728 | 0.21007 | 0.61001 |
| Research A1/A2 mean both agents, floor 0.60 | 311 | 46.07% | 293 | 197 | 96 | 18 | 67.24% | 0.617-0.724 | 0.21475 | 0.61838 |
| Research A1/A2 mean agreement, floor 0.60 | 282 | 41.78% | 265 | 179 | 86 | 17 | 67.55% | 0.617-0.729 | 0.21401 | 0.61668 |
| A1/A2/A3 combined (A3 abstained) | 311 | 46.07% | 290 | 213 | 77 | 21 | 73.45% | 0.681-0.782 | 0.19350 | 0.57543 |
| Original Agent 1 probability (all issued) | 675 | 100% | 624 | 397 | 227 | 51 ungraded | 63.62% | 0.598-0.673 | 0.22962 | 0.65502 |
| Original Agent 2 probability | 521 | 77.19% | 484 | 292 | 192 | 37 ungraded | 60.33% | 0.559-0.646 | 0.23580 | 0.66164 |
| Combined raw A1/A2 probability | 675 | 100% | 624 | 400 | 224 | 51 ungraded | 64.10% | 0.603-0.678 | 0.22333 | 0.63773 |
| Agent 3 Intransitivity | 0 | 0% | 0 | - | - | - | unavailable | - | - | - |

Ungraded selected fixtures are retained in the selected denominator and excluded
only from completed accuracy with their reasons visible: for example, fixed A1
19 ungraded = 7 CANCELLED, 6 MISSING, 6 RETIRED; fallback 21 = 7 CANCELLED,
6 MISSING, 7 RETIRED, 1 WALKOVER.

### 3.2 Matched probability-quality comparison (identical completed fixtures)

| Population | N | A1 Brier | Combined Brier | A1 log loss | Combined log loss | A1 / combined correct direction |
|---|---:|---:|---:|---:|---:|---:|
| All completed eligible | 624 | 0.22962 | 0.22333 | 0.65502 | 0.63773 | 397 / 400 |
| Both A1 and A2 active | 484 | 0.23588 | 0.22777 | 0.66840 | 0.64610 | 300 / 303 |
| Later historical completed | 176 | 0.22011 | 0.21640 | 0.63684 | 0.62300 | 116 / 119 |
| Later, both active | 131 | 0.21787 | 0.21288 | 0.63392 | 0.61532 | 88 / 91 |

Paired bootstrap on the 624 identical fixtures (2000 resamples, seed 20261218),
combined minus A1: Brier 95% CI `[-0.012412, -0.000457]`, log-loss 95% CI
`[-0.032483, -0.003048]`, accuracy-direction CI `[-0.017628, 0.027244]`. The
probability-quality benefit is on identical fixtures and is separate from the
selection-membership effect: the raw combined pool improves Brier/log loss, while
the larger 73.45% selective accuracy comes from the additional 255 selected
fixtures (with 255 removed relative to the Manager and different denominator).

ATP/Challenger breakdown and calibration bins for every arm are in the
machine-readable report and generated tables. ATP sample is small (76 eligible,
70 completed; Manager 3 graded completed), so ATP lines are descriptive only.
P06 contains no surface/tournament metadata; those breakdowns are not invented.

### 3.3 Comparators not available on identical P06 cutoffs

| Comparator | Status | Evidence |
|---|---|---|
| Corrected Agent 1 at identical original cutoff | **Unavailable** | The only retained corrected-A1 snapshot has 642 fixture-id overlaps but **0 identical original `as_of`**; snapshot issues are later re-issues. It is not substituted. |
| Simple overall Elo / Surface Elo comparator on P06 | **Unavailable** | P06 carries no original rating pair. |
| Existing hybrid / Manager C / weighted A1+A2 on P06 | **Unavailable on identical P06** | Available only on the distinct prior 656-fixture / 599-settled aggregate (see below). |
| Bookmaker probability comparator | **Unavailable at original-time** | Retained `market_p1` snapshot clocks were withdrawn by the 30 November supersession notice; not used as original-time evidence. |
| Final Model Picks | **Unavailable** | No original-time executable two-sided offered/sharp price pair exists in P06 or supplied archives. Metrics are `null`, not zero. |

The prior frozen aggregate (`docs/research/evidence/dec18_prior_frozen_comparators_20261214.json`,
SHA-256 `2b11227e94b6d63cf12dd93c3771869a4b37e100e5539fa5a652ecb6d348262e`)
on its separate 656-fixture / 599-settled earlier-cutoff population reports:
corrected A1 599 covered, accuracy 64.61%, Brier 0.21615, log loss 0.62130;
A2 466 covered, 60.30%, Brier 0.23424; Manager C corrected 254 covered, 70.47%,
Brier 0.19893; Manager C original 283 covered, 67.84%, Brier 0.21259. These are
not pooled with the 675/624 P06 table. The weighted hybrid chooses A1 weight 1.0
and is not evidence of incremental A2 value.

## 4. Manager selection attribution and research alternatives

Equal-coverage comparison (top 138 A1 confidence vs 138 actual Manager
selections; both 20.44% coverage):

- **Shared membership: 17**; A1-only 121; Manager-only 121; neither 416.
- Shared 17: 16 completed, side agreement on all 16, 13 correct for both, 3 both
  wrong.
- A1-only 121: 112 completed, 83 correct (74.1%); Manager-only 121: 112
  completed, 69 correct (61.6%), and A1's side agreed with 69 of those.
- Fixed A1 vs Manager: shared 39 (36 completed, 23 correct both), A1-only 255
  (239 completed, 178 correct), Manager-only 99 (92 completed, 59 correct).
- Fixed fallback vs Manager: shared 56 (51 completed, 33 correct both),
  fallback-only 255 (239 completed, 180 correct), Manager-only 82 (77 completed,
  49 correct).
- Fixed A1 vs fixed fallback: shared 243 (226 completed, 171 correct both),
  fallback-only 68 (64 completed, 42 correct), A1-only 51 (49 completed, 30
  correct).

Original Manager exclusion reasons on 675 eligible: 230
`AGENT3_ABSTENTION_SPREAD_EXCEEDED` (218 completed; A1 was correct on 145),
153 `DIRECTIONAL_DISAGREEMENT` (138 completed; A1 correct on 73), 154
`TWO_OR_MORE_ABSTENTIONS` (140 completed; A1 correct on 97), 138 consensus
selections (128 completed; A1 correct on 82). Of the 255 fallback additions over
the Manager, 164 were original spread rejections, 83 two-or-more abstentions, 8
directional disagreement. These are policy rejection reasons, not proof of
obtainable prices. Research spread/floor sweep and 10%-100% accuracy-coverage
curves are included in the report; no policy or threshold was promoted.

## 5. Agent 2 recovery and Agent 3 contribution

- **A2 recovery:** P06 has 521/675 issued (77.19%) and 154 abstentions (89
  insufficient history, 65 unknown surface). P06 original A2 request bytes are
  not retained, so P06 recovery is unmeasurable rather than zero-valued. The
  exact retained recent experiment (runs 3355-3400; 44 fixtures, 346 request
  rows) measured **0 newly numerical predictions, 0 additional Manager
  selections, 0 lost numerical predictions**. It is technical-recovery evidence
  for that cohort only; no P06 recovery or extra price qualification/delivery is
  claimed.
- **A3 contribution:** A3 abstained on all 681 P06 fixtures (607 insufficient
  matchup support, 65 unknown surface, 3 weak signal). Matched with-A3 vs
  without-A3 replay is identical: 138 selections, added/removed/reversed
  0/0/0, shared Brier/log-loss delta 0.0. This is a measured coverage fact, not
  proof of no conceptual value. The superseded 361-fixture comparison is not
  reused as proof.

## 6. Commercial and product boundary

No original-time executable two-sided offered/sharp price exists for any
selected fixture (see `DEC17_ORIGINAL_PRICE_CROSSWALK_20261217.md` and the
fixture ledger). Flat-stake ROI, units risked/returned, drawdown, losing streaks,
odds distribution, price-qualified selections, publication, delivery and
settlement fills remain `null`/unavailable, not zero. The 73.45% result is a
historical research selection accuracy, **not** deployed Manager/Model Picks
accuracy or commercial profitability.

## 7. Reproduction

```powershell
python ops/validation/dec18_complete_predictive_comparison.py `
  --p06-dir <retained-P06> `
  --out-json docs/research/evidence/dec18_complete_predictive_comparison_20261218.json `
  --out-markdown docs/research/DEC18_COMPLETE_PREDICTIVE_PERFORMANCE_20261218.md `
  --prior-comparator-json docs/research/evidence/dec18_prior_frozen_comparators_20261214.json `
  --crosswalk-json docs/research/evidence/dec17_original_price_crosswalk_20261217.json `
  --later-a1-snapshot <retained-a1-selective-population.csv> --check
```

Byte-identical deterministic output was verified by running twice and comparing
SHA-256. `--check` fails on any inconsistent denominator, calibration, coverage
or selection attribution sum; current output reports zero problems.
