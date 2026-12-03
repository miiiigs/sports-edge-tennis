# Dec 3 A1 timing audit — research only

Source: archived `docs/research/evidence/a1_identity_paired_fixtures_20261129.csv`, Git blob `05c0ea07095fca994df319c9264b8574236e304d`. Independently recomputed from all 3,223 distinct match IDs in the existing private archive, UTC clocks compared at microsecond precision. This is **stored-schedule timing only**, not proof of actual start, immutable issue-time feature visibility or strict player identity. No data acquisition, provider calls, promotion, threshold changes or new rights claims.

| Timing group | N | Original correct | Corrected correct | Net |
|---|---:|---:|---:|---:|
| All archived rows | 3223 | 2023 | 2116 | +93 |
| Cutoff and prediction creation both before stored start; creation not before cutoff | 3140 | 1969 | 2068 | +99 |
| Cutoff before stored start, creation at/after start | 62 | 40 | 34 | -6 |
| Both cutoff and creation at/after stored start | 21 | 14 | 14 | 0 |

The 3,140 timing-eligible subset has 314 corrected gains and 215 losses. Brier 0.230169298 → 0.213482031; log loss 0.657095001 → 0.614909959. Whole archive Brier 0.230351156 → 0.213732892; log loss 0.657541363 → 0.615312236. Timing exceptions are preserved, not deleted or counted as eligible. This is not Brian's separately frozen timing/identity cohort.

| Timing-eligible stratum | N | Original → corrected correct |
|---|---:|---:|
| Challenger hard | 1435 | 880 → 910 |
| Challenger clay | 937 | 592 → 620 |
| ATP main hard | 372 | 254 → 258 |
| Challenger missing surface | 194 | 109 → 136 |
| ATP main missing surface | 202 | 134 → 144 |

396 rows have missing surface in the timing-eligible sample: no surface-specific inference for these. No promotion based on improved pooled accuracy. Next strict gate: exact original player mappings, source available-at clocks, actual match starts, verified surface and tournament edition, no ambiguous mappings, identical frozen evaluation denominator. A2 Dec10: lawful original history and independent opponent-context manifests still needed; do not substitute later outcomes or infer missing histories.

Reproduce using `python ops/validation/a1_archived_timing_audit_20261203.py docs/research/evidence/a1_identity_paired_fixtures_20261129.csv` (private output, contains timing exception IDs).
