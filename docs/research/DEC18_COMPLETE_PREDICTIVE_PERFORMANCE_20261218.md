# December 18 complete predictive performance comparison

Schema `DEC18_COMPLETE_PREDICTIVE_COMPARISON_V1`. Classification: `PREVIOUSLY_INSPECTED_HISTORICAL_RESEARCH_NOT_PROSPECTIVE`.

## Dataset and populations

- Testing dates: 2026-11-04T02:00:00+00:00 to 2026-11-21T23:30:00+00:00
- Roster SHA-256: `01e85039548e570309b9e25114c05e6a2286caa751de44ee364b579951566b2b`
- Issues SHA-256: `53283010f1ac2f02d3fe5b28284d7691bc5721aacc6a8465b153d4c4e8ae0e59`
- Grades SHA-256: `d360f2ba3597cbae393f2d47b922d47897189b245ab4558a2907863e667eeeb9`
- Roster 681, eligible 675 (late-lock excluded 6), completed eligible 624, outcome-bearing eligible 641
- Tours eligible: {'ATP_MAIN': 76, 'CHALLENGER': 599}
- Earlier/later eligible: 478 / 197 (completed 448 / 176)
- Eligible grade statuses: {'CANCELLED': 16, 'COMPLETED': 624, 'MISSING': 18, 'RETIRED': 15, 'WALKOVER': 2}

## Comparator selection metrics (675 eligible)

| Comparator | Policy/version | Selected | Coverage | Graded | Correct | Incorrect | Ungraded | Accuracy | Wilson 95% | Brier | Log loss |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| actual_manager_v1 | tennis_manager_consensus/v1 (spread 0.08, A3 abstention spread 0.06, min active 0.50; original stored issue) | 138 | 20.44% | 128 | 82 | 46 | 10 | 64.06% | 0.555-0.719 | 0.23632 | 0.66436 |
| native_v1_replay | native ManagerPolicyV1 exact Decimal replay from original ballots | 138 | 20.44% | 128 | 82 | 46 | 10 | 64.06% | 0.555-0.719 | 0.23632 | 0.66436 |
| fixed_a1_threshold | research-only fixed A1 threshold 0.692287 | 294 | 43.56% | 275 | 201 | 74 | 19 | 73.09% | 0.676-0.780 | 0.20153 | 0.60151 |
| fixed_raw_fallback | research-only raw A1/A2 (A1 fallback on explicit A2 abstention) threshold 0.6478905 | 311 | 46.07% | 290 | 213 | 77 | 21 | 73.45% | 0.681-0.782 | 0.19350 | 0.57543 |
| research_a1_a2_mean_floor60 | research-only A1/A2 mean with A1 fallback when A2 abstains, floor 0.60 | 421 | 62.37% | 393 | 269 | 124 | 28 | 68.45% | 0.637-0.728 | 0.21007 | 0.61001 |
| research_a1_a2_mean_a2_required_floor60 | research-only A1/A2 mean requiring both agents, floor 0.60 | 311 | 46.07% | 293 | 197 | 96 | 18 | 67.24% | 0.617-0.724 | 0.21475 | 0.61838 |
| research_a1_a2_mean_agreement_floor60 | research-only A1/A2 mean requiring both agents and direction agreement, floor 0.60 | 282 | 41.78% | 265 | 179 | 86 | 17 | 67.55% | 0.617-0.729 | 0.21401 | 0.61668 |
| research_a1_plus_a2_plus_a3 | P06 A3 abstained on every fixture; equality to fixed raw fallback is a measured zero-contribution result | 311 | 46.07% | 290 | 213 | 77 | 21 | 73.45% | 0.681-0.782 | 0.19350 | 0.57543 |
| original_a1_surface_elo | stored original Agent 1 Surface Elo probability | 675 | 100.00% | 624 | 397 | 227 | 51 | 63.62% | 0.598-0.673 | 0.22962 | 0.65502 |
| a2_hierarchical_markov | stored original Agent 2 Hierarchical Markov probability | 521 | 77.19% | 484 | 292 | 192 | 37 | 60.33% | 0.559-0.646 | 0.23580 | 0.66164 |
| combined_raw_a1_a2 | raw A1/A2 mean with A1 fallback when A2 abstains | 675 | 100.00% | 624 | 400 | 224 | 51 | 64.10% | 0.603-0.678 | 0.22333 | 0.63773 |
| agent3_intransitivity | stored original Agent 3 Intransitivity; abstained on all 681 | 0 | 0.00% | 0 | 0 | 0 | 0 | - | - | - | - |

Selection metrics use each rule's own selected completed subset; probability-quality scores below are on the full issued completed population.

## Probability quality on identical completed fixtures

| Comparator | Issued | Coverage | Graded | Correct direction | Accuracy direction | Brier | Log loss |
|---|---:|---:|---:|---:|---:|---:|---:|
| actual_manager_v1 | 138 | 20.44% | 128 | 82 | 64.06% | 0.23632 | 0.66436 |
| native_v1_replay | 138 | 20.44% | 128 | 82 | 64.06% | 0.23632 | 0.66436 |
| fixed_a1_threshold | 675 | 100.00% | 624 | 397 | 63.62% | 0.22962 | 0.65502 |
| fixed_raw_fallback | 675 | 100.00% | 624 | 400 | 64.10% | 0.22333 | 0.63773 |
| research_a1_a2_mean_floor60 | 675 | 100.00% | 624 | 400 | 64.10% | 0.22333 | 0.63773 |
| research_a1_a2_mean_a2_required_floor60 | 675 | 100.00% | 624 | 400 | 64.10% | 0.22333 | 0.63773 |
| research_a1_a2_mean_agreement_floor60 | 675 | 100.00% | 624 | 400 | 64.10% | 0.22333 | 0.63773 |
| research_a1_plus_a2_plus_a3 | 675 | 100.00% | 624 | 400 | 64.10% | 0.22333 | 0.63773 |
| original_a1_surface_elo | 675 | 100.00% | 624 | 397 | 63.62% | 0.22962 | 0.65502 |
| a2_hierarchical_markov | 521 | 77.19% | 484 | 292 | 60.33% | 0.23580 | 0.66164 |
| combined_raw_a1_a2 | 675 | 100.00% | 624 | 400 | 64.10% | 0.22333 | 0.63773 |
| agent3_intransitivity | 0 | 0.00% | 0 | 0 | - | - | - |

## Matched probability-quality comparisons

| Same completed population | N | A1 Brier | Combined Brier | A1 log loss | Combined log loss | A1 / combined correct direction |
|---|---:|---:|---:|---:|---:|---:|
| All completed eligible | 624 | 0.22962 | 0.22333 | 0.65502 | 0.63773 | 397 / 400 |
| Both A1 and A2 active | 484 | 0.23588 | 0.22777 | 0.66840 | 0.64610 | 300 / 303 |
| Later eligible completed | 176 | 0.22011 | 0.21640 | 0.63684 | 0.62300 | 116 / 119 |
| Later, both active | 131 | 0.21787 | 0.21288 | 0.63392 | 0.61532 | 88 / 91 |

Paired bootstrap (n=624, 2000 resamples, seed 20261218): combined-minus-A1 Brier 95% CI [-0.012412, -0.000457], log-loss CI [-0.032483, -0.003048], accuracy-direction CI [-0.017628, 0.027244].

## Later historical development block (197 eligible, 176 completed)

| Rule | Selected | Coverage | Graded | Correct | Accuracy |
|---|---:|---:|---:|---:|---:|
| actual_manager_v1 | 41 | 20.81% | 39 | 28 | 71.79% |
| native_v1_replay | 41 | 20.81% | 39 | 28 | 71.79% |
| fixed_a1_threshold | 78 | 39.59% | 70 | 54 | 77.14% |
| fixed_raw_fallback | 95 | 48.22% | 86 | 66 | 76.74% |
| research_a1_a2_mean_floor60 | 126 | 63.96% | 114 | 83 | 72.81% |
| research_a1_a2_mean_a2_required_floor60 | 88 | 44.67% | 82 | 62 | 75.61% |
| research_a1_a2_mean_agreement_floor60 | 82 | 41.62% | 77 | 59 | 76.62% |
| research_a1_plus_a2_plus_a3 | 95 | 48.22% | 86 | 66 | 76.74% |

## Selection attribution (equal coverage and fixed thresholds)

- Equal-coverage top-138 A1 vs actual Manager: shared 17, A1-only 121, Manager-only 121.
- actual_manager_vs_equal_coverage_a1: shared 17 (graded 16, arm correct 13, baseline correct 13, side agreement 16, disagreement 0), arm-only 121 (arm correct 83), baseline-only 121 (baseline correct 69).
- actual_manager_vs_fixed_a1: shared 39 (graded 36, arm correct 23, baseline correct 23, side agreement 36, disagreement 0), arm-only 255 (arm correct 178), baseline-only 99 (baseline correct 59).
- actual_manager_vs_fixed_raw_fallback: shared 56 (graded 51, arm correct 33, baseline correct 33, side agreement 51, disagreement 0), arm-only 255 (arm correct 180), baseline-only 82 (baseline correct 49).
- fixed_a1_vs_fixed_raw_fallback: shared 243 (graded 226, arm correct 171, baseline correct 171, side agreement 226, disagreement 0), arm-only 68 (arm correct 42), baseline-only 51 (baseline correct 30).

### Manager exclusion reasons on eligible fixtures

| Original Manager reason | Fixtures | Completed | A1 correct when Manager abstained | A1 incorrect when Manager abstained |
|---|---:|---:|---:|---:|
| AGENT3_ABSTENTION_SPREAD_EXCEEDED | 230 | 218 | 145 | 73 |
| DIRECTIONAL_DISAGREEMENT | 153 | 138 | 73 | 65 |
| NONE | 138 | 128 | 82 | 46 |
| TWO_OR_MORE_ABSTENTIONS | 154 | 140 | 97 | 43 |

## A2 recovery and A3 incremental contribution

- A2 issued 521 / abstained 154 on eligible fixtures; reasons {'INSUFFICIENT_HISTORY': 89, 'UNKNOWN_SURFACE': 65}.
- Exact retained A2 recovery experiment: {'status': 'MEASURED_ZERO_ON_EXACT_RETAINED_EXPERIMENT', 'fixtures': 44, 'request_rows': 346, 'newly_numerical_fixtures': 0, 'additional_manager_selections': 0, 'note': 'The retained exact-byte A2 request experiment (runs 3355-3400) found 0 newly numerical predictions and 0 additional Manager selections under unchanged eligibility. P06 original A2 request bytes are not retained, so P06 recovery is unmeasurable, not zero-valued.'}.
- A3 statuses: {'ABSTAINED': 681}; reasons {'INSUFFICIENT_MATCHUP_SUPPORT': 607, 'UNKNOWN_SURFACE': 65, 'WEAK_SIGNAL': 3}.
- With-A3 vs without-A3: selected 138 / 138, added/removed/reversed 0/0/0.

## Commercial performance

Status: `UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES`. ROI, units risked/returned, drawdown, losing streaks and odds distribution are `null` (not zero).

## Prior frozen comparator evidence (distinct population)

Source SHA-256 `2b11227e94b6d63cf12dd93c3771869a4b37e100e5539fa5a652ecb6d348262e`; population {'settled_eligible': 599, 'common_manager_support': 218, 'corrected_covered': 254, 'original_covered': 283}. These are not pooled with the 675/624 P06 table.

| Cohort | Arm | Covered | Eligible | Accuracy | Brier | Log loss |
|---|---|---:|---:|---:|---:|---:|
| all | a1 | 599 | 599 | 64.61% | 0.21615 | 0.62130 |
| all | a2 | 466 | 599 | 60.30% | 0.23424 | 0.65797 |
| all | manager_corrected | 254 | 599 | 70.47% | 0.19893 | 0.58255 |
| all | manager_original | 283 | 599 | 67.84% | 0.21259 | 0.61388 |
| atp_main | a1 | 68 | 68 | 64.71% | 0.22312 | 0.63474 |
| atp_main | a2 | 31 | 68 | 51.61% | 0.23560 | 0.65769 |
| atp_main | manager_corrected | 16 | 68 | 75.00% | 0.19150 | 0.56292 |
| atp_main | manager_original | 16 | 68 | 68.75% | 0.20037 | 0.57712 |
| challenger | a1 | 531 | 531 | 64.60% | 0.21526 | 0.61958 |
| challenger | a2 | 435 | 531 | 60.92% | 0.23414 | 0.65799 |
| challenger | manager_corrected | 238 | 531 | 70.17% | 0.19943 | 0.58387 |
| challenger | manager_original | 267 | 531 | 67.79% | 0.21332 | 0.61608 |

## Unavailable comparators (not fabricated)

- **corrected_a1_identical_original_cutoff**: `UNAVAILABLE_IDENTICAL_ORIGINAL_CUTOFF` — The only retained corrected-A1 snapshot is a later re-issue for the overlapping fixture IDs (0 identical original as_of); it is reported only in the separate prior 656/599 aggregate.
- **elo_comparator**: `UNAVAILABLE_IN_P06_ORIGINAL_RATINGS` — P06 carries no original overall/Surface Elo rating pair; later snapshot ratings are not substituted.
- **hybrid_comparator**: `AVAILABLE_ONLY_ON_DISTINCT_PRIOR_656_599_POPULATION` — Weighted hybrid/A1+A2 mean/Manager C are in prior frozen comparator evidence; no identical-cutoff P06 replay was fabricated.
- **bookmaker_probability_comparator**: `UNAVAILABLE_ORIGINAL_TIME_MARKET_EVIDENCE` — The retained November snapshot carries market_p1 values whose original-time receipt/storage clock was withdrawn in the 30 November supersession notice; it is not used as an original-time comparator.
- **model_picks**: `UNAVAILABLE_MISSING_EXECUTABLE_PRICE_EVIDENCE` — No original-time executable two-sided offered/sharp price pair is established for any P06 selected fixture; later composites, closing prices and reciprocal probabilities are not admissible substitutes.

## Consistency checks

All consistency checks passed.
