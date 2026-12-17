# December 28 Agent 3 denominator reconciliation and conditional shadow audit

Schema `DEC28_A3_CONDITIONAL_AND_DENOMINATOR_AUDIT_V1`. Classification `RETROSPECTIVE_RESEARCH_RECONSTRUCTION_NOT_ORIGINAL_ISSUED`. A3 remains a research/shadow component; no production change.

## 607 versus 613 denominator reconciliation

{'full_roster_total': 681, 'eligible_total': 675, 'excluded_late_lock_total': 6, 'full_roster_counts': {'INSUFFICIENT_MATCHUP_SUPPORT': 613, 'UNKNOWN_SURFACE': 65, 'WEAK_SIGNAL': 3}, 'eligible_counts': {'INSUFFICIENT_MATCHUP_SUPPORT': 607, 'UNKNOWN_SURFACE': 65, 'WEAK_SIGNAL': 3}, 'excluded_reason_counts': {'INSUFFICIENT_MATCHUP_SUPPORT': 6}, 'difference_explained_by_eligible_denominator': True, 'checks': [], 'excluded_fixtures': [{'fixture_id': 133490, 'reason': 'INSUFFICIENT_MATCHUP_SUPPORT', 'tour': 'CHALLENGER', 'locked_at': '2026-11-08T10:03:08.165579Z', 'scheduled_start': '2026-11-08T10:15:00Z'}, {'fixture_id': 133505, 'reason': 'INSUFFICIENT_MATCHUP_SUPPORT', 'tour': 'CHALLENGER', 'locked_at': '2026-11-08T20:02:18.282845Z', 'scheduled_start': '2026-11-08T20:30:00Z'}, {'fixture_id': 133723, 'reason': 'INSUFFICIENT_MATCHUP_SUPPORT', 'tour': 'CHALLENGER', 'locked_at': '2026-11-17T00:03:16.267328Z', 'scheduled_start': '2026-11-17T00:30:00Z'}, {'fixture_id': 133729, 'reason': 'INSUFFICIENT_MATCHUP_SUPPORT', 'tour': 'CHALLENGER', 'locked_at': '2026-11-17T00:03:16.267328Z', 'scheduled_start': '2026-11-17T00:30:00Z'}, {'fixture_id': 133730, 'reason': 'INSUFFICIENT_MATCHUP_SUPPORT', 'tour': 'CHALLENGER', 'locked_at': '2026-11-17T00:03:16.267328Z', 'scheduled_start': '2026-11-17T00:30:00Z'}, {'fixture_id': 133748, 'reason': 'INSUFFICIENT_MATCHUP_SUPPORT', 'tour': 'CHALLENGER', 'locked_at': '2026-11-17T00:03:16.267328Z', 'scheduled_start': '2026-11-17T00:30:00Z'}], 'explanation': '613 is the full 681-row roster count; 607 is the 675-eligible 30-minute-cutoff count. The difference is exactly the six excluded late-lock fixtures, all INSUFFICIENT_MATCHUP_SUPPORT.'}

## Conditional shadow rules on retained reconstruction

### conservative_edge050_shared2_ess1 (slope 4.309692)

| Policy | Used / completed | A1 Brier on used | Blend Brier | Brier delta | Log-loss delta | Candidate before sel/acc | Candidate after sel/acc | Manager v1 added correct/graded |
|---|---:|---:|---:|---:|---:|---|---|---:|
| A1_AGREEMENT_EQUAL_WEIGHT | 62 / 57 | 0.20626757423778952 | 0.20002017752933768 | -0.006247396708451841 | -0.024476334754802043 | 275 / 0.7509727626459144 | 269 / 0.7450199203187251 | 0 / 1 |
| A1_AGREEMENT_ESS_SHRINK_K8 | 62 / 57 | 0.20626757423778952 | 0.19950089620292466 | -0.006766678034864859 | -0.02615041253502104 | 275 / 0.7509727626459144 | 270 / 0.746031746031746 | 0 / 1 |
| A1_AGREEMENT_ESS_SHRINK_K4 | 62 / 57 | 0.20626757423778952 | 0.20003949759542403 | -0.006228076642365493 | -0.024396043694072778 | 275 / 0.7509727626459144 | 269 / 0.7450199203187251 | 0 / 1 |

### conservative_unknown_surface_allowed (slope 3.828259)

| Policy | Used / completed | A1 Brier on used | Blend Brier | Brier delta | Log-loss delta | Candidate before sel/acc | Candidate after sel/acc | Manager v1 added correct/graded |
|---|---:|---:|---:|---:|---:|---|---|---:|
| A1_AGREEMENT_EQUAL_WEIGHT | 87 / 80 | 0.2040251191422501 | 0.19929144111110936 | -0.004733678031140748 | -0.022665345468254383 | 275 / 0.7509727626459144 | 265 / 0.7459677419354839 | 0 / 1 |
| A1_AGREEMENT_ESS_SHRINK_K8 | 87 / 80 | 0.2040251191422501 | 0.19853302584759494 | -0.005492093294655165 | -0.024767083524393163 | 275 / 0.7509727626459144 | 266 / 0.7459677419354839 | 0 / 1 |
| A1_AGREEMENT_ESS_SHRINK_K4 | 87 / 80 | 0.2040251191422501 | 0.1992395120093872 | -0.004785607132862912 | -0.022761105373318657 | 275 / 0.7509727626459144 | 265 / 0.7459677419354839 | 0 / 1 |

## Consistency checks

All consistency checks passed.
