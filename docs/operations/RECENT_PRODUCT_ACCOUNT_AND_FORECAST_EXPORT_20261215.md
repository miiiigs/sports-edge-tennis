# Recent fixed-roster product account and forecast export — 15 December 2026

This is a read-only engineering and descriptive research increment. It does not
change the Manager, thresholds, publication control, accepted scientific
findings or any production deployment. HALT remains intact. No supplier call,
production write, publication, credential use or spend was performed.

## 1. Recent retained predecision roster (runs 3435 and 3436)

The generator `sports_edge_tennis.validation.recent_product_account` reuses the
frozen first-issued production ordering (`prediction_run_targets` joined to
completed, non-experiment `prediction_runs` with contract
`predictive_agent_result_v1`, ordered by `prediction_finalized_at` then
`prediction_run_id`) over the explicit retained run roster. It runs one
repeatable-read, read-only transaction and writes private fixture-level CSV and
JSON outside the public repository.

Measured at snapshot cutoff `2026-12-15T15:05:46Z`:

| Account item | Result |
|---|---:|
| Roster runs | 3435 (43 targets), 3436 (3 targets) |
| Roster membership rows | 46 |
| Distinct fixtures | 46 (zero overlap between runs) |
| Tour / draw | 46 CHALLENGER, 46 MAIN |
| First-issued in runs 3435/3436 | **0** |
| Later evaluations only | **46** |
| Completed production evaluation rows up to cutoff | 911 (12–26 per fixture) |
| First-issue run distribution | 3398:4, 3405:5, 3406:4, 3407:14, 3421:6, 3422:1, 3424:5, 3428:7 |
| Recorded decisions up to cutoff (all runs) | 376 `NO_BET` rows across 28 runs |
| Distinct fixtures with at least one decision | 45 |
| Fixtures with no recorded decision row | 1 |
| Decisions attached to roster runs 3435/3436 | 0 |
| Decision reason counts | `NOT_MANAGER_ELIGIBLE` 308, `MISSING_SHARP_REFERENCE` 37, `MARKET_SUSPENDED` 18, `MISSING_MARKET` 6, `PROBABILITY_FLOOR` 6, `NO_MODEL_EDGE_VS_SHARP` 1 |

The roster contains **no original first issue**. Runs 3435 and 3436 are repeated
evaluations of 46 fixtures already first issued in runs 3398–3428. The 376
decision records are repeated per-run records over 45 distinct fixtures, not 376
unique picks and not a 46-fixture decision denominator.

### Outcome evidence at the cutoff

| Evidence state | Fixtures |
|---|---:|
| `COMPLETED_WITH_WINNER` | 6 |
| `MISSING_RESULT_OBSERVATION_AFTER_START` | 32 |
| `NO_RESULT_OBSERVATION_NOT_YET_STARTED` | 8 |
| Completed outcomes | 6 |
| Ungraded / missing evidence | 40 |

Missing result observations are preserved as missing; they are not converted to
zero, pending win/loss or void outcomes. Metrics below are therefore
descriptive on a six-completed-fixture subset only and carry no activation,
prospective or customer claim.

### First-issue original forecasts on the 46 roster fixtures

| Arm | Issued | Abstained / NO_BET | Graded completed | Correct | Accuracy | Mean Brier | Mean log loss | Ungraded issued |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A1 Surface Elo | 46 | 0 | 6 | 5 | 0.833333 | 0.128496 | 0.430828 | 40 |
| A2 Hierarchical Markov | 34 | 12 | 6 | 5 | 0.833333 | 0.150062 | 0.478528 | 28 |
| Actual Manager | 8 | 38 | 2 | 2 | 1.000000 | 0.057163 | 0.272611 | 6 |
| Agent 3 Intransitivity | 0 | 46 | 0 | null | null | null | null | 0 |

Agent 3 has no active forecast and its score status is explicitly
`UNAVAILABLE_NO_COMPLETED_OUTCOME_EVIDENCE`; missing/abstained arms are not
scored as losses or zero outcomes.

## 2. Version-bound original-forecast export adapter

`sports_edge_tennis.validation.original_forecast_export` is the smallest
adapter required by the supplied neutral `model_compare/compare_models.py`
consumer. It exports three byte-bound neutral JSON files (`roster.json`,
`forecasts.json`, `grades.json`) plus a private input-bundle file and manifest.

Exact bindings and safeguards:

- one canonical first-issued production issue per fixture, bound to exact
  `match_version_id`, `original_run_id`, `issue_id`, ordered player IDs,
  information cutoff, lock clocks and canonical input bundle digest;
- stored original records are classified `ORIGINAL`; later evaluations are not
  promoted to first issue and no replay/reconstruction basis is claimed;
- probabilities are oriented from selected-side confidence to player-one using
  exact Decimal arithmetic and emitted as full-precision decimal text (including
  side-two complement without float conversion or display rounding);
- only completed, non-experiment `predictive_agent_result_v1` production runs
  with an explicit issue-time point-in-time match version are eligible; missing
  first issues retain their roster slot with null bindings and no forecast;
- arms are bound to caller-supplied real implementation/configuration hashes and
  frozen timestamps; no fabricated code or configuration identity is generated;
- internal database clocks are referenced explicitly as
  `internal_database_clock_only` with `independent_external_receipt=false`.
  No independent receipt timestamp is fabricated;
- export manifest records `study_activated=false`,
  `prospective_validation_established=false` and
  `independent_receipt_timestamps_fabricated=false`.

Fixture-level neutral exports remain private outside the public repository.

## 3. OddsPapi rate-limit versus request-quota handling

`oddspapi._get_json` now distinguishes documented HTTP 429 body codes without
logging provider text:

- `RATE_LIMITED`: bounded retry honoring `retryMs` (with the existing sleep cap
  of 5 seconds), recorded as `HTTP_429` on the request ledger.
- `REQUEST_LIMIT_EXCEEDED`: immediate fail-closed stop with **no retry and no
  sleep**, ledger `error_kind=REQUEST_LIMIT_EXCEEDED`;
  `provider_failures` classifies it as `CLIENT_ERROR` with
  `failover_eligible=false` rather than temporary `RATE_LIMIT`.
- Legacy/unlabelled 429 responses retain the existing bounded cooldown path.

## 4. Targeted acceptance

Targeted tests cover the recent-cohort accounting, full-precision Decimal
orientation, neutral field binding, missing-first-issue fail-closed behavior,
create-exclusive sealed output, and the two OddsPapi 429 classes. Remote CI on
the exact pushed successor is sealed in the private evidence package.

The sanitized public commit range since `5e571335` contains only engineering
code, tests and aggregate documentation; no fixture-level proprietary data,
supplier evidence, credentials or restricted research were added.
