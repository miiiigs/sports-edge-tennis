# Final release submission — 2026-12-11

**Status: LOCAL RELEASE CANDIDATE READY FOR NON-DEPLOYING SUBMISSION.

No branch has been pushed. No pull request has been opened. No Railway service
has been deployed or reconfigured. No production migration, credential change,
publication enable or provider request has been performed. HALT is preserved.**

This document is the submission package for the December 2, December 7–9 and
December 10 engineering deliverables. It records the release-specific checks
requested for remote and production acceptance and the exact operator commands
that still require separate authorization.

## 1. Verified local state

| Item | Value |
|---|---|
| Worktree | `C:\dev\sports-edge-tennis-rc-dec11` |
| Branch | `release/dec11-integrated-candidate` |
| Code revision | `95b8bb8ddc97ce248275797318db47ab7bef4fb1` |
| Evidence revision | `docs-only commit on top of the code revision` (docs-only over the code revision) |
| Wheel | `sports_edge_tennis-0.1.0-py3-none-any.whl` |
| Wheel bytes / sha256 | `1 340 441` / `c704783e3ef4c5ca49df2658d793af93c4a41ac428014a074f1a3d62ebabace1` |
| Migration head | `0029_input_generation_revisions` |
| Full PostgreSQL suite | `3 581 passed, 39 skipped, 0 failed (1 043 s)` |
| Integrated matrix | 10/10 scenarios, 297 tests, 0 failed |
| Working tree | clean after the evidence commit |

## 2. Release-specific checks

### 2.1 Recovery from obsolete ENABLE authorization — PASS

Publication is fail-closed and now recovery-aware. `load_publication_control_state`
accepts an externally witnessed `recovery_epoch`; an `ENABLE` recorded before
that epoch is obsolete and cannot authorize publication. With no control event
publication is also blocked.

Runtime wiring:

```text
TENNIS_PUBLICATION_RECOVERY_EPOCH=<ISO-8601 restore boundary, explicit timezone>
```

`publish_new_bet_decision` reads the value and fails closed if it is malformed.
`ops/validation/publication_halt_verification.py --recovery-epoch ... --json`
reports `obsolete_enable=true` and exits non-zero.

Acceptance:

- `tests/test_publication_control.py::test_obsolete_enable_before_recovery_epoch_is_not_authorization`
- `tests/test_publication_halt_verification.py::test_obsolete_enable_before_recovery_epoch_fails_the_gate`
- The obsolete ENABLE is followed by a new HALT and then a new post-recovery
  ENABLE before publication is allowed.

### 2.2 Continuous fixture-to-settlement trace — PASS

One connected PostgreSQL trace now runs fixture → prediction run → three agent
predictions → Manager consensus → market pricing → publication → official result
→ settlement, and proves idempotent re-settlement.

Acceptance:
`tests/test_final_bet_publication.py::test_continuous_fixture_prediction_pricing_publication_settlement_trace`

The trace asserts the settlement is `WON`, is bound to the exact result
observation, the decision, the prediction run and all three prediction rows, and
that a second settlement cycle inserts nothing.

### 2.3 Deployed runner `27905a6` rollback compatibility — PASS

Evidence: `docs/operations/evidence/release_candidate_20261211/deployed-runner-27905a6-compat.json`

The actual deployed runner revision
`27905a6721aa5dcf634d74230eb70e83de3c9a61` was loaded from a separate worktree
against a disposable database migrated to `0029`. It imported its real modules,
read the canonical columns, observed the existing HALT and left schema and row
counts unchanged. The database was not downgraded.

### 2.4 Deployed dashboard `3ca20c2` compatibility — PASS

Evidence: `docs/operations/evidence/release_candidate_20261211/deployed-dashboard-3ca20c2-compat.json`

The actual deployed dashboard revision
`3ca20c2f853c1d8c4f42b932cdb6efb0484b33c0` imported its real application module
against the `0029` schema, read the canonical tables, observed HALT and left
schema and row counts unchanged.

### 2.5 Production schema and runtime permissions for `0027`–`0029` — PASS

Evidence:
`docs/operations/evidence/release_candidate_20261211/recovery-rehearsal-pg18.json`
and
`tests/test_security_acceptance_postgres.py::test_private_evidence_and_generation_control_permissions`

Verified on a freshly migrated disposable PostgreSQL 18 database with the real
role plan:

| Check | Result |
|---|---|
| `private_agent2_input_evidence` exists, one row per prediction, write-once | PASS |
| `private_settlement_dispute_events` exists, append-only, bounded statuses | PASS |
| `input_generation_revisions` has exactly 21 registered relations | PASS |
| 21 statement triggers cover INSERT/UPDATE/DELETE/TRUNCATE | PASS |
| `bump_input_generation_revision` is `SECURITY DEFINER` and owned by the owner | PASS |
| `tennis_app` may INSERT evidence/disputes and SELECT the counters | PASS |
| `tennis_app` may not INSERT/UPDATE/DELETE/TRUNCATE the counter table | PASS |
| `tennis_research` may SELECT evidence/disputes but not INSERT | PASS |
| `tennis_dashboard` has no evidence-table SELECT grant | PASS (least privilege) |

Minimal production grants (run as the owner, after `0027`–`0029`):

```sql
GRANT SELECT, INSERT ON public.private_agent2_input_evidence TO tennis_app;
GRANT SELECT, INSERT ON public.private_settlement_dispute_events TO tennis_app;
GRANT SELECT ON public.input_generation_revisions TO tennis_app;
GRANT SELECT ON public.private_agent2_input_evidence TO tennis_research;
GRANT SELECT ON public.private_settlement_dispute_events TO tennis_research;
```

No UPDATE or DELETE grant is added. The append-only triggers remain the final
enforcement if a grant is ever widened by mistake.

### 2.6 Safe activation of generation and evidence-retention controls — PASS

Activation is explicit and fail-closed. The default remains the existing content
guard with no recovery epoch, so a deployment that has not applied `0027`–`0029`
is unchanged.

Runner variables, set only after the migrations and grants are verified:

```text
TENNIS_REFERENCE_GUARD=revision
TENNIS_REFERENCE_RECOVERY_EPOCH=<independently witnessed restore epoch>
TENNIS_AGENT2_EVIDENCE_CAPTURE=1
TENNIS_AGENT2_EVIDENCE_REVISION=<40-character deployed code SHA>
TENNIS_PUBLICATION_RECOVERY_EPOCH=<ISO-8601 restore boundary>
```

Fail-closed checks in `live/orchestrator.py`:

- `revision` guard requires a non-empty recovery epoch and migration `0029`;
- evidence capture requires the same epoch, a full 40-character revision and
  migration `0027`;
- a partial configuration is rejected rather than silently downgraded;
- setting an evidence revision without the capture flag is rejected.

Acceptance: `tests/test_reference_activation.py` (7 tests), plus the existing
private evidence replay and full-slate runner suites.

## 3. GitHub Actions trigger audit

| Workflow | Push trigger | Pull-request trigger | Release branch effect |
|---|---|---|---|
| `PostgreSQL Foundation` | `main`, `feat/tennis-data-foundation` only | all pull requests | No push run on `release/dec11-integrated-candidate`; CI runs when the draft PR is opened. |
| `Integrated PostgreSQL and Chromium review` | none | path-filtered pull requests, including `src/sports_edge_tennis/live/**`, `publication.py`, `market/**`, dashboard, and the integrated tests | Runs on the draft PR. |
| `Tennis A3 A4 Guide Research` | none | path-filtered pull requests + manual dispatch | No automatic run for this branch push. |
| `Tennis V2 Research` | none | path-filtered pull requests + manual dispatch | No automatic run for this branch push. |

Conclusion: pushing the dedicated release branch does **not** trigger CI or a
deployment. CI starts only when the draft pull request is opened.

## 4. Railway binding audit

Production project `sports-edge-tennis`, environment `production`, repo
`miiiigs/sports-edge-tennis`. The relevant services and their currently
deployed branches/commits are:

| Service | Watched branch / deployed commit | Deploy trigger |
|---|---|---|
| `tennis-live-runner` | `review/dec06-integrated-runner-acceptance` / `27905a6721aa5dcf634d74230eb70e83de3c9a61` | hourly cron `0 * * * *` |
| `tennis-validation-runner` | `review/dec06-integrated-runner-acceptance` / `416eb90c1eb59b98837604f2b6f6bcc540b6dbea` | daily cron `10 8 * * *` |
| `tennis-dashboard` | `review/dec02-dashboard-halt-gate-20261202` / `3ca20c2f853c1d8c4f42b932cdb6efb0484b33c0` | service deploy |
| `tennis-replay-v2-final` | `ops/current-system-replay-v2-final-20260926` / `e1cb79b107081c70cedc3437db3cd447a94063cf` | service deploy |
| `tennis-replay-once` | `ops/p2a-official-replay-870870c` / `98a6820c157812430835080d624eb439ed84668b` | manual/one-off |
| `Postgres-Sdqz` | managed database | none |
| `Postgres` | secondary database, no application dependents found | none |

**No service watches `release/dec11-integrated-candidate`.** Pushing the branch
creates no Railway deployment trigger. Railway source is repo-wide, but each
service deploys only its configured watched branch; the production runner and
dashboard remain on their recorded predecessor branches until an authorized
operator changes them.

PostgreSQL PITR is currently **disabled** (`enabled=false`, `bucketWired=false`)
on `Postgres-Sdqz`; the backup step below must therefore be an explicit logical
dump or a separately authorized PITR enablement.

## 5. Non-deploying submission — commands awaiting authorization

These are the exact commands prepared for the non-deploying submission. They
must not be run until the authorization below is granted.

```powershell
cd C:\dev\sports-edge-tennis-rc-dec11

# Re-verify the local candidate before push
git status --short
git rev-parse HEAD
git rev-parse 'HEAD^{tree}'
python -c "import hashlib,pathlib; p=pathlib.Path('dist/sports_edge_tennis-0.1.0-py3-none-any.whl'); b=p.read_bytes(); print(len(b), hashlib.sha256(b).hexdigest())"

# Non-deploying branch push
git push -u origin release/dec11-integrated-candidate

# Draft PR only; do not mark ready, merge, or auto-deploy
gh pr create --draft --base main `
  --head release/dec11-integrated-candidate `
  --title "December 11 integrated release candidate" `
  --body-file docs/operations/RELEASE_CANDIDATE_20261211.md
```

Expected effects: one remote branch and one draft PR; no Railway deployment; CI
starts only because the PR exists. The PR must remain draft until independent
verification and separate production authorization.

## 6. Production migration, backup and rollback — commands awaiting separate authorization

### 6.1 Backup and restore rehearsal

PITR is disabled, so take an explicit backup before any migration:

```powershell
# Operator workstation with PostgreSQL client tools, or a Railway one-off service.
# Do not print the DSN.
pg_dump -Fc --no-owner --no-acl `
  --dbname "$env:PRODUCTION_OWNER_DSN" `
  --file "tennis-prod-pre0027-{{TIMESTAMP}}.dump"
```

Record the dump SHA256, byte size and storage location. Restore it to an
isolated disposable database and run `ops/security/backup_restore_rehearsal.py`
or the equivalent verified restore before touching production. An isolated
restore is not authority to repoint production.

### 6.2 Apply `0027`–`0029` as the owner

```powershell
# Operator psql session against Postgres-Sdqz (owner role), ON_ERROR_STOP on.
\set ON_ERROR_STOP on
\i db/migrations/0027_private_agent2_input_evidence.up.sql
\i db/migrations/0028_private_settlement_dispute_events.up.sql
\i db/migrations/0029_input_generation_revisions.up.sql
```

Then apply the minimal grants from §2.5.

Verify:

```sql
SELECT to_regclass('public.private_agent2_input_evidence'),
       to_regclass('public.private_settlement_dispute_events'),
       to_regclass('public.input_generation_revisions');
SELECT count(*) FROM input_generation_revisions;                 -- 21
SELECT count(*) FROM pg_trigger
 WHERE NOT tgisinternal AND tgname LIKE 'trg_%_input_generation'; -- 21
```

### 6.3 Runtime activation

Set variables on `tennis-live-runner` with deploys suppressed, then redeploy the
authorized revision:

```powershell
railway variable set TENNIS_REFERENCE_GUARD=revision `
  --service tennis-live-runner --environment production --skip-deploys
railway variable set TENNIS_REFERENCE_RECOVERY_EPOCH=<epoch> `
  --service tennis-live-runner --environment production --skip-deploys
railway variable set TENNIS_AGENT2_EVIDENCE_CAPTURE=1 `
  --service tennis-live-runner --environment production --skip-deploys
railway variable set TENNIS_AGENT2_EVIDENCE_REVISION=<40-char sha> `
  --service tennis-live-runner --environment production --skip-deploys
railway variable set TENNIS_PUBLICATION_RECOVERY_EPOCH=<ISO-8601> `
  --service tennis-live-runner --environment production --skip-deploys
```

Do not enable publication. The latest control action must remain HALT.

### 6.4 Post-deployment acceptance

```powershell
python -m sports_edge_tennis.ops.publication_control status
python ops/validation/publication_halt_verification.py `
  --dsn "$env:PRODUCTION_READONLY_DSN" `
  --recovery-epoch "<ISO-8601 restore boundary>" --json
```

Required results: latest action `HALT`, `enabled=0`, `obsolete_enable=false`,
exit code 0. Then verify one scheduled `tennis-live-runner` cycle acquires and
releases the production lock without an implementation failure. Do not widen
scope to publication, model promotion or provider traffic.

### 6.5 Rollback

Application rollback is by revision, not database downgrade:

1. Redeploy the recorded predecessor (`tennis-live-runner` `27905a6`,
   dashboard `3ca20c2`, validation runner `416eb90`) if required.
2. Keep `0027`–`0029` in place; they are additive. Do **not** run the down
   scripts on production without an explicit archive decision.
3. Re-run the HALT gate after rollback.
4. The compatibility rehearsals in §2.3 and §2.4 already prove the predecessor
   revisions read the `0029` schema without mutation.

## 7. Operator-only items

- Push and draft PR creation (authorization requested).
- Production backup, migration, grant, variable and deploy window.
- Credential rotation and `tennis_research` provisioning, if required before
  restricted reconciliation.
- Independent archive receipt and supplier allowance/sender confirmations for
  the December 2 external gate.

## 8. Authorization requested

1. **Non-deploying submission:** authorize `git push` of
   `release/dec11-integrated-candidate` and creation of the draft PR. No Railway
   deployment or production mutation is included.
2. **Production window:** authorize the backup, `0027`–`0029` migration, minimal
   grants, runtime variable activation and controlled deploy under HALT.
3. **External evidence:** authorize the independent archive recipient, supplier
   allowance confirmations and company sender correspondence.

Until each authorization is explicit, the local candidate remains the only
artifact and HALT remains in force.
