# Credential rotation and `tennis_research` grant preparation — 2026-12-10

**Status: PREPARED ONLY. No credential has been rotated, no password has been changed, and no grant has been applied.**

The previously exposed production PostgreSQL DSN is treated as compromised. This document records the non-secret dependency inventory, the exact rotation/recovery sequence, the minimum `tennis_research` SELECT surface, and the acceptance checks required before the incident can be closed. No credential value is reproduced here.

## 1. Scope and inventory

| Item | Finding |
|---|---|
| Primary database service | `Postgres-Sdqz` |
| Secondary database service | `Postgres` (no application dependents found; not implicated by the exposed DSN) |
| Exposed credential class | Primary service owner login (`postgres`), not the application or research role |
| Application services with database credentials | 13 |
| Application services using the owner credential | 1: `tennis-replay-v2-final` |
| Application services using non-owner roles | 12, all pointing at `Postgres-Sdqz` (`tennis_app` or `tennis_dashboard`) |
| Database-service variable keys to update | `DATABASE_URL`, `PGPASSWORD`, `POSTGRES_PASSWORD` on `Postgres-Sdqz` |
| Dependent service variable keys to update | `DATABASE_URL` and `TENNIS_DATABASE_URL` on `tennis-replay-v2-final` |
| Committed connection-string scan | 64 matches; 0 production host literals. All are local/test/service-name placeholders or empty-password references. |
| HALT last observed | `HALT`, operator, 2026-12-02, recorded in the preserved `fa98853` evidence. Must be re-verified after rotation through the restricted role. |

Service health at inventory time:

- Active: `Postgres-Sdqz`, `tennis-dashboard`, `tennis-replay-v2-final`, `Postgres`.
- Scheduled: `tennis-live-runner` hourly (`0 * * * *`); `tennis-validation-runner` daily at `08:10`.
- One-off/stopped: remaining probe, replay, migration and backfill services.
- Pre-existing failure: `tennis-sportradar-identity-apply-v2` latest deployment is `FAILED` and stopped. It is not a credential-rotation dependency; do not conflate it with this incident.

The full sanitized inventory is in `docs/operations/evidence/credential_dependency_inventory_20261210.json`.

## 2. Rotation sequence (execute only after explicit authorization)

### 2.1 Pre-flight

1. Confirm the authorization window and that HALT is still the latest publication-control action.
2. Take a fresh backup of the `Postgres-Sdqz` volume. Record only the backup ID/status and checksum metadata, never credential values.
3. Rehearse restore to a new isolated PostgreSQL service and verify table counts for `predictions`, `prediction_runs`, `match_result_observations` and `publication_control_events`. Do not repoint production at the rehearsal service.
4. Confirm the only application owner-credential dependent is `tennis-replay-v2-final`. Re-run the dependency inventory immediately before rotation; stop if a new owner-credential dependent appears.
5. Schedule outside the hourly `tennis-live-runner` run and the daily `tennis-validation-runner` run, or temporarily pause those schedules with separate approval. HALT already blocks publication, but the runner still opens database connections.
6. Confirm an admin workstation with `psql` or the Railway database console is available for `\password`. Keep the approved secret store open; do not put the new password on a command line, in shell history, in a file, or in chat.

### 2.2 Change the role password

Connect to the primary database as the owner with the current credential, then use the interactive password command so the new secret is never written to history:

```text
railway connect Postgres-Sdqz --environment production
\password postgres
\q
```

The new secret must come directly from the approved secret store. Do not paste it into a shell command.

**Checkpoint:** before changing any Railway variable, open a new session with the new owner secret and run `SELECT 1`. If this fails, stop: the old credential is still active and no variable has been changed yet.

### 2.3 Update the primary database service variables

Set all three keys on `Postgres-Sdqz` from secure stdin with deploys suppressed until the set is complete:

```text
<approved-secret-store-read-command> | railway variable set PGPASSWORD --stdin --service Postgres-Sdqz --environment production --skip-deploys
<approved-secret-store-read-command> | railway variable set POSTGRES_PASSWORD --stdin --service Postgres-Sdqz --environment production --skip-deploys
<approved-secret-store-read-command> | railway variable set DATABASE_URL --stdin --service Postgres-Sdqz --environment production --skip-deploys
```

Do not change `PGUSER`, `POSTGRES_USER`, `PGHOST`, `PGPORT` or `PGDATABASE`. Do not use `--json` on these commands: it can echo the value.

### 2.4 Update the owner-credential application

Only `tennis-replay-v2-final` uses the owner login. Set both keys from secure stdin:

```text
<approved-secret-store-read-command> | railway variable set DATABASE_URL --stdin --service tennis-replay-v2-final --environment production --skip-deploys
<approved-secret-store-read-command> | railway variable set TENNIS_DATABASE_URL --stdin --service tennis-replay-v2-final --environment production --skip-deploys
```

The 12 non-owner application services do not need credential changes. Monitor them; do not rewrite their DSNs and do not switch them to the owner login.

### 2.5 Restart and invalidate old sessions

1. Redeploy `tennis-replay-v2-final` so it picks up the new variables:

   ```text
   railway redeploy --service tennis-replay-v2-final --environment production --yes
   ```

2. Do not restart `Postgres-Sdqz` unless Railway requires it. The role password was already changed; the variable update is for clients and future recovery.
3. Terminate remaining owner sessions that authenticated with the old password, using the new owner secret and excluding the current session:

   ```text
   psql "<NEW_OWNER_DSN_FROM_APPROVED_SECRET_STORE>" -X -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename='postgres' AND pid <> pg_backend_pid();"
   ```

### 2.6 Verify old credential rejection

Attempt one connection with the quarantined exposed DSN from an isolated client. Record only the boolean rejection and SQLSTATE (`28P01`/password authentication failed). Do not print the DSN or the server error body.

```text
psql "<OLD_EXPOSED_DSN_FROM_QUARANTINE>" -X -c "SELECT 1"
```

Expected: nonzero exit and authentication failure. If the old credential still works, stop and escalate; do not continue acceptance.

## 3. Recovery procedure

| Failure point | Recovery |
|---|---|
| New password does not work before variables change | Old credential is still active. Re-enter `\password postgres` carefully or abandon the rotation window; no variable has changed. |
| Password changed, variable update fails | Use the new secret to set the remaining keys. The old password is already invalid; do not revert the role password. |
| New secret lost after `ALTER ROLE` | Use Railway's native credential reset if available; otherwise restore the pre-rotation volume backup to a new service, repoint `DATABASE_URL`/`TENNIS_DATABASE_URL`, verify, and rotate again. Never restore the old password. |
| `tennis-replay-v2-final` fails after redeploy | Fix its two DSNs and redeploy. Do not roll back to a deployment that embeds the compromised credential. If it cannot be fixed, leave it stopped; it is an artifact server, not the betting publication path. |
| A non-owner application fails | It uses `tennis_app`/`tennis_dashboard`, not the rotated owner login. Investigate separately; do not revert the owner password. |
| New secret leaks during the window | Treat as a second incident: rotate again immediately to a new secret, repeat variable updates and rejection tests. |

Restore rehearsal and backup metadata must be recorded before execution. HALT stays in place throughout.

## 4. Minimum `tennis_research` SELECT grants (prepared only)

The prepared SQL is `ops/validation/research_role_minimum_select_grants_20261210.sql`. It grants only `CONNECT`, schema `USAGE`, and `SELECT` on the strict research surface:

`predictions`, `prediction_runs`, `prediction_run_targets`, `matches`, `match_versions`, `match_result_observations`, `match_stat_observations`, `manager_consensus_results`, `tournament_editions`, `rating_snapshots`, `players`, `player_source_ids`, `ingest_runs`, `model_identity_bridge_events`, `player_name_versions`, `player_alias_versions`, `player_aliases`, `match_version_sources`, `agent_config_versions`, `publication_control_events`.

It grants no `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `REFERENCES` or `TRIGGER`. It does not create or alter the role and does not set a password. The verification SQL is `ops/validation/research_role_grant_verification_20261210.sql`; it checks every required SELECT, the schema CREATE sentinel, and every write flag across `public`.

The `tennis_research` role has no credential recorded in Railway service variables. Before restricted research can run, a password must be provisioned in the approved secret store and set interactively as an administrator. Do not store the research DSN in Railway service variables and do not reuse the owner login.

At `34c49d6`, the recovery runner rejects any non-`tennis_research` session and requires SELECT on `predictions`, `agent_config_versions` and `match_version_sources` with INSERT false. The preserved `fa98853` evidence was an owner-session execution and remains historical evidence only; it is not restricted-role acceptance.

## 5. Acceptance checks

| Check | Evidence | Pass criterion |
|---|---|---|
| Backup | Railway volume backup ID/status | Backup exists and restore rehearsal passed |
| Old owner credential rejected | Isolated connection with quarantined DSN | `28P01`/authentication failure; no value logged |
| New owner credential accepted | New isolated connection | `SELECT 1` succeeds |
| Primary variables updated | Key names only | `DATABASE_URL`, `PGPASSWORD`, `POSTGRES_PASSWORD` updated; no other key changed |
| Owner application updated | Key names only | `tennis-replay-v2-final` both DSN keys updated; redeploy `SUCCESS` |
| Application health | Railway status + `/healthz` | Dashboard and replay server healthy; no DB auth errors in logs |
| Scheduled runners | Next cron/daily run | `tennis-live-runner` and `tennis-validation-runner` complete without auth errors |
| Research grants | Verification SQL | All 20 SELECTs true; every write flag false; schema CREATE false |
| Restricted login | New research DSN | `current_user = session_user = tennis_research` |
| Restricted reconciliation | `a2_original_support_reconciliation_exec_20261210.py` | Exit 0; 466 located; counts/hashes match `fa98853` |
| Strict module | Support reconciliation CLI | 466 located; matrix all `UNKNOWN`; no movement certified (diagnostics remain absent) |
| HALT | `python -m sports_edge_tennis.ops.publication_control status` | Latest action `HALT`; no new `ENABLE` |
| Secret hygiene | Repo/log scan, GitGuardian | No credential value in git, logs, shell history or chat |

## 6. Outstanding blockers

1. **Authorization** for the rotation and the grants has not been given.
2. Backup and restore rehearsal have not been performed.
3. `tennis_research` has no provisioned credential in Railway or the secret store.
4. The minimum grants are prepared but not applied; current SELECT coverage is not sufficient for the strict path.
5. `tennis-sportradar-identity-apply-v2` has a pre-existing failed deployment unrelated to this credential.
6. Post-rotation application, HALT and restricted-research acceptance have not been executed.

## 7. Authorization requested

To proceed, explicitly authorize:

1. the primary `Postgres-Sdqz` owner-password rotation and the `tennis-replay-v2-final` DSN updates;
2. the backup and restore rehearsal;
3. the minimum `tennis_research` SELECT grants and secure password provisioning.

No rotation, password change, grant or deployment will be executed before that authorization.
