# December 22 Agent 3 soft common-opponent research

Version `A3_RESEARCH_SOFT_COMMON_OPPONENT_V1`. Classification: `RETROSPECTIVE_RESEARCH_RECONSTRUCTION_NOT_ORIGINAL_ISSUED`. Production A3 unchanged.

Snapshot: {'loaded_history_rows': 133889, 'completed_visible_match_rows': 128253, 'indexed_match_count': 128253, 'target_rows': 675, 'original_a3_reason_counts': {'INSUFFICIENT_MATCHUP_SUPPORT': 613, 'UNKNOWN_SURFACE': 65, 'WEAK_SIGNAL': 3}}

| Variant | A3 issued | A3 accuracy | A3 Brier | A3 log loss | A1 Brier on same | Blend Brier | Blend delta | Manager added correct/graded |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative_edge050_shared2_ess1 | 70 | 0.7076923076923077 | 0.23524874537847684 | 0.6635791059158329 | 0.21419015122369242 | 0.21442625641465768 | 0.00023610519096525784 | 0 / 0 |
| conservative_unknown_surface_allowed | 95 | 0.7159090909090909 | 0.23445883115699998 | 0.662006538825723 | 0.21008088215188636 | 0.20998968674501703 | -9.119540686933214e-05 | 0 / 0 |
| relaxed_edge025_shared2_ess1 | 99 | 0.75 | 0.23120372352338636 | 0.6554611932200293 | 0.20402489659825002 | 0.2071282059137556 | 0.0031033093155055924 | 1 / 1 |
| strict_edge050_shared3_ess2 | 70 | 0.7076923076923077 | 0.23524874537847684 | 0.6635791059158329 | 0.21419015122369242 | 0.21442625641465768 | 0.00023610519096525784 | 0 / 0 |

## Earlier-block calibrated soft-network score (research only)

The one-parameter logistic scale is fitted on the earlier historical block only and applied unchanged to both blocks; it is not a production calibration.

| Variant | Slope | A3 calibrated accuracy | A3 cal Brier | A3 cal log loss | A1 Brier on same | Cal blend Brier | Cal blend delta | Cal blend log-loss delta |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative_edge050_shared2_ess1 | 4.309692 | 0.7076923076923077 | 0.2101035991367846 | 0.6119323479992301 | 0.21419015122369242 | 0.20620312721916537 | -0.007987024004527055 | -0.026752180974479622 |
| conservative_unknown_surface_allowed | 3.828259 | 0.7159090909090909 | 0.20867972568517051 | 0.6104043373345674 | 0.21008088215188636 | 0.20390209532461642 | -0.006178786827269939 | -0.024555540859729996 |
| relaxed_edge025_shared2_ess1 | 4.813078 | 0.75 | 0.18899731740489772 | 0.5657137234250412 | 0.20402489659825002 | 0.19103560537330405 | -0.012989291224945965 | -0.04110729269274749 |
| strict_edge050_shared3_ess2 | 4.309692 | 0.7076923076923077 | 0.2101035991367846 | 0.6119323479992301 | 0.21419015122369242 | 0.20620312721916537 | -0.007987024004527055 | -0.026752180974479622 |

## Manager research-candidate impact of calibrated A3 blend

| Variant | Candidate before selected / acc | Candidate with calibrated A3 selected / acc |
|---|---|---|
| conservative_edge050_shared2_ess1 | 275 / 0.7509727626459144 | 268 / 0.744 |
| conservative_unknown_surface_allowed | 275 / 0.7509727626459144 | 264 / 0.7449392712550608 |
| relaxed_edge025_shared2_ess1 | 275 / 0.7509727626459144 | 264 / 0.7398373983739838 |
| strict_edge050_shared3_ess2 | 275 / 0.7509727626459144 | 268 / 0.744 |

## Consistency checks

All consistency checks passed.
