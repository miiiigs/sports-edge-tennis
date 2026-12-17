# December 17 — original-price cross-archive reconciliation

A completed new historical evidence-join on the identical original P06 roster, not another forecast export or a claim of priced return. The accepted frozen policy and fixed research thresholds remain unchanged.

Verified the three original P06 input hashes again. Recovered the December 11 archive's private price-join capsules (1,003 November diagnostic rows, 501 survivor rows, 15 direct decision-lineage rows on seven fixtures), and verified all three member SHA-256 hashes against Brian's provenance record. Independently retrieved the ten named two-sided isolated-price fixture observations from the accepted Git revision and matched the exact SHA-256 listed by Brian. Data remains private; only the aggregate output is committed. The original scorecard supplies the exact eligibility, grade and selection rules.

## Fixture / original-clock accounting

- 628 of 681 original fixtures occur in the 1,003-row November diagnostic; 53 do not.
- Only nine match both the original prediction run and exact forecast cutoff; all nine have no archived composite. Within the 675 eligible fixtures only five exact matches remain.
- The other 619 matched fixtures have later forecast cutoffs; 503 have no composite and 116 have a composite. All 116 inferred composite observation clocks are later than the original lock, minimum 7,164.674309 seconds (1h 59m 24.674309s). The exact archived original-lock field agrees with P06 on all 116. These are inferred composite times, not actual provider receipt attestations.
- The 628 diagnostic overlaps have unknown price-pair and binding fields. 52 survivor rows share a fixture with P06; 51 also match the later diagnostic prediction ID, not the original P06-run binding.
- The ten separate named two-price fixtures have no P06 fixture overlap. One of seven separately retained direct-decision-lineage fixtures overlaps (one BET/OFFERED_SELECTION row with decision and publication later than original lock). No original run binding or delivery record is established by that row.

## Eligible selections on the unchanged fixed roster

| Original/frozen arm | Selections | Graded | Correct | No diagnostic fixture | Other run/cutoff, no composite | Exact run+cutoff, no composite | Later composite |
|---|---:|---:|---:|---:|---:|---:|---:|
| Actual original Manager | 138 | 128 | 82 | 10 | 89 | 3 | 36 |
| Fixed A1 | 294 | 275 | 201 | 24 | 228 | 0 | 42 |
| Fixed raw A1/A2 fallback | 311 | 290 | 213 | 25 | 230 | 1 | 55 |

The columns account for every selected fixture exactly once per arm. The JSON also has the later block, each tour, and all retained/eligible populations. No supplied archive establishes original executable two-sided offered/sharp prices for these selections; zero is an *evidence count*, not a finding that no price ever existed. Actual Model Picks qualification, publication, delivery, fills and ROI remain unknown. Do not substitute reciprocal composite probabilities, later quotes, or odds from another fixture. This is a concrete closure of the available cross-archive join, not commercial validation.

## Integrated probability performance on identical completed fixtures

The new aggregate also measures raw A1/A2 combined probability quality without conditioning on selection: the 624 completed eligible original fixtures are common to both the original A1 output and the fixed raw pool with explicit A1 fallback. Both Brier and log loss are lower for the combined research approach.

| Same completed population | N | A1 Brier | Raw fallback Brier | A1 log loss | Raw fallback log loss | A1 / raw correct direction |
|---|---:|---:|---:|---:|---:|---:|
| All eligible complete | 624 | .22962 | .22333 | .65502 | .63773 | 397 / 400 |
| Both A1 and A2 active | 484 | .23588 | .22777 | .66840 | .64610 | 300 / 303 |
| Later eligible complete | 176 | .22011 | .21640 | .63684 | .62300 | 116 / 119 |
| Later, both agents active | 131 | .21787 | .21288 | .63392 | .61532 | 88 / 91 |

On the identical 484 active-agent fixtures, A2 alone scored .23580 Brier and .66164 log loss (292 correct); the raw pool had lower loss than either original agent individually. In the active-only tour slices the raw pool Brier was .21523 versus .21880 for A1 in ATP (31 fixtures) and .22863 versus .23705 for A1 in Challenger (453 fixtures). The earlier whole roster and later block are previously inspected; ATP sample is small. This supports the unchanged research combination, not a promotion decision or an independent prospective claim. A3 did not participate in this historical packet. The 140 completed A2-abstention rows use the original A1 fallback. No claim of whole-system commercial performance until the price, decision and delivery stages can be measured.

## Execution and reproducibility

Using the exact accepted wheel previously verified, two independent local invocations returned byte-identical aggregate output, SHA-256 `e145e9afca9a2e3dc3669a5a584cebd0a26afe8d508e9b514fc9956f26d0fb91`. Eleven synthetic regression tests passed. No supplier, production/database calls, deployment, new study activation or policy promotion. Run against the exact four price sources, named and hashed in the script, and the same P06 input directory:

```
python ops/validation/dec17_original_price_crosswalk.py --p06-dir <retained-P06> --price-dir <private-price-capsules> --out <new-json>
python -m unittest discover -s tests -p test_dec17_original_price_crosswalk.py
```
