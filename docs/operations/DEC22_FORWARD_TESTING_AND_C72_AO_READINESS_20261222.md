# December 22 forward testing, C72, backup custody and Australian Open readiness

**Status: prepared, not executed.** This is a readiness and activation-gate
document for the December 22 review candidate. It does not authorize or perform
any hosted deployment, restart, migration, publication, supplier request, spend,
credential change, study activation or backup mutation. Production remains
`ff810f04d725fe7c98ddf246c6e847ad29778d84` under HALT. The last live read-only
production verification is retained at
`docs/operations/evidence/dec18_live_production_readonly_20261217.json`: HALT 1,
ENABLE 0, 610 published decisions unchanged, latest finalized run 3544, 69
public tables, no `odds_two_sided_required` column, and all five forward
evidence tables empty (0 rows each).

## 1. Forward testing and genuine bookmaker verification (C48)

### 1.1 What is already verified locally

| Capability | Evidence |
|---|---|
| Pre-issue ordering, attempt caps and budget | `src/sports_edge_tennis/live/approved_preissue_collection.py`, `oddspapi_ledger.py`; tests `test_approved_preissue_collection.py`, `test_approved_preissue_collection_postgres.py` |
| Raw-first observation storage with provider clocks | `src/sports_edge_tennis/odds/service.py`, `providers/oddspapi_tennis.py`; forward evidence tests |
| Two-sided compatibility, staleness, expiry, suspension | `src/sports_edge_tennis/odds/offer_lifecycle.py`; migration `0031`; lifecycle tests |
| Delayed-receipt classification and recovery | `tests/test_dec03_prospective_target_reconciliation.py`, forward recovery tests |
| Pre-publication re-validation and bypass refusal | publication/market tests; HALT rollback evidence |
| Isolated private delivery and settlement idempotency | `ao_journey/ao_private_journey_20261214.json`, `tests/test_forward_evidence_settlement.py`, `test_final_bet_publication.py` |
| Original-forecast export and genuine evidence verification | `src/sports_edge_tennis/validation/original_forecast_export.py`, `src/sports_edge_tennis/live/genuine_forecast_evidence.py`; tests `test_original_forecast_export.py`, `test_genuine_forecast_evidence.py` |
| Isolation from production | No supplier traffic or production database write in this increment; forward protocol remains unactivated |

### 1.2 One-cycle fixture selection and authority gates

The existing plan `docs/operations/FORWARD_BOOKMAKER_VERIFICATION_PLAN_20261214.md`
is retained unchanged:

1. Choose the earliest scheduled in-scope ATP/Challenger main-draw singles fixture
   starting at least 90 minutes after written authorization. If identity cannot
   be resolved before the deadline, record `IDENTITY_UNAVAILABLE` and stop; do
   not substitute another fixture.
2. No outcome, price or market information may be inspected when selecting it.
3. Use only the existing OddsPapi/Pinnacle entitlement and the already licensed
   book set; expected ceiling 4-6 requests, no new spend. If the monthly reserve
   would be exceeded the planner defers, which is a valid result.
4. Run the existing plan step first with no traffic (`preissue_acquisition --plan`)
   and inspect: `entitled=true`, estimated requests within ceiling, monthly
   remaining above reserve.
5. Execute only inside the approved window using the existing manifest/claim
   path, preserving the raw request/response identifiers, provider and local
   clocks, and exact book/market/side prices.
6. Capture the original first-issued forecast rows and `locked_at` before first
   issue. A stored pair is not a qualified original-time forecast.
7. Publication remains blocked by HALT unless a separate dated, named HALT
   release is authorized for that publication step. A cycle that stops at HALT
   or `PRICE_UNAVAILABLE` is valid evidence and must not be retried with a
   different fixture.
8. Retain provider event id, book, market, both sides, observation clock, local
   receipt clock, request id, publication gate result/reason, official result and
   exactly-once settlement.
9. Obtain an independent receipt outside the application (separate operator-held
   channel, provider request/response identifiers and receipt clock). An
   in-application row is not independent evidence.

### 1.3 Activation checklist (all unchecked; no item executed)

- [ ] Written Brian/account-holder authorization naming one forward fixture,
      supplier traffic ceiling and window.
- [ ] Operator confirmation of HALT status and whether a dated publication HALT
      release is granted for that step only.
- [ ] Identity resolution and deterministic selection recorded before request.
- [ ] Approved manifest and pre-issue planner preflight recorded.
- [ ] Raw provider receipts, observation clocks and independent receipt captured
      and hash-bound.
- [ ] Original first-issued forecast captured before publication/first issue.
- [ ] Two-sided gate outcome and publication gate reason recorded.
- [ ] Official result admitted once and settlement idempotency verified.
- [ ] Stop-condition log retained; no retry with substituted fixture.
- [ ] C48 closure review signed by Brian/operator; keep separate from 28-day
      prospective protocols, which remain unactivated (0 observations).

### 1.4 What remains external for forward testing

- Supplier traffic authorization and fixture/request ceiling (C48).
- Dated HALT decision for any publication step; without it only collection and
  qualification can occur.
- Independent receipt mechanism and custodian; cannot be produced by the
  application itself.
- Any future prospective study activation requires its own frozen protocol and
  owner approval. No study is activated by this candidate.

## 2. C72 hosted release, schema and rollback readiness

### 2.1 Verified local evidence retained

| Requirement | Retained proof | Status |
|---|---|---|
| Equivalent schema restore | 69 public tables, 1,176 constraints, 96 triggers, 176 indexes, 20 functions, 1 view, all 48 sequences and row counts equal a production logical backup; HALT and 610 published decisions equal; `platform/snapshot_backup_restore.json` | LOCAL VERIFIED |
| Zero-DDL startup | Runtime verifies schema and fails closed; no schema creation at startup; tests `test_source_stat_authority_round2_postgres.py` | LOCAL VERIFIED |
| HALT rollback of synthetic would-publish decision | Genuine Manager CONSENSUS decision under no ENABLE raises `PublicationHalted`, transaction rolls back, 0 published rows; `ao/c72_halt_rollback_20261213.json` | LOCAL VERIFIED |
| Isolated migration and rollback | PostgreSQL 18 migrations through manifest `0032`, including additive `0030`-`0032`, rollback/re-upgrade and restricted-role sentinels | LOCAL VERIFIED |
| Exact candidate artifact | This candidate's CI builds a wheel from the exact clean checkout, installs under frozen runtime constraints, runs `pip check`, verifies dashboard assets and runs installed-artifact regressions | THIS CANDIDATE CI |

### 2.2 Hosted release gates still unchecked

Production is still on `ff810f0` and the 17 December read-only check found
`odds_two_sided_required` absent (production schema remains 0029-era). The
release procedure `docs/operations/HOSTED_RELEASE_PROCEDURE_20261214.md` remains
prepared, not executed; its candidate digest/migration details must be updated
from `41ab593` to this review candidate before any authorized window.

- [ ] Operator + Brian sign exact candidate commit/tree, wheel/image digest,
      canonical database, migration list `0030`-`0032`, service bindings and
      maintenance window.
- [ ] Independent encrypted off-host backup verified by a second party before
      any hosted change (section 3).
- [ ] Fresh read-only baseline: database identity, schema/grants, HALT 1 /
      ENABLE 0, published count unchanged, finalized-run and forward-table
      counts, runtime-only objects.
- [ ] Controlled hosted build/install of exact retained wheel or immutable image
      for candidate and rollback without startup replacing verified artifact;
      record deployment IDs and image digests.
- [ ] Pause/confirm runner schedule and no in-flight supplier/publication work in
      the authorized window.
- [ ] Apply each committed migration file in its own transaction with
      `psql -X -v ON_ERROR_STOP=1` only after owner authority; verify
      postconditions and preserve runtime-only objects. Never activate
      `v3-two-sided` or any policy without separate decision.
- [ ] Restart/deploy runner and dashboard only in the authorized window; verify
      `/healthz`, scheduled cycle behavior with supplier transport disabled or
      separately authorized, HALT readback and zero post-HALT publications.
- [ ] Prove rollback to `ff810f0` image/revision on the proposed upgraded schema;
      retain additive schema unless a separately authorized downgrade is chosen.
- [ ] Record hosted evidence hashes and signed operator receipt.

No hosted deployment, restart, migration, rollback or publication was executed
or is authorized by this document.

## 3. Independent backup custody readiness

The 12 December restore rehearsal (`platform/snapshot_backup_restore.json`)
verified a 129,656,102-byte dump with SHA-256
`6b434c65e1a69a2a9fae3d206e61a0c8c4663100bca688a1251b0f44e0d20a28` restored into
isolated PostgreSQL 18 with matching schema/sequence fingerprints, HALT state and
610 published decisions. That rehearsal is valuable local recovery evidence, but
it is not independent custody: it was not produced and restored by two separate
custodians.

Remaining requirements (all external):

- [ ] Backup produced by a party other than the deploying operator.
- [ ] Encryption key held separately from the dump by a different custodian.
- [ ] Restore performed by a second party into a genuinely isolated PostgreSQL
      18 instance, comparing the actual snapshot's table/sequence/row manifest.
- [ ] Verify 69 public tables, 48 sequence states, HALT 1 / ENABLE 0 and
      unchanged published count after restore.
- [ ] Signed record binding dump digest, restore digest, operators, timestamps,
      schema/sequence checks and HALT evidence.
- [ ] Retention check for Railway snapshots: last observed same-host snapshot
      2026-12-12 had expiry 2027-01-11; same-project bucket custody is not
      independent off-host custody.

## 4. Australian Open 2027 readiness

### 4.1 Verified scope and local acceptance

- AO 2027 main draw: 17-31 January 2027, HARD, `GRAND_SLAM`, best-of-five,
  deciding tiebreak `BO5_DECIDER_TB10_AT_6_6`.
- AO qualifying: separate competition, window 10-16 January, best-of-three,
  not forecast-enabled. First eligible January event remains 4 January 2027
  (Brisbane/Hong Kong; Canberra Challenger week of 5 January); readiness gate
  is before 2027-01-03T23:59Z.
- 13 December isolated acceptance executed both ends with the real pipeline:
  genuine Manager consensus persisted one `BET`, published exactly once, late
  retry idempotent, settled `WON` exactly once; genuine Manager disagreement
  produced `NO_BET/DIRECTIONAL_DISAGREEMENT`, zero decisions, zero published,
  database trigger refused a synthetic BET against the NO_BET parent.
- Private journey executed: dashboard/performance/delivery identifiers and
  payload agree; delivery claim blocked while uncertain and after delivery;
  HALT blocked publication with zero published rows; abstention published 0.
- Local suites cover AO format/qualifying separation, Grand Slam BO5
  chronology, draw revision, lucky loser/changed entrant/withdrawal, January
  rehearsal/scope, reschedule/postponement, settlement outcomes, quote
  expiry/stale reference, HALT/ENABLE and publication idempotency (179 passed
  at the 13 December run plus this candidate's full CI rerun).
- Evidence: `ao/AO_ACCEPTANCE_20261213.md`, `ao/ao_case_consensus_20261213.json`,
  `ao/ao_case_abstention_20261213.json`, `ao/ao_reschedule_rehearsal_20261213.json`,
  `ao/c72_halt_rollback_20261213.json`, `ao_journey/ao_private_journey_20261214.json`;
  tests `tests/test_ao_2027_format_readiness.py`, `test_grand_slam_bo5_chronology.py`,
  `test_draw_revision_rehearsal.py`, `test_january_rehearsal.py`, `test_january_scope.py`,
  `test_fixture_lifecycle.py`, `test_settlement_schedule.py`, `test_settlement_postgres.py`,
  `test_ao_2027_evidence_conflicts.py`.

### 4.2 AO readiness gates still blocked or unknown

| Item | Status | Required resolution |
|---|---|---|
| 2027 edition-specific AO rulebook | BLOCKED | Locate 2027 rulebook or obtain owner confirmation of documented carry-forward assumption |
| 2027 entry lists and main draw | UNKNOWN / NOT PUBLISHED | Official publication and fixture ingestion; do not invent fixtures |
| Lucky losers / replacements / draw revisions | PARTIAL | Two-snapshot draw-diff and provider entitlement before live use |
| AO qualifying exact first match | UNKNOWN | Official order of play; only 10-16 Jan window known |
| API-Tennis `get_draw` entitlement | BLOCKED_UNVERIFIED | Owner-authorized single budgeted probe; no live call made |
| Official settlement vs bookmaker settlement | PARTIAL / BLOCKED | Official adapter exists; bookmaker settlement ledger not implemented and no claim of it |
| Hosted runner/dashboard on candidate and HALT-parity | BLOCKED | C72 hosted authorization and window |
| Private delivery channel credentials / live private send | BLOCKED | Operator channel authority; no live send under HALT/without approval |
| Provider rights for January fixtures | BLOCKED | Written entitlement confirmation; no supplier calls |

AO readiness is therefore **local/synthetic contract acceptance complete, hosted
and live-forward activation blocked**. No January fixture, forecast, price,
accuracy or ROI is claimed.

## 5. Commercial boundary carried into this candidate

**Status: `UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES`.** No original-time
executable two-sided offered/sharp price pair exists across the historical P06
roster or the selected arms (verified in the December 17 crosswalk and December
18/22 ledgers). Flat-stake ROI, units risked/returned, drawdown, winning/losing
streaks, odds distribution, actual delivered fills and independent receipts
remain `null`/unavailable, not zero and not inferred. Research accuracy is not a
commercial return claim. The operational snapshot contains one published
historical fixture but no retained individual delivery receipt or independent
receipt; unavailable evidence is not proof of zero delivery.

## 6. Remaining external authorizations - concise list

| Owner | Input needed |
|---|---|
| Brian / account holder | C48 one-fixture supplier traffic authorization and ceiling; dated HALT decision for any publication step; P08 competitor fixture/tip evidence or disposition; missing December 15 companion ZIP/`START_HERE.html`/patch bytes if intended; AO 2027 rulebook carry-forward decision; provider rights/`get_draw` probe decision; acceptance of any research policy promotion (none promoted) |
| Joel / operator | C72 hosted window, exact candidate/service bindings and migration authority; independent off-host backup custodian and second-party restore; two named operators for credential rotation; C7 accounting disposition; C24 bounded pilot roster/raw receipts |
| Independent third parties | RFC3161/proofing archive receipt, separate backup custodian/restorer, independent forward receipt |
