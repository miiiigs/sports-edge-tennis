# December 28 selective Agent 2 integration research

Schema `DEC28_A2_SELECTIVE_POLICY_EXPERIMENT_V1`. Classification `RETROSPECTIVE_RESEARCH_RECONSTRUCTION_NOT_ORIGINAL_ISSUED`. Production A2 gates unchanged; no promotion.

## Every retrospective A2 availability variant

| Variant | Issued / coverage | Graded / correct / accuracy | Recovered / completed / correct / acc | Remaining abstained | Candidate before sel/acc | Candidate after sel/acc |
|---|---:|---|---:|---:|---|---|
| unknown_surface_overall_fallback | 540 / 0.8 | 500 / 302 / 0.604 | 19 / 16 / 10 / 0.625 | 135 | 275 / 0.751 | 270 / 0.751 |
| combined_surface_and_sparse_fallback | 601 / 0.8904 | 558 / 338 / 0.6057 | 80 / 74 / 46 / 0.6216 | 74 | 275 / 0.751 | 268 / 0.76 |
| sparse_m1_s20_r20 | 586 / 0.8681 | 545 / 331 / 0.6073 | 65 / 61 / 39 / 0.6393 | 89 | 275 / 0.751 | 277 / 0.7588 |
| sparse_m1_s50_r50 | 579 / 0.8578 | 539 / 326 / 0.6048 | 58 / 55 / 34 / 0.6182 | 96 | 275 / 0.751 | 275 / 0.7578 |
| sparse_m1_s100_r100 | 560 / 0.8296 | 521 / 314 / 0.6027 | 39 / 37 / 22 / 0.5946 | 115 | 275 / 0.751 | 274 / 0.7608 |
| sparse_m2_s50_r50 | 566 / 0.8385 | 527 / 318 / 0.6034 | 45 / 43 / 26 / 0.6047 | 109 | 275 / 0.751 | 275 / 0.7617 |
| sparse_m2_s100_r100 | 560 / 0.8296 | 521 / 314 / 0.6027 | 39 / 37 / 22 / 0.5946 | 115 | 275 / 0.751 | 274 / 0.7608 |
| sparse_m3_s100_r100 | 550 / 0.8148 | 511 / 307 / 0.6008 | 29 / 27 / 15 / 0.5556 | 125 | 275 / 0.751 | 275 / 0.7578 |

## Development-only selective participation policy

- Policy: `{'version': 'A2_RESEARCH_SELECTIVE_PARTICIPATION_V1', 'min_matches': 1, 'min_service_points': 50, 'min_return_points': 50, 'min_confidence': 0.55, 'max_spread': None, 'require_a1_agreement': False}`
- Grid size: 48; development-eligible policies: 48
- Decision reasons all eligible: `{'BELOW_CONFIDENCE_GATE': 14, 'PASSED_RESEARCH_PARTICIPATION_GATES': 67}`
- Participating recovered fixtures: 67

| Split | Recovered / completed / correct / acc | Manager candidate selected / graded / correct / acc |
|---|---|---|
| earlier | 38 / 37 / 22 / 0.5946 | 192 / 182 / 139 / 0.7637 |
| all | 67 / 63 / 39 / 0.619 | 271 / 252 / 192 / 0.7619 |
| later | 29 / 26 / 17 / 0.6538 | 79 / 70 / 53 / 0.7571 |

## Consistency checks

All consistency checks passed.
