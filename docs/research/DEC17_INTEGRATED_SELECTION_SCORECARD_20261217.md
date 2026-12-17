# December 17 — integrated fixed-roster selection scorecard

Descriptive historical research, not live Model Picks, not a newly trained model,
not a prospective study, not a customer or commercial return claim. No production
changes. The immutable engineering candidate remains 41ab593688671f4dab11b149f85a6a98631f24b8.

## New execution and evidence boundary

Using the existing P06 input from Brian's December 15 research increment, we
verified the three exact SHA-256 hashes in the existing December 18 comparison
and installed the accepted CI wheel in a disposable Python 3.12.16 environment.
The wheel archive digest was independently matched to GitHub artifact 16997360997
(50499c28bd7bc309f07b2374c17432757e9c355de5d2b367ba249b4190a2092a); its internal
wheel hash is 104ee7b957c95c896af2f4d419cef955cf7032756f81ef4c190ab0a8017456e4.
All runtime pins matched the previous release-review constraints; pip check
passed. The scorecard imports the installed native Manager evaluator rather
than implementing a separate Manager rule.

All 681 historical v1 issues replayed from retained original ballots. **Zero
status/reason/side mismatches; zero exact Decimal selected-confidence mismatches.**
The original policy is v1 (0.08/0.06 spreads, 0.50 floor, A3 abstention allowed),
from the source migration and the original issue policy marker. The adapter
maps selected-side probability to the canonical representation contract; it does
not invent persisted prediction IDs, model versions, as-of times or missing
agent histories. This is a decision-layer replay, not a full A1/A2/A3 refit or
proof that a current live policy was active in November.

The fixed historical scope is 681 roster rows, 681 original issues, 663 retained
grades, 675 eligible with lock at least 30 minutes before retained start, 624
completed outcomes known after the original lock and by December 13 00:00 UTC.
Six late locks excluded explicitly. Three retained start/grade clock anomalies
are flagged rather than silently changed, consistent with the previous study.
No fresh threshold tuning; fixed A1 0.692287 and raw A1/A2 fallback 0.6478905
from the accepted comparison. The rejected pool scale is not used. A3 abstained
throughout. A2 explicit abstention permits the unchanged A1 fallback.

## Complete selection-layer comparison — 675 eligible fixtures

| Original or frozen research rule | Selected | Coverage | Completed selected | Correct | Wrong | Accuracy |
|---|---:|---:|---:|---:|---:|---:|
| Actual original Manager | 138 | 20.44% | 128 | 82 | 46 | 64.06% |
| Native accepted wheel, original v1 ballots | 138 | 20.44% | 128 | 82 | 46 | 64.06% |
| Fixed A1 | 294 | 43.56% | 275 | 201 | 74 | 73.09% |
| Fixed raw fallback | 311 | 46.07% | 290 | 213 | 77 | 73.45% |

The already-known historical fixed-arm headlines are reproduced; the new result
is the native exact-head replay and a paired **selection membership account
against the actual historical Manager**, not the solo-agent comparison alone.
A1 and fallback are research-only rules on the same original roster, not
newly-produced Model Picks. The broader fallback has 131 more correct and
31 more incorrect completed picks, not 131 extra commercial wins. Accuracy
is on each arm's selected completed subset; it is not a paired accuracy
improvement on identical selected fixtures.

### What changed in the research-only fallback selection set?

| Transition | Fixtures | Completed | Correct on relevant arm |
|---|---:|---:|---:|
| Retained by both | 56 | 51 | 33 original / 33 fallback |
| Added relative to Manager | 255 | 239 | 180 fallback |
| Removed relative to Manager | 82 | 77 | 49 original |
| Neither | 282 | 257 | n/a |
| Net change | +173 | +162 | +131 |

No shared-side changes; net correct increase is a **selection membership effect**.
Of the 255 added fixtures, 164 had original spread rejection (114/154 completed
correct), 83 two-or-more-abstentions (59/78), and 8 directional disagreement
(7/7; too small for a policy claim). Those are original policy rejection reasons,
not proof of avoidable technical failures or of obtainable prices.

## Later historical development block — 197 eligible, 176 completed

Original-lock split at November 14 00:00 UTC, fixed before this calculation;
this block was previously inspected and is not independent validation.

| Rule | Selected | Coverage | Completed selected | Correct | Wrong | Accuracy |
|---|---:|---:|---:|---:|---:|---:|
| Actual Manager / exact native replay | 41 | 20.81% | 39 | 28 | 11 | 71.79% |
| Fixed A1 | 78 | 39.59% | 70 | 54 | 16 | 77.14% |
| Fixed raw fallback | 95 | 48.22% | 86 | 66 | 20 | 76.74% |

Fallback retains 17, adds 78, removes 24, with 78 selected by neither.
54 completed correct additions minus 16 correct removals = +38 correct;
+9 wrong and +54 total selections. The 78 additions include 47 original spread
rejections, 29 two-or-more-abstentions and 2 directional-disagreement rejections.
This is encouragement for the already-agreed comparison approach, not a reason to
retune or bypass the existing Manager and price qualification.

## Product boundary and immediate next data requirement

Original executable two-sided offered/sharp prices, actual Market/Model Picks
decision rows, publication/delivery and bookmaker/customer settlement evidence
are absent in P06. Accordingly Model Picks metrics, qualified-price coverage,
return, ROI, and delivery conversion are **null, not zero**. Keep the separate
December 15 fixed 46-target and eight intended-selection accounts as separate
operational cohorts; do not combine their denominators with P06 or use later
quotes in place of original decision-time prices. The supplied December 16
handoff recorded 3 MISSING_SHARP_REFERENCE and 5 missing original decisions
among the eight; no additional live query in this execution.

To measure full platform improvement, the next authorized historical export
must bind the same fixture, version, first original run, information cutoff,
price receipt/expiry/state, exact offered and sharp sides, qualification reason,
publication, delivery and bookmaker settlement. Actual current-agent replay
needs original point-in-time inputs and implementation/config identities.
Do not infer these records or manufacture historical profitability.

## Reproducibility

- Native artifact: https://github.com/miiiigs/sports-edge-tennis/actions/runs/49793122372/artifacts/16997360997
- Private data remains local; only aggregate JSON, pure offline scorecard and
  synthetic tests are retained in the review branch.
- Run in the verified wheel environment:
  `python ops/validation/dec17_integrated_selection_scorecard.py --p06-dir <retained-P06-directory> --out <new-output.json>`
- `python -m unittest discover -s tests -p test_dec17_integrated_selection_scorecard.py -v`: 10/10 passed.
- Two full runs yielded byte-identical JSON SHA-256
  `9d795b66d7eb73e1e8dd46c5553d1c4f2750aeff83b8ea9f33e14072b20f64d2`.
- All historic source hashes are embedded in the JSON. No supplier requests,
  database connection, production writes, migrations, deployments, policy
  promotion, HALT release or study activation occurred.

Remote synthetic acceptance (Python 3.13, same transferred wheel): [run 49961989697](https://github.com/miiiigs/sports-edge-tennis/actions/runs/49961989697) **SUCCESS**, all 10 tests passed, pip check and wheel SHA-256 passed. This second run contains no private P06 records and is not an independent historical-data reproduction.
