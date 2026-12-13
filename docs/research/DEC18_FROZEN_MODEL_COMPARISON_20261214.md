# 18 December frozen-input model comparison — executed 14 December 2026

Scope: the P02/P04/P07 comparison shapes described in the 13 December
implementation kit (`model_compare/README.md`) — Agent 1, simple Elo, the actual
Manager and a research policy — run against the **frozen** 13 December export.
No database, no provider, no network, no production row.

Result: **A1, A2 and the actual Manager comparison is complete and reproducible on
the frozen 681-fixture roster. The simple-Elo arm cannot be computed from the
supplied inputs and is reported missing rather than estimated. A genuine
per-tour discrepancy in the prior handover table is identified below.**

## 1. Inputs (hashes verified)

| File | Bytes | SHA-256 |
|---|---:|---|
| `p06/roster.jsonl` | 82 955 | `01e85039548e570309b9e25114c05e6a2286caa751de44ee364b579951566b2b` |
| `p06/issues.jsonl` | 426 941 | `53283010f1ac2f02d3fe5b28284d7691bc5721aacc6a8465b153d4c4e8ae0e59` |
| `p06/grades.jsonl` | 92 169 | `d360f2ba3597cbae393f2d47b922d47897189b245ab4558a2907863e667eeeb9` |
| `p06/export_summary.json` | 193 | `8261ac74c91b07917f96f99ec64798ee106bf870602c98b267d3b240a8105fdd` |

These three digests are identical to the `evidence_files` block emitted by the
supplied `manager_replay.py` run, so the comparison below is bound to the same
bytes the private handover used. The files were also covered by the archive
manifest verified in `docs/recovery/RECOVERY_PROVENANCE_20261214.md`.

Command:

```powershell
python ops/validation/dec18_frozen_model_comparison_20261214.py ^
  --p06-dir <handover>/p06 --grade-at 2026-12-13T00:00:00Z ^
  --out-json <out>/dec18_comparison.json
```

## 2. Cohort

| Measure | Value |
|---|---:|
| Eligible roster | 681 |
| ATP main | 76 |
| Challenger | 605 |
| Original issues | 681 (0 outside the roster, 0 missing) |
| Grades | 663 |
| Agent 3 state | abstained 681 / active 0 |

Grading rule: `COMPLETED` only, `known_at <= 2026-12-13T00:00:00Z`. Cancelled,
retired, walkover and unresolved fixtures stay in the roster and are counted as
ungraded rather than dropped.

## 3. Arms on identical fixtures

| Arm | Issued | Graded | Correct | Accuracy | Wilson 95% | Brier | Log loss |
|---|---:|---:|---:|---:|---|---:|---:|
| Agent 1 surface Elo | 681 | 647 | 410 | 63.37% | 0.596–0.670 | 0.23041 | 0.65664 |
| Agent 2 hierarchical Markov | 526 | 488 | 295 | 60.45% | 0.561–0.647 | 0.23561 | 0.66129 |
| Actual Manager (consensus) | 138 | 128 | 82 | 64.06% | 0.555–0.719 | — | — |
| Simple overall Elo | — | — | — | **unavailable** | — | — | — |

Manager status split: 138 `CONSENSUS`, 543 `NO_BET`.
Manager reason split: 138 `NONE`, 233 `AGENT3_ABSTENTION_SPREAD_EXCEEDED`,
155 `TWO_OR_MORE_ABSTENTIONS`, 155 `DIRECTIONAL_DISAGREEMENT`.

A1/A2 orientation on the same fixtures: 371 agree, 155 disagree,
155 incomparable (one arm abstained).

## 4. Why the Elo arm is missing (not estimated)

`overall_elo_p1(rating_1, rating_2)` needs the **original** point-in-time overall
rating for both players. The frozen export carries `runner_id`, `as_of`,
`locked_at`, votes, stored Manager and grades — no rating values.

Brian's own Elo research inputs were inspected before drawing that conclusion:

| Input inspected | Content | Ratings? |
|---|---|---|
| `model_coverage/source/November_model_receipts.zip` → `baseline/out/november.csv` (1 003 rows) | match, prediction, run, version, tour, round, date, `A1`, `market`, `win1`, correctness and timing flags | **no** — no rating or Elo column |
| `reference/11_december/Models/elo_shortlist.json` | aggregate comparisons (n = 1 025: overall Elo 63.90% / Brier 0.21887; surface A1 64.10% / Brier 0.21798) | **no** — results only |
| `reference/11_december/Models/Findings.md` | the 50%-coverage floor comparison: corrected A1 353/476 (74.16%) at floor .648708; corrected overall Elo 362/488 (74.18%) at floor .6569773 | quoted, not recomputable |

So the comparator is genuinely unavailable **for our roster**: the inputs contain
his aggregates and per-fixture A1/market probabilities, not the original rating
pair per fixture that the formula needs. Substituting the 2026-11 evidence files
from `docs/research/evidence/a1_*` would supply a *later* rating and a false
comparison. The helper's own contract forbids it:

> "A later rating is not made point-in-time by applying the formula here."

The arm therefore reports `UNVERIFIABLE_MISSING_ORIGINAL_RATINGS` with zero issued.
Brian's 362/488 figure is recorded as **his** measurement on **his** 1 025-fixture
November cohort, not as ours.

## 5. Independent reproduction of the Manager/A3 ablation

`model_compare/reference/Graph/scripts/manager_replay.py` was run unchanged
against the same frozen files with the local candidate source
(`PYTHONPATH=src`, no database). Its `summary.ALL` block reproduces the handover's
P06 table exactly:

| Measure | Handover | This run |
|---|---:|---:|
| Eligible | 681 | 681 |
| Stored Manager reproduced | 675 | 675 |
| Stored Manager disagreements | 0 | 0 |
| Agent 3 active | 0 | 0 |
| Agent 3 abstained | 675 | 675 |
| With-A3 issued | 138 | 138 |
| Without-A3 issued | 138 | 138 |
| Added / removed / reversed | 0 / 0 / 0 | 0 / 0 / 0 |
| Shared graded | 126 | 126 |
| Correct | 81 | 81 |
| Shared Brier / log-loss delta | 0.0 / 0.0 | 0.0 / 0.0 |

Because Agent 3 abstained on every fixture, silencing it cannot change a decision.
Zero active votes is a valid result and was not forced.

## 6. Finding: the prior per-tour split is not reproducible

The handover's P06 table reports ATP/Challenger issued as **42 / 96** and graded as
**39 / 87**. The frozen export, replayed with the unchanged helper, yields:

| Tour | Eligible | Issued | Graded | Correct |
|---|---:|---:|---:|---:|
| ATP_MAIN | 76 | **4** | 3 | 2 |
| CHALLENGER | 605 | **134** | 123 | 79 |

Eligibility matches the handover exactly (76 / 605) and the totals match exactly
(138 issued, 126 graded, 81 correct), but the split does not. A 55% issuance rate
on 76 ATP fixtures would require 42 selections; the frozen record contains 4.

Membership was then reconciled independently, using original fixture identities
rather than tour labels:

- all 138 Manager `CONSENSUS` fixtures were joined to Brian's
  `baseline/out/november.csv` by **canonical match id** (not by name or date);
- 128 of 138 join (10 are not in his 1 003-row November capsule);
- the joined rows agree with the roster's tour on **100%** of matches
  (125 Challenger, 3 ATP, 0 disagreements);
- no alternative two-way partition of the 138 reproduces 42/96: not by
  `policy_version` (all v1), selected side (66/72), Manager reason (all `NONE`),
  A2 status (all `PREDICTED`), or month (all 2026-11);
- the closest plausible reading is qualifying/main draw — 43 qualifying vs
  95 main-including-unjoined — which is consistent with a column-label error in
  the prior table rather than a membership difference.

Recorded as an unreproducible presentation figure, not reconciled by force.
Nothing in the current code depends on the per-tour split.

## 7. What this does and does not establish

Establishes, on verified frozen bytes:

- the three-arm comparison (A1, A2, actual Manager) on one identical 681-fixture
  roster, with unpublished-in-roster slots retained;
- the Manager/A3 ablation reproduces the prior accepted result with zero change;
- Agent 3 contributes nothing on this roster because it never votes.

Does not establish: the Elo arm (§4), any offered price, executable odds, ROI, or a
forecast about 18 December fixtures. **No December-18 fixture, price or schedule
input exists in any supplied archive**, so a genuine same-day predictive
comparison cannot be formed under HALT without supplier traffic, which is not
authorised. This document therefore completes the frozen-input comparison and
records the date-specific comparison as blocked on inputs, not on code.

## 8. Equal-coverage, calibration and tour breakdown

Equal coverage is defined without looking at any outcome: each arm ranks its graded
fixtures by **its own selected-side confidence** and keeps the top `k`, where `k` is
the number of fixtures the shipped Manager actually issued (138). No threshold is
tuned on the evaluation set.

| Arm | Selected | Correct | Accuracy |
|---|---:|---:|---:|
| A1 surface Elo | 138 | 102 | **73.91%** |
| A2 hierarchical Markov | 138 | 92 | 66.67% |
| Actual Manager | 128 | 82 | 64.06% |

At the Manager's own coverage, A1's confidence ranking was the most accurate of the
three arms on this roster. That is a ranking statement on frozen November data, not
a forward claim and not a licence to retune the Manager.

### By tour

| Tour | Roster | A1 graded / acc | A2 graded / acc | Manager graded / acc |
|---|---:|---|---|---|
| ATP_MAIN | 76 | 70 / 68.57% | 31 / 51.61% | 3 / 66.67% |
| CHALLENGER | 605 | 559 / 63.15% | 457 / 61.05% | 125 / 64.00% |

The ATP Manager sample is three graded decisions: it carries no evidential weight
on its own and is reported only so the denominator is visible.

### Calibration (reliability bins, selected-side probability)

| Bin | A1 n / mean conf / win rate | Manager n / mean conf / win rate |
|---|---|---|
| 0.50-0.60 | 187 / 0.5492 / 58.82% | 53 / 0.5566 / 62.26% |
| 0.60-0.70 | 180 / 0.6473 / 54.44% | 37 / 0.6378 / 64.86% |
| 0.70-0.80 | 152 / 0.7479 / 73.68% | 25 / 0.7379 / 56.00% |
| 0.80-0.90 | 92 / 0.8429 / 71.74% | 10 / 0.8405 / 80.00% |
| 0.90-1.01 | 18 / 0.9282 / 83.33% | 3 / 0.9454 / 100.00% |

A1 is over-confident in the 0.60-0.70 bin (10.3 points) and 0.80-0.90 (12.6 points);
the Manager's 0.70-0.80 bin is under-confident. Bins with fewer than ~30 graded
fixtures are descriptive only.

### Model Picks arm

Not reconstructed. Model Picks are publication-eligible selections and require an
executable two-sided offered price at decision time; the frozen export contains no
odds, so the arm is reported **missing**, not zero. Producing it needs the original
price evidence, which is the same missing input as C24/C48.

Full machine-readable output: `dec18_comparison.json`
(`by_tour`, `calibration`, `equal_coverage`, `model_picks`).
