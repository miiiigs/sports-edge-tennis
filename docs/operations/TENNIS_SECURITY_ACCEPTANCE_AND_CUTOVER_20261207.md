# Tennis Isolated Security, Backup and Cutover Acceptance — 2026-12-07

Status: **isolated acceptance complete; production actions not performed**

Repository head: `9ed0b14c994e8d2b2cae2cdc58240c511aa016c8`
PR456 head reviewed for compatibility: `282e4aa4ab58ec60ab163ea1b16d8306d4774dfa`
Dashboard rollback floor: `3ca20c2f853c1d8c4f42b932cdb6efb0484b33c0`
Isolation: disposable PostgreSQL 16 container (`tennis_security_lab`, port 55456)
and new databases created only for this rehearsal. No production DSN, provider
call, credential, deployment, worker start, migration or HALT change was used.

## 1. Isolated database security acceptance

### Role model

| Role | Login | Ownership / DDL | Read | Write | Session policy |
| --- | --- | --- | --- | --- | --- |
| `tennis_owner` | yes, migration only | owns database, `public` schema and objects; applies migrations and owner-only provisioning | all | all (owner) | not used by runtime |
| `tennis_app` | yes, dedicated | none | `SELECT` on all public tables (candidate selection and history spans most tables) | `INSERT` on appendable tables plus column-level HALT append on publication control; `UPDATE` only on lifecycle/state tables; `DELETE` only on `live_model_state_checkpoints` | `default_transaction_read_only=off`, 60 s statement timeout, 120 s idle-in-transaction timeout |
| `tennis_research` | yes, dedicated | none | 27 authorized prediction/history/stat tables (includes the A2 read path) | none | `default_transaction_read_only=on`, 30 s timeout |
| `tennis_dashboard` | yes, dedicated | none | 26 presentation/read-model tables | none | `default_transaction_read_only=on`, 15 s timeout |

The grant matrix is in `src/sports_edge_tennis/ops/security_roles.py` and is
derived from the actual SQL paths:

* `INSERT`: live odds/ingest, identity, predictions, Manager, Market, decisions,
  settlements, health, ledger, checkpoints and repair/backfill append paths.
* `UPDATE`: `ingest_runs`, `prediction_runs`, `decisions` (one-way
  `published_at`), `tournament_editions`, `player_aliases`,
  `oddspapi_event_identity_cache`, `live_model_state_checkpoints`.
* `DELETE`: `live_model_state_checkpoints` only. No `DELETE` on prediction,
  decision, settlement, observation, odds, ledger or identity history.
* No `TRUNCATE`, no `CREATE` on schema/database, no `CREATEROLE`, no
  `CREATEDB`, no `REPLICATION`, no `BYPASSRLS`, no `SET ROLE` membership.
* Commands: `python ops/security/provision_isolated_roles.py` with a
  security-administrator DSN; the migration owner is a separate credential.

Runtime code changes required by the acceptance:

* `runner/live_model_cache.py`: removed runtime `CREATE TABLE IF NOT EXISTS` from
  checkpoint read/write paths. The checkpoint table is now owner-provisioned;
  `tests/conftest.py` performs the same explicit provisioning for the test
  database, and production must do it before the preflight.
* `live/production_batch.py`: `_ensure_oddspapi_ledger_schema` verifies existing
  0015 tables and only applies the migration when absent.
* `live/production_batch.py`: cycle health is recorded in a `finally` block so an
  interrupt during the live stage still writes failed-cycle health.
* `performance/shadow_strategy.py` + `production_batch.main`: added
  `existing_shadow_schema_only()`; the runner verifies pre-provisioned shadow
  tables and never attempts DDL. Explicit setup tools remain unchanged.

### Executed acceptance

Command shape (password redacted):

```text
TEST_POSTGRES_DSN=postgresql://postgres:***@127.0.0.1:55456/tennis_lab \
TENNIS_MIGRATION_MANIFEST=<temp>/pr456_manifest.json \
python -m pytest tests/test_security_acceptance_postgres.py -q
```

Results:

| Schema set | Tests | Result | Time |
| --- | --- | --- | --- |
| Exact PR456 manifest (0001-0022) | 3 | 3 passed, 0 failed | 8.10 s |
| Current integration manifest (0001-0024) | 3 | 3 passed, 0 failed | 17.07 s |

Each run creates a disposable database, creates the four logins, applies the
manifest as the migration owner, provisions the checkpoint table, and applies
role grants from the separate security administrator.

Verified denials (19 assertions, all pass):

* runtime: `CREATE TABLE`, `CREATE SCHEMA`, `ALTER TABLE`, `DROP TABLE`,
  `TRUNCATE`, `CREATE ROLE`, `CREATE DATABASE`, `SET ROLE owner`,
  `DELETE`/`UPDATE` predictions, `DELETE` decisions,
  `DELETE` publication control events, and operator `ENABLE` insertion.
* runtime `GRANT ... TO PUBLIC` is a no-op warning only; `PUBLIC` still has no
  `SELECT` on predictions.
* research: write under read-only transaction (`25006`), write with read-only
  disabled (`42501`), `UPDATE`, `DELETE`, `CREATE TABLE`.
* dashboard: write under read-only transaction (`25006`).

Verified allowed operations:

* application: `ingest_runs` insert and lifecycle update; checkpoint
  insert/update/delete; preflight read path; HALT insert.
* research: reads authorized prediction rows and the A2 history read path
  (`match_stat_observations` → `match_versions` → `players`/`matches` →
  `tournament_editions`).
* dashboard: joins predictions/runs/matches.
* owner: `CREATE TABLE` / `DROP TABLE` still works.

Exact runner preflight through the restricted login:

```text
sentinels_ready=true
runtime_role_restricted=true
session_role_restricted=true
reference_data_ready=true
halt_confirmed=true (after synthetic HALT)
halt_window.ready=true
publications_at_or_after_halt=0
startup_ddl_free_verified=false
full_schema_equivalence_verified=false
release_authorized=false
provider_calls=0
```

## 2. Backup and restore acceptance

Script: `ops/security/backup_restore_rehearsal.py`
(host `pg_dump`/`pg_restore` or `--container`; synthetic data only).

Procedure executed:

1. Create `tennis_backup_src` and `tennis_backup_dst`.
2. Apply the manifest, provision checkpoint and roles, seed synthetic
   tournament/match/history/predictions/decision/settlement/odds/health/ledger/
   identity/checkpoint/HALT rows.
3. `pg_dump -Fc`, SHA-256 the dump.
4. `pg_restore` into the second database.
5. Compare schema columns, constraints, triggers, indexes, functions, all table
   row counts, checkpoint rows and control events.
6. Re-test append-only triggers in rolled-back transactions.
7. Re-run the restricted preflight, research read and dashboard read against the
   restored database.

Results (evidence in `docs/research/evidence/`):

| Schema set | Tables | Rows | Checks | Dump | SHA-256 | Dump | Restore |
| --- | --- | --- | --- | --- | --- | --- | --- |
| PR456 0001-0022 | 43 | 33 | 13/13 | 283,122 B | `42497ed1…0e38` | 0.469 s | 3.418 s |
| 0001-0024 | 45 | 35 | 13/13 | 303,872 B | `6f2b119f…6730` | 0.367 s | 14.204 s* |

\* The 0001-0024 evidence run shared the lab with the full suite; an earlier
isolated 0001-0024 run measured 2.585 s restore with the same 13/13 checks.

All of these were true for both runs: schema columns, constraints, triggers,
indexes, functions, row counts, checkpoints, HALT continuity (exactly one HALT,
no ENABLE), immutability, preflight readiness, app select/no-DDL, research read,
dashboard read. `identity_history_delete` is `ABSENT` on the PR456 schema because
migration 0024 does not exist there; all present immutable tables enforced.

### Production backup procedure (not executed)

1. Obtain separate written authorization for the production backup window.
2. Confirm HALT is active and record the exact HALT event time; confirm no
   `ENABLE` and no `published_at` at/after HALT. Do not restart the CRASHED
   live-runner.
3. Use a dedicated read-only backup credential (or the migration owner during a
   quiescent window) with `PGOPTIONS='-c default_transaction_read_only=on'`.
4. `pg_dump -Fc --no-password` to an encrypted, access-controlled location;
   never place the DSN or password on the command line or in shell history.
5. Record SHA-256, byte size, server version, database size, `pg_dump` version
   and the exact HALT timestamp in the evidence manifest.
6. Copy off-host and verify the checksum at the destination.
7. Restore into an isolated instance, not production. Run this rehearsal's
   verification (schema/constraints/triggers/counts/checkpoints/HALT/
   immutability/preflight).
8. Only after the isolated restore passes may a production recovery or cutover
   be proposed. A production restore itself requires separate authorization.

## 3. Service and credential cutover inventory

Source: `railway status --json` and `railway service list --json` metadata only
(service IDs, names, source, deployment status, cron, start command, branch,
commit). No variable values were retrieved or printed.

Actual unique service instances: **26** in project
`c8eda2f4-0b73-43e3-a9e4-186e9e2b4190`, environment
`6b70ae97-9b39-45c8-91d0-3ff0d8657ce4`.

Reconciliation of the reported 19/21:

* **21 listed names** = the 20 repository-sourced application services plus
  `tennis-identity-backfill-executor` (container job running the same identity
  DB script). This is the most consistent derivation of the prior list; the
  original 21-name list itself is not stored in this repository.
* **19 database-bound consumers** = those 21 minus
  `tennis-sportradar-probe-once` (HTTP dashboard probe only) and
  `tennis-replay-v2-final` (completed replay artifact server; its DB work ran
  once at startup).
* **5 outside the 21** = `Postgres`, `Postgres-Sdqz`,
  `tennis-0021-migration-check-20261030`,
  `tennis-pre0021-pg-backup-20261030`,
  `tennis-sportradar-identity-apply-clean`.
* Of the 19 bound consumers, **9 have an active/direct DB code path** and
  **10 are retired stubs or never-deployed**; they remain credential-bound and
  must be deliberately unbound, not restarted.

| Service ID | Name | Class | DB-bound | Last deployment |
| --- | --- | --- | --- | --- |
| `bb3a2bc9-a198-401c-9190-12cbf562f9ba` | tennis-dashboard | ACTIVE_SERVICE | yes | `3ca20c2` (dashboard rollback floor) |
| `4bf96d81-43e4-4a25-b162-cf20d86ce63b` | tennis-live-runner | SCHEDULED_WORKER (`0 * * * *`), CRASHED/stopped | yes | `ad65894` |
| `548f4310-7872-4efd-a951-ee842da9407e` | tennis-validation-runner | SCHEDULED_VALIDATION (`10 8 * * *`), stopped | yes | `b6b7e50` |
| `d9bb3938-30db-4e00-9e7f-80a5b5e8d514` | tennis-replay-v2-final | EVIDENCE_SERVER (completed replay, resident) | no (runtime) | `e1cb79b` |
| `63b1c06a-d5f9-4929-9ab0-1ad3f8a1cfcc` | tennis-aged-results-repair-preview-20261117 | VALIDATION_ONESHOT, stopped | yes | `b52a86c` |
| `d2189d18-4aad-4fc4-9062-c6a0e39d7af5` | tennis-provider-rehearsal | VALIDATION_ONESHOT, stopped | yes | `8ef434e` |
| `e1a993ad-2f57-4fcf-9623-546628d870d8` | tennis-replay-v2-once | VALIDATION_ONESHOT, stopped | yes | `9801175` |
| `dead6786-71cd-4975-ad1e-fb961b4d5dac` | tennis-sportradar-identity-apply-v2 | VALIDATION_ONESHOT, FAILED/stopped | yes | none |
| `95d0c5aa-bb1e-485d-b168-450297b500f0` | tennis-walkover-provider-dryrun-20261030 | VALIDATION_ONESHOT, stopped | yes | `291869f` |
| `017a1ffe-25c4-4779-8092-d9281cf7d710` | tennis-identity-backfill-executor | IMAGE_JOB, stopped | yes | none |
| `8509168d-b6ca-4bf1-854f-5431dfa8db06` | tennis-0021-migration-check-20261030 | IMAGE_JOB, stopped | yes | none |
| `a3bef4bc-0004-42f1-bfef-4eea25f07587` | tennis-pre0021-pg-backup-20261030 | IMAGE_JOB, stopped | yes | none |
| `29dd8aea-994e-4a84-867d-9fa168daa8a3` | tennis-sportradar-identity-apply-clean | IMAGE_JOB, stopped | yes | none |
| `e621cbf9-5589-4d20-ae3f-a7ec3588bd52` | tennis-a2-backfill-once | RETIRED_STUB, stopped | yes (bound) | `f62a49d` |
| `64226772-33c4-4d86-bcb6-bdc6f9ac8459` | tennis-a2-backfill-run-20260918 | NEVER_DEPLOYED stub | yes (bound) | none |
| `2185bc2f-2c9c-4248-a5a7-2063ef4a41fd` | tennis-live-failover-once | RETIRED_STUB, stopped | yes (bound) | `cbd6635` |
| `cd5cd025-16a0-4080-a3d1-91ce0462d1df` | tennis-oddspapi-shadow-once | NEVER_DEPLOYED code | yes (bound) | none |
| `03b1e12d-3ce0-48e8-959b-a3e6f965354e` | tennis-replay-official | RETIRED_STUB, stopped | yes (bound) | `98a6820` |
| `e5d2347a-76fa-468d-8291-e01da3fb7735` | tennis-replay-once | RETIRED_STUB, stopped | yes (bound) | `98a6820` |
| `04018b5b-28b3-4b82-a39e-0ed43dd2729f` | tennis-results-test | RETIRED_STUB, stopped | yes (bound) | `6485286` |
| `11d7cda4-efd0-4013-a805-ae8a6ba8c3e8` | tennis-sportradar-identity-apply | NEVER_DEPLOYED test command | yes (bound) | none |
| `18b1a179-a572-4281-99c0-62a5c8cdef43` | tennis-sportradar-probe-once | NEVER_DEPLOYED HTTP probe | no | none |
| `168c014b-9893-4904-a86b-ae4499b839ef` | tennis-sportradar-terminal-probe | RETIRED_STUB, resident | yes (bound) | `c9ba062` |
| `e749a48f-a7d9-4ac1-a62e-2db1e2047d17` | tennis-ui-test | RETIRED_STUB, stopped | yes (bound) | `1acd7c0` |
| `3e66e9c3-6bd8-4d12-9982-10f0a7a044f0` | Postgres | DATABASE | n/a | — |
| `51139141-be90-4811-9726-54529f506c31` | Postgres-Sdqz | DATABASE | n/a | — |

Variable names relevant to cutover (names only; values were not retrieved):
`TENNIS_DATABASE_URL`, `DATABASE_URL`, `TENNIS_ENVIRONMENT`, `PORT`,
`MIGRATION_DB_URL`, `TENNIS_BACKUP_SOURCE_URL`,
`IDENTITY_DB_PREVIEW_SCRIPT`, `IDENTITY_DB_PREVIEW_STDERR_SCRIPT`.

### Credential rotation and restricted-role cutover sequence

1. **Preserve HALT.** Record the exact active HALT event. Confirm zero `ENABLE`
   and zero `published_at` at/after HALT. Do not insert any control event.
2. **Do not wake retired work.** Leave the CRASHED/stopped live-runner and all
   stopped one-shots stopped. Do not start, rebind or restart retired services.
3. **Take the authorized backup** using section 2 and verify the isolated restore.
4. **Provision roles in production** with a security administrator: owner remains
   migration-only; runtime/research/dashboard receive the matrix. Provision the
   checkpoint table as owner. Re-run the exact preflight as the runtime login.
5. **Rotate read-only first:** research and dashboard credentials, then verify
   reads and deny writes. No service restart is required if the platform can
   inject the new DSN on next scheduled start.
6. **Rotate validation:** `tennis-validation-runner` and active one-shot
   validation jobs, one at a time. Verify each connection and terminal health.
7. **Rotate dashboard:** update its DSN, restart only the dashboard, verify Today
   and history read paths.
8. **Rotate live-runner last:** update its DSN, then start exactly one cycle only
   after the preflight passes. HALT must still block publication. Record zero DDL
   attempts and terminal health.
9. **Retire old credentials:** after all 19 bound consumers are either moved or
   deliberately unbound, revoke/rotate the old runtime credential. Keep the
   migration owner credential separate and offline.
10. **Rollback:** revert the DSN variable on the affected service to the previous
    credential; do not ENABLE publication. Dashboard rollback must deploy
    `3ca20c2` or a later commit, never an earlier one.

## 4. Runner operational acceptance

Executed against the isolated restricted-role database with synthetic transport
stubs only. No provider request was made.

| Scenario | Result |
| --- | --- |
| Cold start, primary HTTP 429, fallback selection | exit 2; `PROVIDER_CIRCUIT OPEN`; health `live_status=2` |
| Warm start, fallback success | exit 0; fallback pair used; health `live_status=0` |
| Interrupt during live stage | KeyboardInterrupt propagated; terminal health `LIVE_BATCH_EXCEPTION`, exit 2; lock released |
| Restart after interrupt | exit 0; lock reacquired; `VALIDATION_ONLY`; no skipped-batch marker |
| Runtime DDL | 0 attempted DDL statements through the real restricted login |
| Prediction preservation | prediction probability `0.600000` and completed run intact after interrupt/restart |
| HALT preservation | exactly one HALT, zero ENABLE, zero publications at/after HALT; preflight halt window ready |
| Settlement | first eligible BET settled `WON`; second pass `inserted=0, existing=1` (idempotent) |
| HALT gate | new BET publication raised `PublicationError: publication halted by control state`; `published_at` remained NULL |

Targeted regression tests (same isolated database):
`test_live_model_cache.py`, `test_shadow_strategy.py`, `test_validation_mode.py`,
`test_production_batch_circuit.py`, `test_final_bet_publication.py`:
**37 passed, 0 failed**. `test_production_batch_staging_postgres.py`:
**1 passed, 0 failed**.

### Full-suite validation

A clean full-suite run against the isolated PostgreSQL instance produced
**2,569 passed, 20 failed, 40 skipped** in 1,998.58 s. All 20 failures were the
same expected consequence of making checkpoint provisioning explicit: those
tests called `load_checkpoint`/`save_checkpoint` without an owner-provisioned
`live_model_state_checkpoints` table. `tests/conftest.py` now provisions that
table explicitly after migrations, matching production. The four affected test
modules (`test_a2_cache_runtime_stability.py`,
`test_api_tennis_match_stats.py`, `test_api_tennis_stats_backfill.py`,
`test_full_slate_runner.py`) then passed **55/55** in 137.43 s.

A second full run for a final single-number count was aborted at 87 % when the
local Docker/PostgreSQL lab stopped accepting connections; the partial progress
showed cascading fixture errors from that outage, not assertion failures. It is
reported as infrastructure-aborted, not as a code result. The targeted and
affected-module counts above are the valid post-fix evidence.

### Remaining rollback requirements

* Dashboard: rollback target must be `3ca20c2` or later. The current deployment
  is exactly `3ca20c2`; no older dashboard image is acceptable.
* Runner: the current live-runner deployment is `ad65894` and is CRASHED/stopped.
  Any restart must use the accepted restricted-role preflight and must not
  ENABLE publication. Prefer the reviewed PR456 head `282e4aa` over an older
  image.
* Database: rollback means restoring a verified dump into a new database, not
  dropping or rewriting production tables. Re-run the 13-check rehearsal before
  switching traffic.
* Roles: rollback means restoring the previous service DSN, then revoking the new
  role only after confirming no sessions remain. Never use a HALT change as a
  rollback mechanism.
* If the preflight fails on any service, stop that service's cutover and revert
  only that variable. Do not proceed to the next consumer.

## 5. Genuine remaining production dependencies

These are not solvable in the isolated lab and require separate authorization or
owner decisions:

1. Production backup execution, encryption, off-host custody and the production
   restore authorization.
2. Production role creation/ownership transfer and credential rotation; the
   Railway database currently has no separate dedicated runtime/research/
   dashboard logins.
3. Production checkpoint-table provisioning (not in the migration manifest) and
   verification that the existing table matches the owner-provisioned definition.
4. The shadow strategy tables are not in the migration manifest. The verify-only
   runner guard will defer the shadow lane unless the owner pre-provisions them.
5. The 19 bound consumers include 10 retired/never-deployed services. They must
   be deliberately unbound or deleted; blindly rotating or restarting them is
   prohibited.
6. `startup_ddl_free_verified` and `full_schema_equivalence_verified` remain
   `false` in the preflight by design. The zero-DDL trace covers the exercised
   runner paths; it is not a proof for every future code path.
7. No production database mutation, credential rotation, deployment, worker
   start, migration, supplier request or HALT change was performed.

The runtime `ENABLE` gap found during review is closed: the application role no
longer receives table-wide INSERT on `publication_control_events`. It receives
column-level INSERT on `action`, `source`, `reason` and `created_at` only, and
`halt_publication` omits the operator `actor` column when no actor is supplied.
The operator owner role retains ENABLE authority.

## 6. Production execution record — 2026-12-08

Operator: Migs Leysa (Railway), miiiigs (GitHub), release ownership delegated by
Brian. Machine-readable evidence:
`docs/research/evidence/production_cutover_20261208.json`.

### 6.1 Binding and HALT

Production project `c8eda2f4-0b73-43e3-a9e4-186e9e2b4190`, environment
`6b70ae97-9b39-45c8-91d0-3ff0d8657ce4`, database `Postgres-Sdqz`
(`51139141-be90-4811-9726-54529f506c31`), database `railway`, PostgreSQL
18.6, 883 MB, system identifier `7682725502941614145`.

Exactly one control event exists: `HALT`, source `OPERATOR`, actor
`Migs Leysa`, at `2026-12-02T12:51:06.838234Z`. There are zero `ENABLE`
events and zero publications at or after the HALT (610 published, latest
`2026-12-01T16:02:09Z`).

The runner was deployed at `ad65894` on `fix/tennis-aligned-five-day-rolling-20261028`
with cron `0 * * * *`, and every hourly cycle crashed with
`IMPLEMENTATION_FAILED: PublicationError: publication halted by control state`.
The old revision treated the active HALT as fatal.

### 6.2 Release candidate selection

| PR | Head | CI | Decision |
| --- | --- | --- | --- |
| 456 | `64239aca` | postgres-foundation, rollback build review, GitGuardian all pass | accepted |
| 451 | `b7decde` | `postgres-chromium`/`postgres-foundation` pass, **GitGuardian fails**, rollback review skipped | blocked, not released |

PR451 contains the PR456 head plus 74 commits, but its failing security gate
means it was not used. A failed gate was not bypassed.

### 6.3 Backup, custody and isolated restore

`pg_dump` 18.6 custom format, run inside the database container over the unix
socket with a read-only session: **126,217,551 bytes**, SHA-256
`f5263aac…b77d`. Local copy matched the in-container digest byte-for-byte.
Encrypted with AES-256-GCM (key in DPAPI-protected local custody, fingerprint
`41d3c248…4345`): 126,217,587 bytes, SHA-256 `cf8e616f…9965`, decrypt
round-trip matches. Ciphertext stored in a private Railway bucket
(`tennis-prod-backup-custody`, `ams`) and verified by read-back
(`cf8e616f…9965`). The plaintext dump was deleted from the database host.

Restore target: an isolated PostgreSQL 18.7 container, never the live volume.
Result: 56 tables, **1,218 of 1,218** structural objects identical (columns,
constraints, triggers, indexes, functions, views, sequences), 2 HALT-consistent
checkpoints, 51 append-only guards present and rejecting mutation. Production
had 2,170,940 rows against 2,170,167 restored; across 17 tables **every delta
equals exactly the number of rows created in production after the dump
timestamp**, which is point-in-time fidelity rather than drift.

### 6.4 Role separation

Four logins provisioned: `tennis_owner`, `tennis_app`, `tennis_research`,
`tennis_dashboard`; 72 ownership statements. Grants: app `SELECT` 57,
`INSERT` 52, `UPDATE` 8 (7 lifecycle + 1 lock-only), `DELETE` 1
(`live_model_state_checkpoints`); research `SELECT` 26; dashboard `SELECT` 25.
Column-level grants: publication control append
(`action, source, reason, created_at`) and request-ledger finalisation
(`attempt_status, http_status, error_kind, retry_sequence`).

33 assertions over real authenticated connections pass, including refusal of
`CREATE TABLE`/`SCHEMA`/`ROLE`/`DATABASE`, `ALTER`, `DROP`, `TRUNCATE`,
`SET ROLE`, prediction/decision/settlement/control-event mutation, and both
`ENABLE` paths (column grant `42501` for `OPERATOR`, check constraint `23514`
for any other source). Session policies verified: app read-write with 60 s/120 s
timeouts, research read-only 30 s, dashboard read-only 15 s.

Production acceptance exposed five gaps in the isolated matrix, all now fixed in
`ops/security_roles.py` and the new `ops/security/provision_production_roles.py`:

1. a `decisions` guard locks `manager_consensus_results` `FOR UPDATE`, which
   needs row-lock privilege on an append-only table (`APP_LOCK_ONLY_TABLES`);
2. the Type B ledger, `decision_close_evidence` and `decision_veto_audits` were
   missing from the `INSERT` matrix;
3. `oddspapi_request_ledger` finalises an attempt with a four-column `UPDATE`;
4. the Type B, CLV close-evidence and Veto lanes still performed runtime DDL;
5. `provision_roles` was not idempotent for credentials.

### 6.5 Zero-DDL runtime and preflight

`existing_shadow_schema_only()` plus a shared `existing_schema_only()` guard now
cover checkpoint, shadow, Type B, close-evidence and Veto lanes: the runner
verifies owner-provisioned objects and fails closed. Verified against production
as `tennis_app` with no DDL, and no table was created during any cycle
(56 before, 56 after).

Read-only preflight on `64239aca` as `tennis_app`: all ten sentinels true,
reference data ready, runtime role restricted, HALT confirmed, halt window ready
(1 exact HALT, 0 `ENABLE`, 0 publications), `provider_calls=0`,
`review_prerequisites_ready=true`. `startup_ddl_free_verified` and
`full_schema_equivalence_verified` remain `false` by design.

### 6.6 Deployment and execution

Accepted revisions, all CI-green: `a7e0433` (Type B guard), `f522688` (shared
schema guard). Deployed: `2a11fb05-6d41-47f9-837b-2d4f82e34d7a` at `f522688`;
the later ops/test-only commit `c2556ad` produced a skipped build, so the
running image is unchanged. The service now tracks
`review/dec06-integrated-runner-acceptance` instead of the old feature branch,
so the hourly cron keeps the accepted revision.

Two manual cycles and one scheduler-fired cycle exited **0** with
`LIVE_OPERATIONAL_HEALTH status=WARNING freshness=FRESH errors=0`,
`terminal_reason=NORMAL_RETURN`, runs 3190-3195 over 90 targets, predictions and
decisions persisted, settlement idempotent, request ledger written with HTTP 200.
The scheduler tick at 04:02 UTC ran on its own and passed.

Request budget: `ODDSPAPI_BUDGET_BLOCKED oddspapi_cycle_budget_exceeded
planned=7 worst_case=7 limit=5` — the per-cycle cap is enforced and the cycle
fails closed with zero spend, which also means no sharp reference and therefore
no BET candidates.

### 6.7 Open gates

1. PR451 `b7decde` is blocked by a failing GitGuardian gate.
2. Dashboard cutover blocked: `dashboard/auth.py` still creates
   `sports_edge_auth` schema/tables and writes sessions at runtime.
3. Validation runner and the history-refresh dispatcher still perform runtime
   DDL (`history_refresh_checkpoints`).
4. Qualification odds are budget-capped (7 planned against 5), so bookmaker
   acceptance is incomplete.
5. The shared `postgres` superuser DSN is still referenced by roughly twenty
   services, including resident replay/probe services, and was disclosed in a
   local operator log during this work; rotation needs a coordinated window.
6. Ten retired or never-deployed services remain credential-bound and were left
   stopped.
7. No merge to main: main is 322 commits behind and PR456 targets a review base.
8. No model promotion and no customer publication.

## 7. Phase 2 — identity cache, credential hygiene and rotation (2026-12-08, later)

Heads: PR456 `f2931878090c6256a5144930a966c557dff526ef` and its follow-up
`b757777ae90a96455a92f8531e3639ce811f386d` are fully green. PR451
`e11fe035ecefee7a9b948c5d0dfc648af8f9cb89` passes `postgres-foundation` and
`postgres-chromium` but still fails GitGuardian, so it stays NO-GO.

Machine-readable evidence:
`docs/research/evidence/production_acceptance_phase2_20261208.json`.

### 7.1 Derived-cache permission

The 05:02 and 06:03 cycles failed bookmaker acquisition with
`InsufficientPrivilege` while deleting expired `oddspapi_event_identity_cache`
rows. Only the narrow grant was applied:

```sql
GRANT DELETE ON public.oddspapi_event_identity_cache TO tennis_app;
```

The table is a derived cache with no append-only trigger, and
`oddspapi_event_identity_history` is not provisioned in production, so no
canonical identity history is reachable through it. The runtime now has `DELETE`
on exactly two derived tables: `live_model_state_checkpoints` and
`oddspapi_event_identity_cache`.

### 7.2 Invalidation and recovery through the runtime login

Against production, as `tennis_app`, inside a rolled-back transaction: an
expired entry is upserted, `load_cached_identity` returns it,
`partition_cached_identities` invalidates it (warm `{}`, cold `[match]`) and the
row is removed; a fresh identity is then upserted and returned warm with an
exact round-trip. `DELETE` on `predictions`, `decisions`,
`decision_settlements`, `match_source_ids`, `identity_resolution_events`,
`oddspapi_request_ledger`, `publication_control_events` and
`match_stat_observations` is still refused with `42501`.

### 7.3 GitGuardian finding on PR451

Incident `36533543`, occurrence `322024179`, detector Generic Password, commit
`e9704ca15d71218f603810d3df3ce7e50a85b40e`, file
`.github/workflows/integrated-pricing-browser.yml` line 27: the CI service
container's `POSTGRES_PASSWORD`. The literal is the conventional CI placeholder
(`sha256 a942b37c…`) and matches no production credential; the identical value
is the repo-wide test placeholder on `origin/main`. There is nothing to revoke.
A head fix is prepared (`pr451_ci_password_head_fix.patch`, per-run value) but
not pushed, because the gate scans the whole PR range. Closing it needs either a
GitGuardian incident resolution or an approved branch rewrite; see
`pr451_gitguardian_remediation_20261208.md`. No force-push was performed.

### 7.4 Credential persistence and SQL logging

`log_min_error_statement=error`, so a failing `ALTER ROLE … PASSWORD` would have
written the plaintext into the server log. Role passwords are now applied as
client-computed SCRAM-SHA-256 verifiers; the catalog stores the verifier
(`SCRAM-SHA-256$4096:…`), the plaintext never enters SQL text, and a login with
the plaintext succeeds while a wrong password is rejected. Secrets are persisted
DPAPI-protected into a file whose ACL is made private and verified *before* the
first byte is written, then re-verified; a widened ACL aborts the write. The
production secret file was migrated to that format.

### 7.5 Shared credential rotation

`postgres` was rotated with a verifier (fingerprint `122afe787f5a`), verified
over the password-enforcing TCP path: the new credential authenticates and the
previous one is rejected. Retired bindings were removed from nine service
variables across eight stopped or never-deployed services, none of which woke.
Active dependencies updated: `Postgres-Sdqz` (`POSTGRES_PASSWORD`, `PGPASSWORD`,
`DATABASE_URL`), `tennis-dashboard`, `tennis-replay-v2-final`. The dashboard was
redeployed on its unchanged rollback-floor commit `3ca20c2` and is healthy
(`/healthz` 200, no startup errors). `tennis-replay-v2-final` was not restarted;
its resident process keeps its existing connection and the new credential applies
on its next start.

Two environment facts: the Railway SSH tunnel into the container is a `trust`
path where passwords are not enforced, so credential proof must use a real TCP
path; and `Postgres-Sdqz` currently exposes a public TCP proxy that should be
reviewed for removal.

### 7.6 Scheduled acquisition after the fix

The 07:01 UTC tick ran on its own: exit 0, health `WARNING/FRESH`,
`completed_runs=1 targets=65 errors=0`, no permission errors. Acquisition made
exactly one discovery request (`SUCCESS`, HTTP 200) and then
`ODDSPAPI_BUDGET_BLOCKED oddspapi_cycle_budget_exceeded planned=7 worst_case=7
limit=5`. Ledger rows for the 07:00 bucket are now finalised `SUCCESS` rather
than stranded `RESERVED`, which is the direct improvement from the grant.

HALT is unchanged: one `HALT`, zero `ENABLE`, 610 published decisions with the
latest at `2026-12-01T16:02:09Z`, and 56 public tables throughout (no DDL).
