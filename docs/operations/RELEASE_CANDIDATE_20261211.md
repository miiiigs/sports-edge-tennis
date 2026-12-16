# Integrated release candidate — 2026-12-11

**Status: ENGINEERING ACCEPTANCE COMPLETE. Nothing in this document has been
merged to a protected branch, deployed, migrated on production, or enabled.
Publication is fail-closed and production remains under HALT.**

This is the single deployment candidate that consolidates the December 10
engineering work. It replaces the practice of validating disconnected branches:
every claim below is either a measured local result on this exact revision or an
explicit open item.

## 1. Candidate identity

| Item | Value |
|---|---|
| Branch | `release/dec11-integrated-candidate` |
| Tested revision | `bc14e92bdec98383e7e4faeb01b35b2778c5045e` (tree `84ea71d6`) |
| Base lineage | PR444 `b69fec7f4509bb3c39f85ae72569a7f5d19aff20` (model / evidence / Agent 1-3) |
| Integrated sibling | PR451 `cc0103631954859096cdc9976f855ce1ea14d01e` (runner, transport, settlement dispute, SourceFix) |
| Production runner lineage | PR456 `8db9ba90c98c6874db019751af4b91cd813c52b1` (contains deployed runner revision `27905a6`) |
| Artifact | `sports_edge_tennis-0.1.0-py3-none-any.whl`, 1 341 226 bytes, sha256 `4c4b20e2c9a3083044923c7ad0f1c1956b09c7495060a1ab4117f3f8afd32fda` |
| Delta over PR444 | 178 commits, 150 files, +29 901 / −2 598 |
| Worktree | `C:\dev\sports-edge-tennis-rc-dec11` (isolated, non-deploying) |
| Migration head | `0029_input_generation_revisions` |
| Machine-readable evidence | `docs/operations/evidence/release_candidate_20261211/artifact.json` |
| Deadline disposition | `docs/operations/DECEMBER_DEADLINE_CLOSURE_20261211.md` |

The commits that add this document and its evidence files contain no code
change, so the tested revision above is the deployment candidate.

PR456 was integrated as a merge, and the result is documented honestly: every
source, test and migration conflict was a case where the Dec 8 lineage removed or
downgraded work PR451 already carries. Resolving all five conflicts to the newer
implementation leaves the code byte-identical to the pre-merge candidate
(`git diff HEAD^1 HEAD -- src tests db ops` is empty). PR456's unique contribution
is evidence, not code: the security acceptance and cutover record, the GitGuardian
remediation note, and the phase-2 / phase-3 / cutover acceptance JSON files.

PR416 `7f1b3fd64eb39e9ef06ffb92b1ac2d890c53e0e5` and PR447
`5403943384c71294f169925b584135ff513ae123` are earlier rewrites of the same
Dec10 model lineage that PR444 supersedes. They were compared file by file:
PR447 is not a superset of PR444 (it removes, among others,
`test_reference_generation_guard.py`, `test_private_agent2_input_evidence.py`,
`test_full_slate_runner.py` and the Agent 2 evidence module wiring). They are
therefore represented by PR444 rather than merged wholesale; their unique
artifacts (`test_private_window_acceptance.py`,
`test_dec03_private_operations_scorecard.py`, `test_december_migration_preflight.py`,
`test_isolated_rest_capture.py`) were reviewed and are the only candidates for a
follow-up pick if a named requirement turns out to depend on them.

## 2. What integration changed

The two lineages diverged on 329 files with opposite strengths. The merge is a
union, not a side pick. Every conflict was resolved to the stronger behaviour:

| File | Decision |
|---|---|
| `market/inactive_book_guard.py` | PR451 withdrawal latch. A later active observation cannot reopen a feed from receipt order alone. |
| `publication.py` | PR451 publication-time revalidation: offered lineage, reference pair, policy reapplied at publication clock, fixture revision, second HALT check, plus `market_policy_version_id`. |
| `live/transport.py` | PR451 result-shape diagnostics and malformed-fixture rejection, **restored** PR444 UTC request-timezone enforcement on fixtures *and* draw requests. |
| `live/oddspapi.py` | Both unpriced-discovery selectors (`bookmakers=None`, `require_odds=False`), receipt tracing and the bounded attempt cap. |
| `live/batch.py` | Shared pre-issue attempt cap (never reset), budget enforcement, PR451 review gating and attempt evidence. |
| `runner/inputs.py`, `runner/live_model_cache.py` | Both invalidation reason sets: old-dated / outside-window results, effective stat change, and the history-visibility guard. |
| `odds/providers/oddspapi_tennis.py` | Validated V3 catalogue adapter kept; PR451 market-hold skip added. |
| tests | Both sides' coverage kept. Two assertions were updated to the stronger contracts (latched withdrawal, bounded result-shape diagnostics). |

Model thresholds, selection policy versions and agent configuration are
unchanged.

## 3. Database migrations promoted from private proposals

Three additive, ordered candidates follow `0026`:

| Version | Name | Content |
|---|---|---|
| 0027 | `private_agent2_input_evidence` | Immutable Agent 2 request-time input evidence. One row per prediction (PK + FK), FK to `match_versions`, bounded payload, database-enforced `payload_sha256 = encode(sha256(payload),'hex')`, write-once trigger, rollback refuses to discard collected evidence. |
| 0028 | `private_settlement_dispute_events` | Durable settlement disputes. FKs to `decision_settlements` and both result observations, settleable-status check, no self-dispute, one row per (decision, conflicting result), append-only, rollback refuses to discard. |
| 0029 | `input_generation_revisions` | One monotonic counter row per input-bearing relation, statement-level AFTER triggers for INSERT/UPDATE/DELETE/TRUNCATE, seeded from the reference-guard relation set, `SECURITY DEFINER` bump so ingestion roles need no privilege on the counter table. |

Schema snapshots are cumulative concatenations, matching the existing
`db/schema` convention and the `test_latest_cumulative_snapshot_matches_migrated_schema`
guard.

Both original private proposals are retained under `ops/validation/proposals/`
with a `SUPERSEDED` header so they cannot be applied twice by mistake.

## 4. Operational generation protection

The full-relation reference guard (`validation/reference_generation_guard.py`)
hashes every row of 21 input-bearing relations and takes SHARE locks on those
relations. It remains the correctness oracle but cannot wrap every write.

`validation/reference_generation_revision.py` provides the same contract:

* capture reads 21 counter rows in one statement (one MVCC snapshot) and digests them;
* a guarded write locks only those rows `FOR SHARE` in deterministic order, then
  re-reads and compares;
* every INSERT/UPDATE/DELETE/TRUNCATE on a registered relation bumps a counter
  inside the mutating transaction, so a committed mutation is always visible and
  a later one blocks;
* the externally witnessed recovery epoch stays mandatory, because a restored
  dump carries its own counter values;
* the relation set is checked against the Python expectation and fails closed on drift.

`runner/full_slate.py` selects the implementation with
`reference_guard="content"` (default, unchanged) or `"revision"` (production path),
and covers preflight, cache persistence, prediction matrix persistence and the
manager handoff — the same four boundaries as the oracle.

Measured on a 20 000-row statistic relation (PostgreSQL 18, disposable container):

| Guard | Capture | Guarded write |
|---|---|---|
| Full-relation oracle | 299.5 ms | 301.4 ms |
| Revision counters | 3.6 ms | 5.7 ms |

Six guarded writes in one complete cycle: 37.6 ms. No rebuild is introduced:
the counters are updated in place, so there is no rebuild frequency to measure
(none of the acceptance tests observes a rebuild).

## 5. Executed acceptance

Commands and results are recorded in §9. The integrated matrix in
`ops/validation/integrated_acceptance_matrix.py` binds each required trace to
committed acceptance modules:

| Required scenario | Bound modules |
|---|---|
| Successful complete trace | `test_integrated_real_writer_routes.py`, `test_full_slate_runner.py` |
| Legitimate abstention | `test_abstention_evidence.py`, `test_prediction_abstention_persistence.py` |
| Rejected / incomplete fixture | `test_live_orchestration.py`, `test_live_batch_partial_recovery.py` |
| Late or corrected statistic | `test_dec06_cache_loader_parity.py`, `test_replay_history_cache.py` |
| Concurrent stale worker | `test_reference_generation_revision.py`, `test_reference_generation_guard.py` |
| Withdrawn or suspended price | `test_dec03_withdrawal_latch.py`, `test_inactive_book_guard.py`, `test_brian_stale_price_sequence.py` |
| Disputed settlement with unrelated success | `test_settlement_postgres.py` |
| Duplicate attempts and retries | `test_oddspapi_ledger.py`, `test_oddspapi_hard_cap_and_probe.py`, `test_forward_receipt_store.py` |
| Process restart and database recovery | `test_dec04_pending_market_gate_prototype.py`, `test_provider_circuit.py`, `test_forward_archive_backup.py` |
| Exact original-input replay | `test_private_agent2_input_evidence.py`, `test_replay_engine.py` |

## 6. Migration acceptance (disposable, both major versions)

`ops/validation/migration_acceptance.py` applies all 29 migrations to an empty
schema, seeds a pre-existing player and match, rolls `0029→0027` back in strict
reverse order, reapplies them, and verifies the seeded rows and the evidence
tables. It refuses to run unless the database name looks disposable and
`--confirm-disposable` is supplied.

| Server | Result |
|---|---|
| PostgreSQL 16 | `ok=true`, all six checks pass |
| PostgreSQL 18 | `ok=true`, all six checks pass |

Recovery and application rollback are separate rehearsals and both pass:

| Rehearsal | Evidence | Result |
|---|---|---|
| Backup / restore | `recovery-rehearsal-pg18.json` | 56 tables, 58 rows, schema/constraints/triggers/indexes/functions equal, checkpoints equal, HALT continuity, append-only enforcement and role reads verified after restore. |
| Application rollback | `application-rollback-rehearsal.json` | Previous revision `b69fec7` loaded against a `0029`-migrated database, observed HALT, read canonical columns, imported the dashboard, and left schema and row counts unchanged. No database downgrade. |

## 7. Health checks and post-deployment acceptance

Read-only, safe to run against production once deployment is authorized:

```text
python -m sports_edge_tennis.ops.publication_control status
python ops/validation/publication_halt_verification.py --dsn "$DATABASE_URL" --json
```

`publication_halt_verification.py` exits 0 only when the latest control action is
`HALT`, exits 1 when it is not, and exits 2 when the control table is unreadable.
**Publication is fail-closed.** With no control event,
`load_publication_control_state` returns `enabled=False` and
`publish_new_bet_decision` raises `PublicationHalted`; a newly created or newly
restored database cannot publish until an operator records an explicit
append-only ENABLE. The release gate still requires the latest action to be
HALT and reports an empty history as `control_history_empty=true`. Isolated
tests that exercise publication record one explicit ENABLE in their own setup;
the production default is "blocked without an operator decision".

A restored database can carry an old ENABLE. Setting
`TENNIS_PUBLICATION_RECOVERY_EPOCH` to the independently witnessed restore
boundary makes any earlier ENABLE obsolete; publication stays blocked until a
new HALT and a new post-recovery operator ENABLE are recorded. The gate reports
`obsolete_enable=true` and exits non-zero.

Post-deployment acceptance (after an authorized deploy):

1. `publication_halt_verification.py` returns 0 on the production DSN.
2. Dashboard `/healthz` returns 200 and the read-only routes render without a
   database authorisation error.
3. `tennis-live-runner` completes one scheduled cycle with
   `PRODUCTION_LOCK_ACQUIRED` followed by `PRODUCTION_LOCK_RELEASED` and no
   `OFFERED_ODDS_UNAVAILABLE kind=IMPLEMENTATION`.
4. No migration is applied by the application on startup; the manifest is applied
   by an authorised operator only.

## 8. Rollback

Application rollback is by revision, not by database downgrade:

1. Record the exact deployed SHA and the built wheel digest.
2. Redeploy the previous verified revision
   (`railway redeploy --service <service> --environment production --yes` after
   checking out the recorded SHA, or the platform's previous-image rollback).
3. Do **not** downgrade `0027`–`0029` on production. They are additive; the
   previous application revision ignores them. Downgrading requires an explicit
   archive step because the `down` scripts refuse to discard collected evidence.
4. Verify `publication_halt_verification.py` returns 0 after rollback.

The actual application rollback rehearsal proves step 3 on a disposable `0029`
database: the previous source tree imports, reads and preserves the schema, HALT
and checkpoint state. The actual deployed predecessors were also checked:
runner `27905a6721aa5dcf634d74230eb70e83de3c9a61` and dashboard
`3ca20c2f853c1d8c4f42b932cdb6efb0484b33c0` both load against `0029` without
schema or row mutation (`deployed-runner-27905a6-compat.json`,
`deployed-dashboard-3ca20c2-compat.json`).

## 9. Revision log and executed commands

| Step | Command | Result |
|---|---|---|
| Baseline PR444 | `pytest -q` (no DSN) | 2443 passed, 887 skipped, 2 failed → both were Windows CRLF artifacts; 6 passed after `core.autocrlf=false` in the worktree |
| Merge PR451 | `git merge --no-ff cc01036` | 13 conflicts resolved; full suite 2579 passed, 992 skipped, 0 failed |
| Migrations + guard | `pytest -q tests/test_private_evidence_migrations.py tests/test_reference_generation_revision.py` | 30 passed |
| Migration acceptance | `migration_acceptance.py` on PG16 and PG18 | `ok=true`, six checks pass on both |
| Merge PR456 | `git merge --no-ff 8db9ba9` | 5 conflicts resolved to the newer implementation; no code delta |
| Unit suite at final revision | `python -m pytest -q` | **2585 passed, 1024 skipped, 0 failed** (102 s) |
| Full suite, disposable PostgreSQL | `TEST_POSTGRES_DSN=... python -m pytest -q` | **3586 passed, 39 skipped, 0 failed** (650 s, release commit) |
| Integrated scenario matrix | `integrated_acceptance_matrix.py` | **10/10 scenarios, 297 tests, 0 failed** |
| Recovery rehearsal | `ops/security/backup_restore_rehearsal.py --container ...` | **`ok=true`**, PG18, dump sha256 `41be5199…c68414`, restore 2.083 s |
| Application rollback rehearsal | `application_rollback_rehearsal.py --previous-source ...` | **`ok=true`**, previous source `b69fec7`, schema and row counts unchanged |
| Deployed runner compatibility | `application_rollback_rehearsal.py --previous-source ...27905a6` | **`ok=true`**, actual deployed runner reads `0029`, HALT observed, schema/rows unchanged |
| Deployed dashboard compatibility | `application_rollback_rehearsal.py --previous-source ...3ca20c2` | **`ok=true`**, actual deployed dashboard reads `0029`, HALT observed, schema/rows unchanged |
| Continuous fixture-to-settlement trace | `test_continuous_fixture_prediction_pricing_publication_settlement_trace` | **passed**; exact result/decision/prediction binding, idempotent re-settlement |
| Obsolete ENABLE recovery | publication control tests + gate | **passed**; pre-recovery ENABLE is obsolete and cannot publish |
| Restricted runtime generation guard | `test_restricted_select_only_role_uses_definer_lock`; recovery rehearsal | **passed**; `tennis_app` executes capture/write via `SECURITY DEFINER` lock; counter UPDATE denied; missing/disabled triggers fail closed |
| Activation controls | `tests/test_reference_activation.py` | **7 passed**; partial or missing migration/epoch/revision configuration fails closed |
| Wheel + package data | `pip wheel . --no-deps` | 1 341 226 bytes, sha256 `4c4b20e2…d32fda`, dashboard assets and new module present |

## 10. Closed limitation: shared-database test isolation

The three previously reported order-dependent PostgreSQL failures are resolved
at the harness and assertion level:

| Previously failing module | Root cause | Fix |
|---|---|---|
| `test_production_batch_staging_postgres.py` | Another suite rebuilt the public schema, removing the derived checkpoint table. | The reset re-provisions the committed checkpoint DDL directly, without routing through the runner helper that one test monkeypatches. |
| `test_runner_release_preflight.py::test_reference_preflight_detects_missing_policy_without_seeding` | A non-canonical `v2` policy row written by a performance suite survived truncation. | `market_policy_versions` is now included in the harness TRUNCATE reset; row-level append-only DELETE protection is untouched. |
| `test_integrated_real_writer_routes.py[schedule_revision]` | Default `CURRENT_TIMESTAMP` came from the container clock and could sit microseconds behind the Python observation clock. | The append-only historical version pins `ingested_at` to the recorded observation clock. |

The full PostgreSQL suite now passes with zero failures. No product guard was
weakened: the append-only row triggers, the generation guard, the publication
gate and the migration checks are all unchanged and still covered.

## 11. Independent daily completeness export

`ops/validation/daily_completeness_export.py` writes a selection-independent
UTC-day export from stored internal evidence. It never filters on picks,
Manager consensus or publication, and it never invents an official denominator:
`official_eligible`, `official_coverage`, independent verification and
orientation remain `null`, and missing evidence stays missing rather than zero.
A window export carries a deterministic SHA256 over the full payload. The CLI
was executed successfully against a disposable PostgreSQL 18 database; the
result is stored as `daily-completeness-synthetic-pg18.json` and is explicitly
synthetic. This is internal evidence, not operational acceptance, and it
requires an authorized read-only DSN to run against production-like data.

## 12. Not authorized and not performed

* No push to `main`, no remote CI submission and no protected-branch action.
  The non-deploying branch/PR commands and Railway binding audit are in
  `docs/operations/FINAL_RELEASE_SUBMISSION_20261211.md`.
* No production deploy, redeploy or scale change.
* No production migration, including `0027`–`0029`.
* No credential rotation, password change, or `tennis_research` grant. The
  prepared procedure and consumer inventory remain in
  `docs/operations/CREDENTIAL_ROTATION_AND_RESEARCH_GRANTS_20261210.md`
  (§5 of this document only verifies HALT), waiting on explicit authorization.
* No publication enable, model promotion, or threshold change.
* No additional billable provider request.
