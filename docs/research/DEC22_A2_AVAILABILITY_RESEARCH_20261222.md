# December 22 Agent 2 availability experiment

Version `A2_RESEARCH_AVAILABILITY_V1`. Classification: `RETROSPECTIVE_RESEARCH_RECONSTRUCTION_NOT_ORIGINAL_ISSUED`. Production Agent 2 policy unchanged.

## Reconstruction

{'observation_count_loaded': 133889, 'target_metadata_rows': 681, 'reconstruction_mismatch_vs_original_p06': {'PREDICTED|None|ABSTAINED|INSUFFICIENT_HISTORY': 1}, 'predicted_comparable': 525, 'exact_confidence_matches_within_1e-6': 354, 'median_abs_confidence_difference': 0.0, 'max_abs_confidence_difference': 0.08484899999999995, 'original_p06_a2_status_counts': {'ABSTAINED': 155, 'PREDICTED': 526}, 'reconstruction_status_counts': {'ABSTAINED': 156, 'PREDICTED': 525}, 'note': 'Retrospective reconstruction from retained snapshot history; not original production request bytes. All research variant results use this reconstruction only for previously abstaining fixtures.'}

## Baseline original P06 Agent 2

{'eligible': 675, 'issued': 521, 'abstained': 154, 'graded': 484, 'correct': 292, 'incorrect': 192, 'accuracy': 0.6033057851239669, 'brier': 0.23579543407552062, 'log_loss': 0.6616394238461195, 'calibration': [{'bin': '0.5-0.6', 'n': 222, 'mean_confidence': 0.549452, 'observed_win_rate': 0.563063, 'gap': -0.013611}, {'bin': '0.6-0.7', 'n': 144, 'mean_confidence': 0.64339, 'observed_win_rate': 0.604167, 'gap': 0.039223}, {'bin': '0.7-0.8', 'n': 73, 'mean_confidence': 0.745504, 'observed_win_rate': 0.561644, 'gap': 0.18386}, {'bin': '0.8-0.9', 'n': 29, 'mean_confidence': 0.831956, 'observed_win_rate': 0.793103, 'gap': 0.038852}, {'bin': '0.9-1.01', 'n': 16, 'mean_confidence': 0.934423, 'observed_win_rate': 1.0, 'gap': -0.065577}]}

## Research variants

| Variant | A2 issued / accuracy | Recovered | Recovered correct / graded | Recovered acc | Remaining abstained | Manager added correct / graded | Candidate selected / acc before -> after |
|---|---:|---:|---:|---:|---:|---:|---|
| unknown_surface_overall_fallback | 540 / 0.604 | 19 | 10 / 16 | 0.625 | 135 | 1 / 1 | 275 / 0.7509727626459144 -> 270 / 0.7509881422924901 |
| combined_surface_and_sparse_fallback | 601 / 0.6057347670250897 | 80 | 46 / 74 | 0.6216216216216216 | 74 | 6 / 8 | 275 / 0.7509727626459144 -> 268 / 0.76 |
| sparse_m1_s20_r20 | 586 / 0.6073394495412844 | 65 | 39 / 61 | 0.639344262295082 | 89 | 5 / 8 | 275 / 0.7509727626459144 -> 277 / 0.7587548638132295 |
| sparse_m1_s50_r50 | 579 / 0.6048237476808905 | 58 | 34 / 55 | 0.6181818181818182 | 96 | 5 / 7 | 275 / 0.7509727626459144 -> 275 / 0.7578125 |
| sparse_m1_s100_r100 | 560 / 0.6026871401151631 | 39 | 22 / 37 | 0.5945945945945946 | 115 | 3 / 5 | 275 / 0.7509727626459144 -> 274 / 0.7607843137254902 |
| sparse_m2_s50_r50 | 566 / 0.603415559772296 | 45 | 26 / 43 | 0.6046511627906976 | 109 | 4 / 6 | 275 / 0.7509727626459144 -> 275 / 0.76171875 |
| sparse_m2_s100_r100 | 560 / 0.6026871401151631 | 39 | 22 / 37 | 0.5945945945945946 | 115 | 3 / 5 | 275 / 0.7509727626459144 -> 274 / 0.7607843137254902 |
| sparse_m3_s100_r100 | 550 / 0.6007827788649707 | 29 | 15 / 27 | 0.5555555555555556 | 125 | 1 / 3 | 275 / 0.7509727626459144 -> 275 / 0.7578125 |

## Consistency checks

All consistency checks passed.
