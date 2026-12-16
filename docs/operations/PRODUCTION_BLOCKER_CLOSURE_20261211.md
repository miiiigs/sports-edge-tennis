# Production blocker closure — 2026-12-11

**Status: targeted corrections prepared locally; draft PR #458 remains open and
non-deploying. No production backup, migration, deployment, credential change,
provider traffic increase or publication enable has been performed. HALT is
preserved.**

This document closes the four blockers identified after independent remote
acceptance. It supersedes only the blocker status in
`FINAL_RELEASE_SUBMISSION_20261211.md`.

## 1. Restricted runtime generation guard

### Root cause

PostgreSQL requires `UPDATE` privilege for `SELECT ... FOR SHARE`. The runtime
role `tennis_app` has `SELECT` only on `input_generation_revisions`, so the
revision guard could not lock the counter rows under the real runtime login.

### Correction

Migration `0029` now defines a narrowly scoped, deterministic,
`SECURITY DEFINER` function:

```sql
lock_input_generation_revisions()
RETURNS TABLE(relation_name TEXT, revision BIGINT)
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT r.relation_name, r.revision
    FROM public.input_generation_revisions AS r
    ORDER BY r.relation_name
    FOR SHARE;
$$;
```

- The function runs as the migration owner, which owns the counter table.
- It returns only names and counters, never row data from other relations.
- The caller's transaction owns the locks, so the existing staleness guarantee
  is preserved: a conflicting committed mutation is visible, and a later
  mutation blocks until the guarded write commits.
- `PUBLIC` execute is revoked. The runtime role receives only
  `EXECUTE` on this function, not `UPDATE` on the counter table.
- The Python guard now calls this function for the locking read and verifies
  all 21 statement triggers are present, enabled and bound to
  `bump_input_generation_revision()`. Missing or disabled triggers fail closed.
- The down migration drops the function, and the cumulative schema snapshot
  was updated consistently.

### Acceptance evidence

| Case | Evidence | Result |
|---|---|---|
| Actual restricted runtime login executes capture and guarded write | `recovery-rehearsal-pg18.json` — `restricted_generation_guard_executes` | PASS |
| Restricted role cannot mutate counters | same evidence — `restricted_counter_mutation_denied`; real `tennis_app` raises `InsufficientPrivilege` | PASS |
| Function is executable by `tennis_app` | `recovery-rehearsal-pg18.json` — `generation_lock_function_executable`; security acceptance | PASS |
| Missing trigger | `test_missing_generation_trigger_fails_closed` | PASS |
| Disabled trigger | `test_disabled_generation_trigger_fails_closed` | PASS |
| Concurrent commit between capture and write | existing `test_concurrent_worker_cannot_commit_between_verify_and_write` | PASS |
| Stale token | existing revision/oracle rejection tests | PASS |
| Recovery epoch mismatch | existing `test_recovery_epoch_must_match` | PASS |
| Migration/snapshot consistency | `test_latest_cumulative_snapshot_matches_migrated_schema`, migration acceptance PG16/PG18 | PASS |

## 2. GitGuardian incidents

Exact findings returned by the GitGuardian GitHub check (no credential values
reproduced):

| Incident | Occurrence | Commit | File | Classification |
|---|---|---|---|---|
| [36533543](https://dashboard.gitguardian.com/workspace/729475/incidents/36533543?occurrence=322671415) | 322671415 | `899dd24f396f439e0ec789ad5b3554cc86511b5b` | `docs/research/evidence/pr451_ci_password_head_fix.patch` | Historical documentation of the CI placeholder fix |
| [36533543](https://dashboard.gitguardian.com/workspace/729475/incidents/36533543?occurrence=322024179) | 322024179 | `e9704ca15d71218f603810d3df3ce7e50a85b40e` | `.github/workflows/integrated-pricing-browser.yml` | Historical GitHub Actions ephemeral Postgres placeholder |

Both findings are the conventional throwaway GitHub Actions PostgreSQL
placeholder used for a job-scoped `postgres:16` service. The current workflow
already uses a per-run value. The value protects no external system and requires
no rotation.

The required GitGuardian workspace permission/API token is **not available in
this environment**, so the findings could not be classified programmatically.
No suppression, check bypass or history rewrite was performed.

**Owner action required:** in GitGuardian workspace `729475`, mark both
occurrences `36533543/322671415` and `36533543/322024179` as test/non-secret
(revoked/test), or explicitly authorize a history rewrite and force-push. The
GitGuardian check will remain red until one of those actions is taken.

## 3. Production release preparation

### Actual production baseline — measured read-only

Evidence: `production-schema-ledger.json` and `production-runtime-baseline.json`.

| Item | Actual value |
|---|---|
| Database | `railway` |
| Server | PostgreSQL 18.6 |
| Highest contiguous migration | `0022_defaulted_outcome` |
| Applied versions | 22 |
| Pending versions | `0023`, `0024`, `0025`, `0026`, `0027`, `0028`, `0029` |
| Roles present | `tennis_app`, `tennis_dashboard`, `tennis_owner`, `tennis_research` |
| Latest publication control | `HALT`, `OPERATOR`, `2026-12-02T12:51:06.838234+00:00` |
| ENABLE events after HALT | 0 |
| PITR | disabled (`enabled=false`, `bucketWired=false`) |

Production is **not** at `0026`. The ordered activation sequence must therefore
start at `0023`.

### Logical backup and isolated restore

Run as an authorized operator; never echo the DSN.

```powershell
# 1. Full custom-format dump (schema, data, ownership, ACLs).
pg_dump -Fc --dbname "$env:PRODUCTION_OWNER_DSN" `
  --file "tennis-prod-pre-0023-<UTC timestamp>.dump"

# 2. Role definitions separately (pg_dump does not include cluster roles).
pg_dumpall --roles-only --dbname "$env:PRODUCTION_OWNER_DSN" `
  --file "tennis-prod-roles-<UTC timestamp>.sql"

# 3. Record integrity metadata.
Get-FileHash "tennis-prod-pre-0023-<UTC timestamp>.dump" -Algorithm SHA256
```

Isolated restore and verification:

```powershell
createdb -h <isolated-host> -U <admin> tennis_restore_probe
psql -h <isolated-host> -U <admin> -d postgres -f "tennis-prod-roles-<UTC timestamp>.sql"
pg_restore -h <isolated-host> -U <admin> -d tennis_restore_probe `
  --exit-on-error "tennis-prod-pre-0023-<UTC timestamp>.dump"
```

Verify, before any production migration:

1. `pg_restore -l` archive manifest is readable and complete.
2. Role list and memberships match `tennis_app`, `tennis_dashboard`,
   `tennis_owner`, `tennis_research`.
3. Table ACLs are present (`has_table_privilege` for each role).
4. Migration signatures report contiguous `0022` using
   `production_schema_ledger_probe.py`.
5. `publication_control_events` latest action is `HALT`; no ENABLE after HALT.
6. No row counts or append-only triggers are lost relative to the source.

An isolated restore is not authority to repoint production.

### Ordered migration activation

Apply exactly this order as the owner, with `ON_ERROR_STOP`:

```text
0023_prediction_feature_snapshots.up.sql
0024_oddspapi_identity_history.up.sql
0025_identity_provenance_v2.up.sql
0026_forward_evidence_outbox.up.sql
0027_private_agent2_input_evidence.up.sql
0028_private_settlement_dispute_events.up.sql
0029_input_generation_revisions.up.sql
```

Then apply the minimal permissions. Prefer rerunning the reviewed
`provision_roles` matrix; the explicit minimum is:

```sql
GRANT SELECT, INSERT ON public.prediction_feature_snapshots TO tennis_app;
GRANT SELECT, INSERT ON public.oddspapi_event_identity_history TO tennis_app;
GRANT SELECT, INSERT ON public.identity_resolution_provenance TO tennis_app;
GRANT SELECT ON public.identity_resolution_provenance TO tennis_research;
GRANT SELECT, INSERT ON public.private_agent2_input_evidence TO tennis_app;
GRANT SELECT, INSERT ON public.private_settlement_dispute_events TO tennis_app;
GRANT SELECT ON public.private_agent2_input_evidence TO tennis_research;
GRANT SELECT ON public.private_settlement_dispute_events TO tennis_research;
GRANT SELECT ON public.input_generation_revisions TO tennis_app;
GRANT EXECUTE ON FUNCTION public.lock_input_generation_revisions() TO tennis_app;
```

Do not grant `UPDATE`, `DELETE` or `TRUNCATE` on the counter or evidence
tables. `forward_*` remains owner-only until a separate delivery activation.

Verify:

```sql
SELECT to_regclass('public.prediction_feature_snapshots'),
       to_regclass('public.private_agent2_input_evidence'),
       to_regclass('public.private_settlement_dispute_events'),
       to_regclass('public.input_generation_revisions');
SELECT count(*) FROM input_generation_revisions; -- 21
SELECT count(*) FROM pg_trigger
 WHERE NOT tgisinternal AND tgname LIKE 'trg_%_input_generation'
   AND tgenabled <> 'D'; -- 21
SELECT prosecdef FROM pg_proc
 WHERE oid='public.lock_input_generation_revisions()'::regprocedure; -- true
```

### HALT across runner, dashboard and delivery boundaries

`load_publication_control_state` now reads
`TENNIS_PUBLICATION_RECOVERY_EPOCH` by default. Every caller that uses this
function — runner publication, dashboard current-offer routes, dashboard
containment, and the release gate — therefore treats a pre-recovery ENABLE as
obsolete. Set the same epoch on both customer-facing services:

```powershell
railway variable set TENNIS_PUBLICATION_RECOVERY_EPOCH=<ISO-8601 restore boundary> `
  --service tennis-live-runner --project c8eda2f4-0b73-43e3-a9e4-186e9e2b4190 `
  --environment production --skip-deploys
railway variable set TENNIS_PUBLICATION_RECOVERY_EPOCH=<ISO-8601 restore boundary> `
  --service tennis-dashboard --project c8eda2f4-0b73-43e3-a9e4-186e9e2b4190 `
  --environment production --skip-deploys
```

Also set on `tennis-live-runner` only after migrations and grants:

```text
TENNIS_REFERENCE_GUARD=revision
TENNIS_REFERENCE_RECOVERY_EPOCH=<independently witnessed restore epoch>
TENNIS_AGENT2_EVIDENCE_CAPTURE=1
TENNIS_AGENT2_EVIDENCE_REVISION=<40-character deployed SHA>
```

No publication enable is included. The dashboard and runner remain halted, and
a restored obsolete ENABLE cannot reopen current-offer routes.

### Post-migration acceptance

```powershell
python -m sports_edge_tennis.ops.publication_control status
python ops/validation/publication_halt_verification.py `
  --dsn "$env:PRODUCTION_READONLY_DSN" `
  --recovery-epoch "<ISO-8601 restore boundary>" --json
```

Required: latest action `HALT`, `enabled=0`, `obsolete_enable=false`, exit 0;
dashboard current-offer routes return the containment response; one runner
cycle acquires/releases the production lock without publishing.

### Rollback

Application rollback is by revision only: runner `27905a6`, dashboard
`3ca20c2`, validation runner `416eb90`. Keep `0023`–`0029`; they are additive
and the predecessor compatibility rehearsals already prove those revisions read
the `0029` schema without mutation. Re-run the HALT gate after rollback.

## 4. Final candidate

| Item | Value |
|---|---|
| Code revision | `bc14e92bdec98383e7e4faeb01b35b2778c5045e` |
| Wheel | `sports_edge_tennis-0.1.0-py3-none-any.whl` |
| Wheel bytes / sha256 | 1 341 226 / `4c4b20e2c9a3083044923c7ad0f1c1956b09c7495060a1ab4117f3f8afd32fda` |
| Full PostgreSQL suite | 3 586 passed, 39 skipped, 0 failed (650 s) |
| Integrated matrix | 10/10 scenarios, 297 tests, 0 failed |
| Migration acceptance | PG16 and PG18 `ok=true`, including the lock function and 21 active triggers |
| Recovery rehearsal | `ok=true`; actual `tennis_app` guard execution and counter-mutation denial |
| GitGuardian | Red: two historical CI-placeholder incidents in section 2; owner classification required |
| Production deployment | Not performed; HALT preserved |
