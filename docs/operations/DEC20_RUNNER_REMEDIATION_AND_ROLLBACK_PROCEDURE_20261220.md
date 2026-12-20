# December 20 runner incident — exact remediation and rollback procedure

**Approval status:** PREPARED — NOT EXECUTED. This procedure is **not authorization** to deploy, restart, issue supplier traffic, clear HALT or change production. Written authorization from Joel (operator/deployment owner) and Brian/product owner (supplier/account owner) is required for the production step. Preserve HALT before, during and after any action.

## 1. Candidate and rollback identifiers

- Candidate branch: `review/dec20-final-remediation-20261220`
- Candidate commit: `__CANDIDATE_COMMIT__`
- Candidate tree: `__CANDIDATE_TREE__`
- Rollback production revision: `ff810f04d725fe7c98ddf246c6e847ad29778d84`
- Production project ID: `c8eda2f4-0b73-43e3-a9e4-186e9e2b4190`
- Runner service: `tennis-live-runner` (`4bf96d81-43e4-4a25-b162-cf20d86ce63b`)
- Dashboard service: `tennis-dashboard` (not changed by this remediation)
- Production database: PostgreSQL 18.7, 69 public tables, HALT 1 / ENABLE 0, 610 published decisions, all forward evidence tables zero at `2026-12-20T13:20:45.918770Z`.

## 2. Preconditions (all must be recorded before any action)

1. **Written authorization** naming `tennis-live-runner`, exact commit `__CANDIDATE_COMMIT__`, exact tree `__CANDIDATE_TREE__`, production environment, no dashboard change, no migration, HALT stays active, rollback target `ff810f04d725fe7c98ddf246c6e847ad29778d84`, and named operator/window.
2. **Account/provider reconciliation without supplier traffic:** Brian/account holder checks API-Tennis account dashboard/contract/plan/entitlement state using the provider's account UI or support channel (no API call) and records whether the account is active, entitled to `get_fixtures` and within quota. If any provider call is desired, obtain separate written supplier-traffic authorization with a request ceiling; do not issue a call as part of this procedure unless explicitly authorized.
3. **Exact candidate verification:** clean checkout at `review/dec20-final-remediation-20261220`, `git rev-parse HEAD == __CANDIDATE_COMMIT__`, `git rev-parse HEAD^{tree} == __CANDIDATE_TREE__`; exact-candidate CI run success; artifact `SOURCE_SHA.txt`/`SOURCE_TREE.txt` match; candidate wheel SHA-256 matches `SHA256SUMS.txt`; no uncommitted changes.
4. **Read-only baseline:** on production PostgreSQL in an explicit read-only transaction (`conn.read_only=True`, `REPEATABLE READ`, `SHOW transaction_read_only` = `on`): `publication_control_events` latest action `HALT`, counts HALT=1/ENABLE=0; `decisions` published count 610; forward tables all zero; `prediction_runs` latest completed 3588; `pg_tables` count 69. Save sanitized receipt (no DSN/credentials).
5. **Deployment inventory:** record current `railway deployment list --service tennis-live-runner --project ... --environment production --json` and `railway status --json --project ... --environment production`; confirm latest commit `ff810f04` and cron/startCommand unchanged. Preserve logs for the latest failed run.
6. **Rollback readiness:** confirm operator can execute the rollback command below and has an emergency contact; no migration will be applied and no schema rollback is required.

## 3. Expected impact of the isolated diagnostic candidate

The candidate changes only the secret-safe failure-category classifier for API-Tennis responses and adds regression tests/docs; it does not relax envelope validation, change `production_batch`, alter DB schema, change publication/HALT behavior, add provider retries/calls, alter pricing or Manager/A2/A3 policies, or touch the dashboard. On the next hourly cron run:

- If API-Tennis still returns the malformed envelope, the run will still fail closed with exit 2 and **no fixtures/predictions/publication** will be fabricated; the log may now classify a list-wrapped account/auth/quota/plan error category when present.
- If API-Tennis has restored a valid `success==1` envelope, normal fixture/odds/forecast processing may resume on the next cron cycle; publication remains governed by HALT and the existing controls. No HALT release is part of this change.
- No dashboard deployment is part of this procedure.

## 4. Exact authorized deployment commands

Run **only after all preconditions are recorded**. Do not use `railway up` if the service is configured to auto-deploy a branch unless the source-lineage check below is accepted; `railway redeploy --commit` deploys the pushed commit once without pinning environment config. From a clean checkout of the exact candidate commit, with the operator's existing Railway login (never paste tokens):

```powershell
# 1. Verify local exact candidate
git fetch origin review/dec20-final-remediation-20261220
git checkout --detach __CANDIDATE_COMMIT__
git rev-parse HEAD
git rev-parse HEAD^{tree}

# 2. Capture pre-deploy production/service state (read-only)
railway status --json --project c8eda2f4-0b73-43e3-a9e4-186e9e2b4190 --environment production | Out-File pre_status.json -Encoding utf8
railway deployment list --service tennis-live-runner --project c8eda2f4-0b73-43e3-a9e4-186e9e2b4190 --environment production --limit 5 --json | Out-File pre_runner_deployments.json -Encoding utf8

# 3. Deploy ONLY tennis-live-runner exact candidate commit (do not deploy dashboard)
railway redeploy --project c8eda2f4-0b73-43e3-a9e4-186e9e2b4190 --environment production --service tennis-live-runner --commit __CANDIDATE_COMMIT__ --yes --json | Out-File deploy_result.json -Encoding utf8
```

If Railway rejects `--commit` because the commit is not accessible from the connected repository, stop and obtain operator authority to configure the exact candidate source/commit; do not substitute an unrelated image or branch. A source update that changes future cron deployments must be separately authorized and verified.

## 5. Post-deployment safety checks

Immediately and after the next two hourly cron runs:

1. Confirm deployment metadata commit is `__CANDIDATE_COMMIT__` and service config still shows cron `0 * * * *`, start command unchanged, no migration applied.
2. Read runtime/deployment logs: confirm startup, DB connect, `SCHEMA_PREFLIGHT publication_control=HALT`, lock acquire/release. If provider still returns the malformed envelope, confirm exit 2 fail-closed; if provider is restored, confirm fixtures/forecast only under HALT and zero new publications unless separately authorized.
3. Read-only DB verification: HALT latest action HALT, ENABLE count 0, published decisions still 610 (no new publication), forward tables still 0, no schema changes; verify latest prediction run behavior and record any new run.
4. Confirm dashboard remains on `ff810f04` healthy and unchanged.
5. If the next cron deployment reverts to a different commit/branch, treat as source-configuration mismatch, stop, do not claim remediation, and execute rollback/obtain written source-control authorization.

## 6. Stop conditions and rollback

Stop and roll back immediately on any of: deployment commit/tree mismatch; HALT/ENABLE or published-decision count change; unexpected migration/schema change; dashboard impact; new publication; provider traffic/spend beyond authorization; runtime error other than the known fail-closed provider envelope; or operator uncertainty.

Exact rollback command (runner only, exact known production revision):

```powershell
railway redeploy --project c8eda2f4-0b73-43e3-a9e4-186e9e2b4190 --environment production --service tennis-live-runner --commit ff810f04d725fe7c98ddf246c6e847ad29778d84 --yes --json | Out-File rollback_result.json -Encoding utf8
```

After rollback, verify runner deployment commit `ff810f04`, HALT 1 / ENABLE 0, 610 published decisions, forward tables 0, 69 tables, unchanged dashboard, and preserve logs. No database migration or data rollback is expected because the candidate has no schema change. If any unexpected database change is found, stop and follow the separately authorized C72 rollback procedure; do not attempt ad hoc repair.

## 7. Remaining external decision

Until Brian/account holder confirms the API-Tennis account/provider state and Joel/Brian authorize the exact deployment, production remains on `ff810f04` under HALT and the hourly runner is expected to continue failing closed with exit 2. No production remediation has been executed by this package.
