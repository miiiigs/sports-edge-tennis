# December 22 Manager research candidate

Candidate `MANAGER_RESEARCH_EVIDENCE_WEIGHTED_V1`. Classification: `PREVIOUSLY_INSPECTED_HISTORICAL_RESEARCH_NOT_INDEPENDENT_VALIDATION`. No production policy change.

Population: 675 eligible / 624 completed; earlier 478 / 448; later 197 / 176.

## Frozen configuration

- Features: `['logit_a1', 'a2_active_logit_a2_minus_a1']`
- Coefficients: `[0.7859524435561616, 0.3828800022542088]`
- Selection floor: `0.636272`
- Ridge L2: `1.0`
- Frozen on: earlier historical P06 completed fixtures only
- Refit verification: `True`

## Before/after comparison

| Arm | All selected / cov / acc | Earlier acc / cov | Later acc / cov | All Brier | All log loss |
|---|---|---|---|---:|---:|
| actual_manager_v1 | 138 / 20.44% / 64.06% | 60.67% / 20.29% | 71.79% / 20.81% | 0.23632 | 0.66436 |
| fixed_a1_threshold | 294 / 43.56% / 73.09% | 71.71% / 45.19% | 77.14% / 39.59% | 0.20153 | 0.60151 |
| fixed_raw_fallback | 311 / 46.07% / 73.45% | 72.06% / 45.19% | 76.74% / 48.22% | 0.19350 | 0.57543 |
| research_manager_evidence_weighted_v1 | 275 / 40.74% / 75.10% | 75.00% / 40.59% | 75.34% / 41.12% | 0.18718 | 0.56069 |

## Probability quality on all eligible completed fixtures

| Arm | Issued | Graded | Brier | Log loss | Direction accuracy |
|---|---:|---:|---:|---:|---:|
| original_a1 | 675 | 624 | 0.22961634358273228 | 0.6550242569328402 | 0.6362179487179487 |
| original_a2 | 521 | 484 | 0.23579543407552062 | 0.6616394238461195 | 0.6033057851239669 |
| raw_a1_a2_fallback | 675 | 624 | 0.22332546603328637 | 0.63772916467935 | 0.6410256410256411 |
| research_manager_evidence_weighted_v1 | 675 | 624 | 0.22270506286092429 | 0.6357974732113819 | 0.6410256410256411 |
| later_original_a1 | 197 | 176 | 0.22011255973564772 | 0.6368404484767061 | 0.6590909090909091 |
| later_research_manager_evidence_weighted_v1 | 197 | 176 | 0.21734981486150573 | 0.6247773938037869 | 0.6761363636363636 |

## Membership transitions

- candidate_vs_actual_manager: left 275, right 138, shared {'fixtures': 43, 'completed': 40, 'left_correct': 26, 'right_correct': 26}, left-only {'fixtures': 232, 'completed': 217, 'left_correct': 167, 'right_correct': 0}, right-only {'fixtures': 95, 'completed': 88, 'left_correct': 0, 'right_correct': 56}; shared correct 26 / 26
- candidate_vs_fixed_a1: left 275, right 294, shared {'fixtures': 233, 'completed': 217, 'left_correct': 165, 'right_correct': 164}, left-only {'fixtures': 42, 'completed': 40, 'left_correct': 28, 'right_correct': 0}, right-only {'fixtures': 61, 'completed': 58, 'left_correct': 0, 'right_correct': 37}; shared correct 165 / 164
- candidate_vs_raw_fallback: left 275, right 311, shared {'fixtures': 272, 'completed': 254, 'left_correct': 190, 'right_correct': 190}, left-only {'fixtures': 3, 'completed': 3, 'left_correct': 3, 'right_correct': 0}, right-only {'fixtures': 39, 'completed': 36, 'left_correct': 0, 'right_correct': 23}; shared correct 190 / 190

## Selection stability

{'chronological_blocks': 4, 'selected_per_block': [69, 71, 70, 65], 'graded_per_block': [65, 68, 67, 57], 'coverage_per_block': [0.410714, 0.420118, 0.414201, 0.384615], 'accuracy_per_block': [0.753846, 0.75, 0.731343, 0.77193], 'coverage_range': 0.035503, 'accuracy_range': 0.040587}

## Target check

{'historical_target': 'approximately 72-75% graded accuracy at 40-50% coverage', 'candidate_all_accuracy': 0.7509727626459144, 'candidate_all_coverage': 0.4074074074074074, 'candidate_later_accuracy': 0.7534246575342466, 'candidate_later_coverage': 0.41116751269035534, 'target_met_on_historical_all': True, 'not_a_promotion_or_live_claim': True}

## Consistency checks

All consistency checks passed.
