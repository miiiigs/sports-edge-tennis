# Release-critical successor acceptance — 15 December 2026

Candidate: the head of draft PR #459 branch
`integration/dec14-accepted-10ba5006`, successor to accepted predecessor
`cf200742ef2fbaf6325b920606a01647597bca68`. Production remains
`ff810f04d725fe7c98ddf246c6e847ad29778d84` with HALT intact; no production
deployment, migration, credential rotation, publication, supplier traffic or
spend was performed.

## 1. Release-critical corrections in this successor

| Area | Correction | Proof |
|---|---|---|
| Cached-price negative evidence | All four negative-evidence mechanisms are preserved individually with exact per-book receipt clocks and event/book scope: malformed represented bookmaker payload, requested-book absence from a returned fixture, third-book event identity conflict, and rejected existing canonical mapping. Unsuccessful 404/empty responses are not turned into invented absence; `REQUESTED_BOOK_ABSENT` requires a successful covering response with returned rows. Existing holds keep cached quotes fail-closed. | `tests/test_cached_price_negative_evidence.py`; existing oddspapi tests |
| Actual DB publication clock | Production `evaluate_and_persist_market_slate` passes `use_database_clock=True`; `publish_new_bet_decision` stamps and validates at PostgreSQL `clock_timestamp()` at the publication boundary rather than a Python market timestamp. Explicit timestamps remain for historical replay. | `test_database_publication_clock_stamps_actual_db_time`, existing publication suite |
| Historical surface resolution | Latest eligible historical match-version is selected per historical match before surface consensus across live, replay and target/audit paths, including later null corrections that supersede earlier non-null surfaces. `tournament_editions.surface` is accepted only when `updated_at <= as_of`; target matches are excluded from their own historical fallback. | `tests/test_surface_latest_version_parity.py`, `test_later_edition_surface_update_cannot_prove_historical_surface`, existing surface tests |
| Settlement journal and publication guard | Production `_settlement_cycle` defaults to the durable private dispute journal on real database connections: conflicting later results append an immutable dispute event, hold the cycle, never rewrite the original grade, and unrelated settlements still commit. Unresolved disputes now also block the actual Market decision boundary and final `publish_new_bet_decision` boundary, not only reports. | `test_unresolved_settlement_dispute_blocks_market_and_publication`, parametrised `test_private_settlement_cycle_journals_dispute_and_retries` |
| Disputed-fixture safeguards | Manager C identity report preserves every disputed side selection (original and corrected side/probability/hit/winner, deterministic ids hash) in the denominator; the frozen comparison also preserves explicitly requested disputed fixture records and fails closed if one is missing from the roster. | `test_manager_c_identity_comparison.py`, `test_frozen_comparison_contract.py` |
| Original forecast attribution | The daily original-forecast scorecard rejects forecasts not issued/captured before the 30-minute cutoff, capture before publication, or missing model version. PIT bookmaker benchmark timing now uses `prediction_runs.prediction_finalized_at` (actual issuance) rather than manager `as_of`. Genuine bookmaker verification attributes the original first-issued production run (`3407`, not later rerun `3413`) and persists future selected-row hash with explicit batch discovery receipt scope (`individual_fixture_receipt_available=false`), without fabricating unavailable evidence. Paper replay joins completed non-experiment production forecast runs and records run/lock attribution. | `test_competitor_baseline_daily.py`, `test_pit_bookmaker_model_picks_benchmark.py`, `test_paper_bankroll.py`, `test_original_forecast_attribution_uses_earliest_run_not_later_rerun` |
| Scientific scorecard reporting | Frozen comparison applies the grading cutoff to both completed and outcome-bearing populations, rejects duplicate fixture rows, records disputed safeguards and verifies calibration/coverage consistency; paired uncertainty uses each metric's own paired rows. | `test_frozen_comparison_contract.py`, `test_competitor_scientific_benchmark.py` |
| Paper-settlement clarification | Paper bankroll API/exports state explicitly that settlement is paper-only canonical-result settlement at recorded price/stake, not a bookmaker-confirmed fill or real-money wager, and excludes experiment/non-production runs. | `test_paper_bankroll.py`, `test_dashboard_client_evidence_assets.py` |
| Frozen 28-day prospective comparison prep | Added deterministic unfrozen-until-attested 28-day protocol specification preserving **two separate protocols without substitution**: archival A–D registry thresholds (`0.668060`, `0.648708`, Manager C `0.7070145`) and Brian's original-forecast protocol (A1 `0.692287`, fallback `0.6478905`, primary paired fallback-vs-exact-snapshot overall Elo Brier, fallback coverage at least A1 coverage), checkpoints and 7-day settlement grace; no Manager/threshold/study change and no activation. | `tests/test_prospective_28_day_plan.py`; `docs/research/PROSPECTIVE_28_DAY_COMPARISON_PREP_20261215.md` |
| Private evidence package corrections | Corrected README attribution to original run `3407` (not later `3413`); recorded the unreconciled failed-135077 manifest hash discrepancy (`f0f08d97...` in attempt report vs packaged manifest `bd49be6b...`) and the genuinely unavailable individual 135134 discovery receipt (only batch receipt retained). No manifest bytes or receipt were fabricated. | private `corrections_135077_135134_20261215.json`; updated `SHA256SUMS.txt` |

## 2. Actual study counts (existing frozen scorecard)

These are the actual available study counts, produced by the existing frozen
scorecard `ops/validation/dec18_frozen_model_comparison_20261214.py` from the
verified 13 December P06 export with grading cutoff `2026-12-13T00:00:00Z` and
`--check` returning no consistency problems. They are **historical frozen
research counts, not prospective evidence**; unavailable and unactivated
populations stay explicitly empty.

**Population:** 681 eligible fixtures (ATP_MAIN 76, CHALLENGER 605), 681 issues,
663 grades. Grade statuses: 629 `COMPLETED`, 16 `CANCELLED`, 15 `RETIRED`, 3
`WALKOVER`. Completed population 629; outcome-bearing population 647 (includes
retired/walkover); common graded population 128. Agent 3 abstained on all 681.

| Arm (completed population) | Issued | Graded | Correct | Accuracy | Brier | Log loss |
|---|---:|---:|---:|---:|---:|---:|
| A1 Surface Elo | 681 | 629 | 401 | 63.75% | 0.22923 | 0.65417 |
| A2 Hierarchical Markov | 526 | 488 | 295 | 60.45% | 0.23561 | 0.66129 |
| Actual Manager | 138 | 128 | 82 | 64.06% | 0.23632 | 0.66436 |
| Simple overall Elo | 0 | 0 | - | **unavailable** (`UNVERIFIABLE_MISSING_ORIGINAL_RATINGS`) | - | - |
| Model Picks | 0 | 0 | - | **unavailable** (`UNAVAILABLE_MISSING_EXECUTABLE_PRICE_EVIDENCE`) | - | - |

| Tour | Roster | A1 graded/correct | A2 graded/correct | Manager graded/correct |
|---|---:|---|---|---|
| ATP_MAIN | 76 | 70 / 48 | 31 / 16 | 3 / 2 |
| CHALLENGER | 605 | 559 / 353 | 457 / 279 | 125 / 80 |

| Equal selection (k=138) | Selected | Graded | Correct | Accuracy |
|---|---:|---:|---:|---:|
| A1 Surface Elo | 138 | 127 | 96 | 75.59% |
| A2 Hierarchical Markov | 138 | 126 | 85 | 67.46% |
| Actual Manager | 138 | 128 | 82 | 64.06% |

Outcome-bearing counts: A1 647 graded / 410 correct (63.37%); A2 504 / 305
(60.52%); Actual Manager 135 / 86 (63.70%). Common graded: all three arms 128
graded / 82 correct (64.06%).

**Unavailable / unactivated populations (zero evidence is not success):**

- **Simple overall Elo:** 0; original per-fixture ratings are absent from the
  frozen export and are not recomputed from a later source.
- **Model Picks:** 0; executable two-sided price evidence is absent from the
  export.
- **P08 competitor evidence:** 0 of 300 comparable settled competitor fixtures;
  no competitor tip ledger exists in retained data.
- **28-day prospective archival A–D protocol:** unactivated; 0 prospective
  observations, 0 settled prospective selections.
- **28-day original-forecast protocol:** unactivated; 0 prospective
  observations, 0 settled prospective selections.
- **Isolated genuine-fixture verification (135134):** 1 isolated fixture, 3
  books requested, 2 complete open two-sided book pairs, 1 requested-book
  absent, 0 published decisions, 0 settled selections; it is isolated
  verification, not production or prospective study evidence.

The private evidence package retains the machine-readable scorecard report and
tables for these exact counts.

## 3. Acceptance and packaging

Full local suite result and exact commit/tree are recorded in the private
evidence package outside the public repository. Remote CI results are verified
on the exact pushed head. The public repository contains no private supplier
evidence, credentials, tokens or customer data.

## 4. Security, custody, hosted release and rollback status

These remain **prepared, not executed** where external authority or a second
party is required; no claim of production acceptance is made.

- **Credential rotation / least privilege:** client-computed SCRAM rotation
  and verification rehearsal remain implemented and locally tested; execution
  requires two named operators, a maintenance window, an off-host verified
  snapshot, break-glass access, paused dependents and a re-provisioned
  `tennis_research` grant verified with `42501` on writes.
- **Independent backup custody:** still requires a non-deploying party to
  produce an encrypted off-host dump, a separately held key, a restore by a
  second party into isolated PostgreSQL 18 verifying 69 tables / 48 sequences /
  HALT parity, and a signed record binding digests, operators and timestamp.
- **Hosted release:** the isolated non-production hosted database and local
  PostgreSQL 18.7 migration rehearsals verify additive 0031/0032 upgrade,
  rollback and restricted-role compatibility with HALT preserved. Production
  deployment/restart still requires written authority naming operator, window
  and services; production schema remains 0029 and `ff810f0` remains deployed.
- **Rollback:** application rollback by image/revision to `ff810f0` remains the
  documented path; additive migrations are not downgraded on production.
  Previous compatibility and local rollback rehearsals are retained; the
  exact new successor wheel/revision attestation is sealed in the private
  evidence package.
- **Controlled forward verification / P08:** still requires the existing
  genuine-fixture authority (C48) and 300 comparable settled competitor
  fixtures (P08). The isolated 135134 verification and failed 135077 attempt
  remain preserved and are not relabelled as production evidence.

See `REMAINING_EXTERNAL_REQUIREMENTS_20261214.md`,
`SECURITY_ROTATION_READINESS_20261214.md`,
`HOSTED_RELEASE_PROCEDURE_20261214.md`,
`AUTHORIZATION_MATRIX_20261214.md` and `OPERATOR_RUNBOOK_20261214.md` for the
exact external authorisations and commands.
