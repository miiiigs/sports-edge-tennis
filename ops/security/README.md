# Isolated Security Tooling

These tools are for disposable lab databases only. They never read provider
secrets and never print DSNs or passwords.

## Provision roles

```text
TENNIS_OWNER_DSN=postgresql://admin:***@host:5432/db \
TENNIS_TARGET_DB=db \
TENNIS_OWNER_PASSWORD=*** TENNIS_APP_PASSWORD=*** \
TENNIS_RESEARCH_PASSWORD=*** TENNIS_DASHBOARD_PASSWORD=*** \
python ops/security/provision_isolated_roles.py
```

The migration owner and the security administrator are separate credentials in
production. Re-run provisioning after a migration adds tables; write grants are
never defaulted and require review of
`src/sports_edge_tennis/ops/security_roles.py`.

## Backup/restore rehearsal

```text
TEST_POSTGRES_DSN=postgresql://admin:***@host:5432/admin_db \
python ops/security/backup_restore_rehearsal.py --container <postgres-container>
```

Creates `tennis_backup_src`/`tennis_backup_dst`, seeds synthetic data, dumps,
restores and verifies 13 properties. Use `--json-out` for evidence and `--keep`
to retain the databases. Host `pg_dump`/`pg_restore` are used when
`--container` is omitted.

## Acceptance tests

```text
TEST_POSTGRES_DSN=postgresql://admin:***@host:5432/admin_db \
python -m pytest tests/test_security_acceptance_postgres.py -q
```

Set `TENNIS_MIGRATION_MANIFEST` to the PR456 0001-0022 manifest to run against
the exact runner-compatible schema; the default is the current repository
manifest.
