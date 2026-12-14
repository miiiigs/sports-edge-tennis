# Frozen 28-day prospective comparison preparation — 15 December 2026

Status: **prepared, not activated, not externally attested, no prospective
evidence produced.** This document and
`sports_edge_tennis.validation.prospective_28_day_plan` define the predeclared
protocols only. They do not read a database, run a model, inspect outcomes,
alter a Manager rule or threshold, or change any existing study definition.
Both the archival prospective policy registry and Brian's separate
original-forecast protocol are preserved side by side.

## Two separate protocols preserved without substitution

The prepared specification carries **two distinct, separately identified
protocols**. Neither replaces, aliases or overrides the other.

### 1. Archival prospective policy registry A–D

The four arms are the existing immutable entries in
`sports_edge_tennis.validation.prospective_policy_registry.POLICIES`:

| Arm | Experiment id | Selection policy | Threshold |
|---|---|---|---:|
| A | `prospective-production-as-issued-v1` | `existing_runner_manager_v1` | none (production as issued) |
| B | `prospective-corrected-a1-primary-v1` | `a1_selective_frozen_six_decimal_v1` | `0.668060` |
| C | `prospective-corrected-manager-c-narrow-v1` | `manager_c_uncalibrated_mean_floor60_narrow_v1` | `0.7070145` |
| D | `prospective-corrected-a1-secondary-v1` | `a1_selective_frozen_six_decimal_v1` | `0.648708` |

The Manager C rule remains `C_uncalibrated_mean_floor60`.

### 2. Brian's agreed separate original-forecast protocol

| Field | Frozen value |
|---|---|
| Protocol id | `BRIAN_ORIGINAL_FORECAST_PROTOCOL_V1` |
| A1 threshold | `0.692287` |
| Fallback threshold | `0.6478905` |
| Primary paired comparison | fallback versus exact-snapshot overall Elo paired Brier score |
| Coverage requirement | fallback coverage at least A1 coverage |

This protocol does **not** use the archival policy-registry thresholds. It is
retained independently in `protocols.original_forecast_protocol` (and its
top-level mirror) while the archival registry remains in
`protocols.archival_prospective_policy_registry` (and its top-level mirror).
`verify_spec` rejects any substitution between the two.

The existing reporting checkpoints remain those of
`prospective_reporting_v2.REPORTING_CHECKPOINTS` (including 100, 200, 300, 600
and 1000). The independent-evidence minimum references remain the existing
`MIN_CALENDAR_DAYS = 30` and `MIN_FIRST_ISSUED_SETTLED = 200` constants. None is
edited by this preparation.

## Window and population

- Freeze boundary `T` must be a timezone-aware future instant not before the
  previous validation horizon (`VALIDATION_END`, 21 November 2026).
- Evaluation window: `[T, T + 28 days)`.
- Settlement snapshot: `T + 35 days` (7-day settlement grace), matching the
  existing `manager_c_original_source.make_manifest` envelope contract.
- Population: original first-issued production predictions with issuance at or
  after `T` and scheduled start inside the 28-day window; experiments and
  non-production runs excluded; main-draw verification required.
- Every arm is scored on the same original membership. Missing, abstained,
  late, unknown-timing and unavailable-price records stay visible in their
  original denominators; no imputation as correct or wrong.
- Accuracy is reported with coverage; Brier/log loss use the correctly oriented
  probability; calibration bins include counts; proper-score uncertainty is
  clustered as already defined in the scientific scorecard code.
- Priced subsets are reported separately from all selections; no ROI is
  claimed without admissible two-sided price evidence.
- Disputed fixtures retain both original and corrected side IDs and are never
  silently dropped. The existing disputed fixture 133734 remains visible in
  historical reports; future disputes follow the same safeguard.

## Current actual counts

Both prepared protocols are **unactivated**: 0 prospective observations and 0
settled prospective selections exist for either protocol. Historical research
counts from the existing frozen scorecard (13 December P06 export; completed
population 629 of 681 eligible fixtures; A1 401/629, A2 295/488, actual Manager
82/128) are recorded in `docs/operations/SUCCESSOR_ACCEPTANCE_20261215.md` and are
not prospective evidence for this protocol. Simple overall Elo (missing original
ratings), Model Picks (missing executable price evidence) and P08 competitor
evidence (0/300 comparable settled fixtures) remain unavailable and are not
imputed.

## Preparation command

```powershell
python ops/validation/frozen_28_day_prospective_prep_20261215.py `
  --source-sha <40-char-candidate-sha> `
  --boundary-utc 2026-12-21T00:00:00Z `
  --created-at 2026-12-14T19:00:00Z `
  --output <private-evidence-dir>/prospective_28_day_spec.json
```

The output is deterministic for fixed `(source-sha, boundary, created-at)`,
carries `spec_sha256`, and is validated by `verify_spec`. It records
`activation_eligible = false`, `independent_forward_validation = false`,
`production_or_publication_change = false` and
`changes_to_manager_or_thresholds = false`.

The example boundary `2026-12-21T00:00:00Z` is the recommended next weekly
boundary: evaluation ends `2027-01-18T00:00:00Z` and settlement matures
`2027-01-25T00:00:00Z`. It is a preparation choice, not an externally attested
freeze until a second party timestamps the exact manifest/spec digest before
the boundary.

## Remaining prerequisites before a real evaluation

1. Generate the historical/manifest envelope from an authorised read-only
   database snapshot using `manager_c_original_source.make_manifest` (no
   production write).
2. Externally timestamp the exact manifest/envelope and spec SHA-256 before `T`.
3. Do not evaluate before `settlement_as_of_utc`.
4. Preserve later disputed observations without rewriting the original sides or
   grades.
