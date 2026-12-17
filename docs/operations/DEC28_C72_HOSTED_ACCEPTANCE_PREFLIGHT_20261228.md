# December 28 C72 hosted acceptance preparation

Schema `DEC28_C72_HOSTED_ACCEPTANCE_PREPARED_V1`. Status `PREPARED_NOT_EXECUTED_SYNTHETIC_VALIDATOR_CONTROL_ONLY`.
Candidate `833959383e3fc3df86c1ed590a089888a1791153` tree `b7f303300b96628d38c4bd553a8ba34f6d2451db`.

## Preflight validator results

- Prepared template ready: `False`
- Template blockers: `['BACKUP_DUMP_NOT_VERIFIED', 'CANDIDATE_WHEEL_NOT_VERIFIED', 'FRESH_PRODUCTION_READBACK_REQUIRED', 'INDEPENDENT_CUSTODY_GATE_FAILED:produced_by_non_deploying_party', 'INDEPENDENT_CUSTODY_GATE_FAILED:restored_by_second_party', 'INDEPENDENT_CUSTODY_GATE_FAILED:separate_key_custodian', 'INDEPENDENT_CUSTODY_SIGNED_RECEIPT_REQUIRED', 'ISOLATED_RESTORE_NOT_VERIFIED', 'MIGRATION_PLAN_GATE_FAILED:checksums_verified', 'MIGRATION_PLAN_GATE_FAILED:manifest_matches_candidate', 'MIGRATION_PLAN_GATE_FAILED:runtime_only_objects_preserved', 'MISSING_AUTHORIZATION_FIELD:named_operator', 'MISSING_AUTHORIZATION_FIELD:window_end_utc', 'MISSING_AUTHORIZATION_FIELD:window_start_utc', 'MISSING_AUTHORIZATION_FIELD:written_approval_reference', 'MISSING_DASHBOARD_DEPLOYMENT_ID', 'MISSING_OPERATOR_APPROVAL_REFERENCE', 'MISSING_RUNNER_DEPLOYMENT_ID', 'PRODUCTION_HALT_BASELINE_NOT_VERIFIED', 'PUBLISHED_DECISION_BASELINE_REQUIRED', 'REQUIRED_SERVICES_NOT_NAMED', 'RESTORED_HALT_STATE_MISMATCH', 'RESTORED_PUBLISHED_COUNT_REQUIRED', 'RESTORED_SCHEMA_SEQUENCES_NOT_EQUAL', 'SEQUENCING_GATE_FAILED:candidate_artifact_verified', 'SEQUENCING_GATE_FAILED:credential_isolation_verified', 'SEQUENCING_GATE_FAILED:dashboard_health_check_planned', 'SEQUENCING_GATE_FAILED:no_inflight_worker', 'SEQUENCING_GATE_FAILED:rollback_artifact_verified', 'SEQUENCING_GATE_FAILED:runner_schedule_paused', 'UNEXPECTED_MIGRATION_PLAN']`
- Synthetic validator control ready: `True`
- Production mutation performed: `False`
- Execution authorized by this document: `False`

## Exact procedure

### 1. read_only_baseline

- Command: railway status --json; railway deployment list --json (selected metadata); read-only psql transaction: HALT/ENABLE counts, published count, public table count, migration versions, runner/dashboard deployment IDs
- Expected: production revision ff810f04, HALT 1 ENABLE 0, 610 published unchanged, fresh timestamp, no in-flight worker

### 2. artifact_and_backup_verification

- Command: Download candidate wheel artifact; sha256sum -c SHA256SUMS.txt; verify independent backup dump digest, separate key custodian, second-party isolated PostgreSQL 18 restore of 69 tables / 48 sequences / HALT / 610 published
- Expected: wheel digest matches candidate manifest; independent signed restore receipt present; otherwise STOP

### 3. pause_schedule

- Command: In authorized window, pause runner cron/schedule and confirm no in-flight provider or publication worker; do not rotate credentials and do not activate any policy
- Expected: runner schedule paused; dashboard remains reachable for health checks

### 4. owner_managed_migrations

- Command: For each exact committed migration in order 0030, 0031, 0032: psql -X -v ON_ERROR_STOP=1 with owner-managed restricted connection, lock/statement timeouts, each file in its own transaction; verify postconditions and preserve runtime-only objects
- Expected: expected tables/column appear, preexisting policy rows remain false, no v3-two-sided activation, no runtime DDL

### 5. deploy_candidate_and_start

- Command: Deploy verified immutable candidate artifact/image to tennis-live-runner and tennis-dashboard in authorized window; preserve start entrypoints, health route, cron schedule, region and credentials
- Expected: deployment IDs/digests recorded; no startup reinstall replacing verified artifact

### 6. post_release_acceptance

- Command: Check dashboard /healthz, read production HALT 1 / ENABLE 0 and unchanged published count, verify zero post-HALT publications, run representative cycle only with supplier transport disabled or separately authorized, verify runner log cycle completion
- Expected: health 200; HALT preserved; no post-HALT publication; migration and runtime sentinels ready; evidence hashes recorded

### 7. rollback_on_criteria

- Command: If any rollback criterion triggers: pause schedule, redeploy rollback image ff810f04, leave additive schema in place, verify HALT/published count, record incident and evidence
- Expected: service restored on ff810f04; HALT 1 ENABLE 0; published count unchanged; additive schema intact

## Rollback criteria

- health check failure
- HALT or published-count mismatch
- migration postcondition or schema equivalence mismatch
- runner/dashboard revision or artifact mismatch
- any post-HALT publication

## Expected post-release evidence

- fresh deployment IDs and image digests for both services
- candidate wheel SHA-256 verification record
- migration version/postcondition log for 0030-0032
- independent backup restore receipt digest
- dashboard /healthz response
- HALT 1 / ENABLE 0 readback and published count before/after
- zero post-HALT publication query result
- runner cycle completion or transport-disabled rehearsal result
- rollback readiness confirmation for ff810f04

## Boundaries

{'no_production_connection': True, 'no_deployment': True, 'no_migration': True, 'no_restart': True, 'no_credential_change': True, 'no_policy_activation': True}
