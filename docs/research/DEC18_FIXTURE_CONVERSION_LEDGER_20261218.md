# December 18 fixture-level conversion ledger and commercial evidence boundary

**Classification:** historical/operational reconciliation, not prospective or
commercial validation. No production write, supplier call, publication,
migration or deployment. Production HALT remains active (verified live read-only
on 2026-12-17: HALT 1 / ENABLE 0 / 610 published decisions unchanged).

Implementation: `ops/validation/dec18_fixture_conversion_ledger.py`
Tests: `tests/test_dec18_fixture_conversion_ledger.py`
Generated aggregate evidence:
`docs/research/evidence/dec18_fixture_conversion_ledger_p06_20261218.json`
and `docs/research/evidence/dec18_fixture_conversion_ledger_product_20261218.json`.
Generated tables:
`docs/research/DEC18_FIXTURE_CONVERSION_LEDGER_P06_20261218.md` and
`docs/research/DEC18_FIXTURE_CONVERSION_LEDGER_PRODUCT_20261218.md`.
Private fixture-level CSVs are written outside the public repository to
`C:\dev\private-evidence\dec18_fixture_conversion_ledger_*_20261218.csv` and
contain one row per roster fixture, preserving every denominator.

## 1. P06 fixed research roster (681 rows / 675 eligible)

The ledger retains all 681 original roster fixtures, including the 6 excluded
late locks and the 18 fixtures without retained grades. It never silently drops
a fixture or classifies missing archive evidence as genuine market
unavailability.

| Stage | Exact classification counts |
|---|---|
| 1 original eligibility | ELIGIBLE 675; EXCLUDED_LATE_LOCK 6 |
| 2 fixture matching | MATCHED_ROSTER_ISSUE 663; MATCHED_ROSTER_ISSUE_NO_GRADE_ROW 18 |
| 3 targeting | TARGETED_ORIGINAL_ISSUE 681 |
| 4 A1 prediction | PREDICTED_SIDE_1 327; PREDICTED_SIDE_2 354 |
| 5 A2 prediction | PREDICTED_SIDE_1 251; PREDICTED_SIDE_2 275; ABSTAINED_INSUFFICIENT_HISTORY 90; ABSTAINED_UNKNOWN_SURFACE 65 |
| 6 A3 prediction | ABSTAINED_INSUFFICIENT_MATCHUP_SUPPORT 613; ABSTAINED_UNKNOWN_SURFACE 65; ABSTAINED_WEAK_SIGNAL 3 |
| 7 Manager decision | CONSENSUS_SELECTED 138; SPREAD_EXCEEDED 233; DIRECTIONAL_DISAGREEMENT 155; TWO_OR_MORE_ABSTENTIONS 155 |
| 8 Manager exclusion reason | NONE 138; AGENT3_ABSTENTION_SPREAD_EXCEEDED 233; DIRECTIONAL_DISAGREEMENT 155; TWO_OR_MORE_ABSTENTIONS 155 |
| 9 bookmaker acquisition attempt evidence | DIAGNOSTIC_ARCHIVE_ROW_PRESENT 628; NO_DIAGNOSTIC_FIXTURE_IN_ARCHIVE_NOT_ACQUISITION_PROOF 53 |
| 10 HTTP/parsing outcome | EVIDENCE_NOT_RETAINED_IN_SUPPLIED_SOURCES 681 |
| 11 bookmaker mapping | DIAGNOSTIC_BINDING_UNKNOWN 628; NO_DIAGNOSTIC_ROW 53 |
| 12 two-sided price availability | COMPOSITE_AFTER_ORIGINAL_LOCK_NOT_EXECUTABLE 116; OTHER_RUN_OR_CUTOFF_NO_COMPOSITE 503; SAME_RUN_CUTOFF_NO_COMPOSITE 9; NO_DIAGNOSTIC_FIXTURE_NOT_MARKET_UNAVAILABLE 53 |
| 13 decision-time validity | NO_ORIGINAL_DECISION_TIME_EXECUTABLE_PRICE_ESTABLISHED 681 |
| 14 price qualification | NOT_ESTABLISHED_NO_EXECUTABLE_PRICE 681 |
| 15 final Model Picks eligibility | UNAVAILABLE_NO_EXECUTABLE_PRICE_OR_DELIVERY 681 |
| 16 private delivery | DELIVERY_LEDGER_NOT_RETAINED_FOR_P06 681 |
| 17 independent receipt | INDEPENDENT_RECEIPT_NOT_RETAINED 681 |
| 18 settlement/sports grade | COMPLETED_KNOWN_BY_CUTOFF 624; NO_GRADE_RECORD 18; CANCELLED 16; RETIRED 15; WALKOVER 3; completed outside lock/cutoff window 5 |
| 19 reconciliation | RECONCILED_TO_ORIGINAL_ROSTER 681 |

For selected arms in the eligible population, the exact cross-archive price
evidence classes are preserved from the verified December 17 crosswalk
(script output SHA-256 `e145e9afca9a2e3dc3669a5a584cebd0a26afe8d508e9b514fc9956f26d0fb91`):

| Arm | Selections | Graded/correct | Price evidence classes | Original executable prices |
|---|---:|---|---|---:|
| Original Manager | 138 | 128 / 82 | 36 later composite, 89 other run/cutoff, 10 no diagnostic, 3 same run/cutoff no composite | 0 |
| Fixed A1 | 294 | 275 / 201 | 42 later composite, 228 other run/cutoff, 24 no diagnostic | 0 |
| Fixed raw fallback | 311 | 290 / 213 | 55 later composite, 230 other run/cutoff, 25 no diagnostic, 1 same run/cutoff no composite | 0 |

The 628 diagnostic overlaps have unknown binding/pair fields; the 116 later
composites are at least 7,164.674309 seconds after the original lock (minimum
1h 59m 24.674309s). These are archive evidence counts, not proof that no price
ever existed, and not original-time executable prices.

## 2. Operational fixed roster (67 fixtures, 2026-12-01, run 2876)

Source: retained read-only local snapshot CSV
`product_account_fixed_roster_20261215.csv` from production snapshot data
through 13 December 2026; its SHA-256 is recorded in the committed aggregate
JSON. The roster is the complete `prediction_run_targets` membership for run
2876 (67 unique Challenger fixtures), preserved without later filtering.

| Stage | Exact count |
|---|---:|
| Roster targeted | 67 |
| A1 first-issue prediction | 67 PREDICTED |
| A2 first-issue prediction | 36 PREDICTED; 31 ABSTAINED (20 unknown surface, 10 insufficient history, 1 insufficient point history) |
| A3 first-issue prediction | 0 PREDICTED; 67 ABSTAINED (47 insufficient matchup support, 20 unknown surface) |
| Manager first-issue selections | 10 CONSENSUS; 1 additional fixture selected in a later evaluation = 11 ever selected |
| Manager exclusion reasons (never consensus) | 31 TWO_OR_MORE_ABSTENTIONS, 17 AGENT3_ABSTENTION_SPREAD_EXCEEDED, 8 DIRECTIONAL_DISAGREEMENT |
| Retained raw odds observations | 20 fixtures with retained odds; 47 no retained odds observation |
| Open two-sided sharp snapshot retained | 20 fixtures; 7 of those are among any-Manager-selected; 6 of 7 fail price qualification |
| Price-qualified `BET` | 1 fixture (134636), 7 published repeated evaluations |
| Published decision fixture | 1 (7 rows, all later settled canonical LOST) |
| Retained individual delivery receipts | **0 rows - unavailable evidence, not proof of zero delivery** (67 affected) |
| Independent receipt | unavailable in retained source (67 affected) |
| Settlement recorded | 1 fixture / 7 decision rows; 66 no settlement record |
| First unsupported stage | MANAGER_SELECTION 56; PRICE_QUALIFICATION 6 (4 STALE_MARKET, 1 NO_MODEL_EDGE_VS_SHARP, 1 PROBABILITY_FLOOR); BOOKMAKER_ACQUISITION 4 (2 MISSING_SHARP_REFERENCE, 2 NOT_MANAGER_ELIGIBLE); DELIVERY_RECEIPT_UNAVAILABLE 1 |
| Reconciliation | 67/67 unique fixture IDs, no duplicates, no impossible lifecycle transition |

Retained source limits:

- HTTP/parsing/bookmaker-mapping outcomes are not linkable to individual
  fixtures in the retained `oddspapi_request_ledger`; this is recorded as missing
  source evidence, not as a market-unavailability verdict.
- No individual delivery receipt exists for the one published fixture; this is
  unavailable evidence, not zero delivery.
- The snapshot predates the December 17 warm-cache omission correction. That
  correction is implemented on the review branch (`oddspapi_odds.py`, `batch.py`,
  `pending_acquisition_review.py`) and covered by the focused warm-omission
  regression suite and full CI; it does not retroactively create P06 or snapshot
  acquisition evidence.

## 3. Ledger and denominator checks

`validate_ledger` fails closed on duplicate fixture IDs, invalid IDs, mixed
source populations, missing stage values, cutoff after lock, eligible rows
violating the 30-minute lead, P06 Manager consensus with A2 abstained, published
decisions without a price-qualified BET, and settlement without publication.
Both generated ledgers passed with zero problems. The P06 ledger is a left-join
style reconciliation over the full 681 roster; no fixture was lost or inflated.

## 4. Commercial performance

**Status: `UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES`.**

For the 675 eligible P06 fixtures and each evaluated selection arm, the supplied
archives establish **zero original-time executable two-sided offered/sharp price
pairs**. The ten named two-sided isolated verification fixtures have zero overlap
with P06. Therefore flat-stake ROI, total units risked/returned, drawdown, losing
streaks, odds distribution, price-qualified selection count, publication,
delivery and customer fills remain unavailable (`null`), not zero and not
inferred from later closing prices or reciprocal probabilities.

The operational 67-fixture roster demonstrates that published decisions do exist
in retained production history (one fixture with seven published evaluations),
but it provides no customer fill, independent receipt or independently retained
delivery evidence, and its price availability is snapshot retention rather than
decision-time proof. Commercial launch evaluation remains blocked by missing
original-time price/receipt evidence and authorization for forward capture.

## 5. Reproduction

```powershell
python ops/validation/dec18_fixture_conversion_ledger.py `
  --p06-dir <retained-P06> --price-dir <private-price-capsules> `
  --out-json docs/research/evidence/dec18_fixture_conversion_ledger_p06_20261218.json `
  --out-markdown docs/research/DEC18_FIXTURE_CONVERSION_LEDGER_P06_20261218.md `
  --fixture-csv <private-path>/p06_ledger.csv --check

python ops/validation/dec18_fixture_conversion_ledger.py `
  --product-account-csv <retained-product-account-csv> `
  --out-json docs/research/evidence/dec18_fixture_conversion_ledger_product_20261218.json `
  --out-markdown docs/research/DEC18_FIXTURE_CONVERSION_LEDGER_PRODUCT_20261218.md `
  --fixture-csv <private-path>/product_ledger.csv --check
```

The private price capsules are extracted from the verified 11 December archive
members (`November_model_receipts.zip`, `December_price_join_receipts.zip`) and
the committed isolated-verification evidence file; all four SHA-256 digests are
enforced by the existing December 17 crosswalk script.
