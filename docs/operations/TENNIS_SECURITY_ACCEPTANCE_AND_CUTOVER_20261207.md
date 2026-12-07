# Runner-only security integration and acceptance — 2026-12-07

Status: **isolated PostgreSQL 18 acceptance complete**

Verified candidate: `95691d1d1ebae66cee515d874287caa3eb661428` (CI run `47837938114`)
The commit containing this documentation may be a documentation-only follow-up.
Base candidate / central HALT correction: `bfcd8cb3d27c57811470e9d2fd862d4392b1e698`
Base review head: `282e4aa4ab58ec60ab163ea1b16d8306d4774dfa`
Dashboard rollback floor: `3ca20c2f853c1d8c4f42b932cdb6efb0484b33c0`

This candidate is runner-only. Migrations 0023/0024 and the integration branch
were not merged. The local implementation was compared against existing PR456
code before integration; only role provisioning, backup/restore tooling,
acceptance tests and sanitized evidence were added. Existing PR456 shadow-schema
guards, verify-only schema preflight, checkpoint DDL removal, terminal-health
handling and automatic-HALT behaviour were kept as committed centrally.

Isolation: a standalone PostgreSQL **18.1** cluster on `127.0.0.1:55458`,
initialised only for this rehearsal. No production DSN, provider call,
deployment, worker start, role creation in production, credential rotation,
migration, backup or HALT change was performed.

## 1. Role model and database privileges

| Role | Login | Ownership / DDL | Read | Write | Session policy |
| --- | --- | --- | --- | --- | --- |
| `tennis_owner` | migration only | owns database, `public` schema and objects | all | all (owner) | never used by runtime |
| `tennis_app` | dedicated | none | `SELECT` on all public tables | appendable tables; `UPDATE` only on lifecycle/state; `DELETE` only on `live_model_state_checkpoints`; column-level HALT only | read-write, 60 s statement timeout |
| `tennis_research` | dedicated | none | 27 authorized prediction/history/stat tables, including the A2 and PR444 census read paths | none | `default_transaction_read_only=on`, 30 s timeout |
| `tennis_dashboard` | dedicated | none | 26 presentation/read-model tables | none | read-only, 15 s timeout |

The runtime cannot insert the operator-only `actor` column. Automatic HALT uses
the central `halt_publication` helper, which omits `actor` when none is supplied.
`ENABLE` always requires `actor`; direct SQL with an actor is denied by the
column grant, and direct SQL without an actor fails the database checks.

Verified denials: DDL (`CREATE TABLE`, `CREATE SCHEMA`, `ALTER`, `DROP`,
`TRUNCATE`), administration (`CREATE ROLE`, `CREATE DATABASE`, `SET ROLE`),
immutable-history `DELETE`/`UPDATE`, publication-control `DELETE`, operator
`ENABLE`, operator HALT impersonation with an actor, and direct bypass attempts.
No `DELETE` is granted on predictions, decisions, settlements, observations,
odds, ledger or identity history.

Commands (secrets redacted):

```text
TENNIS_OWNER_DSN=postgresql://admin:***@host:5432/db \
TENNIS_TARGET_DB=db \
python ops/security/provision_isolated_roles.py
```

## 2. PostgreSQL 18 acceptance

Executed against the exact PR456 0001–0022 manifest:

| Check | Result |
| --- | --- |
| Security/runner acceptance | **3 passed, 0 failed** (8.95 s) |
| Role denial assertions | **22/22** |
| Exact restricted preflight | `sentinels_ready=true`, `runtime_role_restricted=true`, `reference_data_ready=true`, `halt_window_ready=true` |
| Real `halt_publication` under app login | HALT persisted; no actor column required |
| `enable_publication` under app login | denied |
| Operator HALT impersonation (`actor` supplied) | denied |
| Direct SQL `ENABLE` with actor | denied |
| Direct SQL `OPERATOR` HALT/ENABLE without actor | check violation |
| PR444 census read path under research login | readable; every queried table resolves |
| Full suite | **2,450 passed, 0 failed, 0 skipped** (1,155.32 s) |

The research role satisfies the PR444 roadmap requirement for a scoped read-only
role on the selected schema with a statement timeout and no write/migration
capability. It reads the census tables `match_versions`, `matches`,
`tournament_editions`, `odds_snapshots`, `raw_odds_observations`,
`match_source_ids`, `tournament_source_ids`, `predictions` and
`prediction_runs`.

## 3. Backup and restore acceptance (PostgreSQL 18)

Synthetic data only. Procedure: create disposable source/restore databases,
apply 0001–0022, provision checkpoint/roles, seed, `pg_dump -Fc`, `pg_restore`,
then compare and re-test.

| Property | Result |
| --- | --- |
| Tables / rows | 43 / 33 |
| Checks | **13/13 passed** |
| Dump size | 289,026 bytes |
| Dump SHA-256 | `e7b3ad32be3ab814aa8b6a677ff6d9f9b91849c6176d25d7f6e5b1333a42ff75` |
| Dump / restore time | 0.371 s / 0.984 s |
| Schema, constraints, triggers, indexes, functions | equal |
| Row counts, checkpoint payloads | equal |
| HALT continuity | one HALT, zero ENABLE, exact timestamp preserved |
| Immutable tables | enforcement preserved |
| Restricted preflight after restore | ready |
| App select / research read / dashboard read | allowed |
| Identity-history table | absent in 0001–0022; immutability probe marked ABSENT |

The rehearsal is evidence of the procedure, not authorization for a production
backup. Production recovery requires a separately authorized encrypted dump,
off-host checksum, isolated restore and the same 13 checks.

## 4. Automatic HALT and publication safety

Central commit `bfcd8cb` is preserved without modification. Under the restricted
app login:

* `halt_publication(source="SYSTEM")` inserts a HALT row without naming `actor`.
* `enable_publication(...)` is denied because the role cannot write `actor`.
* `halt_publication(source="OPERATOR", actor=...)` is denied for the same reason.
* Direct `INSERT` of `ENABLE` or operator HALT with an actor is denied.
* Direct operator events without an actor fail the database constraints.
* `UPDATE`/`DELETE` on publication control remain denied.
* Preflight reports one HALT, zero ENABLE and zero publications after HALT.

## 5. Service and credential inventory

Metadata only; no variable values were retrieved. Actual unique Railway service
instances: **26**.

Reconciliation of the previously reported counts:

* **21 listed names** = 20 repository application services plus
  `tennis-identity-backfill-executor`.
* **19 database-bound consumers** = those 21 minus `tennis-sportradar-probe-once`
  (HTTP-only) and `tennis-replay-v2-final` (completed artifact server).
* **9 consumers have an active/direct DB path**; **10 are retired stubs or never
  deployed** but remain credential-bound.
* The 5 outside the 21 are two Postgres services and three Postgres utility jobs.

State: `tennis-dashboard` is the active resident service; `tennis-live-runner`
is a cron worker but CRASHED/stopped at `ad65894`; `tennis-validation-runner` is
the scheduled validation worker. Retired one-shots must be unbound/deleted, not
restarted.

Cutover sequence: preserve HALT → do not wake retired services → authorized
backup and isolated restore verification → provision roles/checkpoint as owner
→ rotate research/dashboard → validation → dashboard → live-runner last →
retire old credential. Rollback is a per-service DSN revert; never ENABLE and
never restore potentially exposed credentials. Dashboard rollback must be
`3ca20c2` or later.

## 6. Remaining production-only dependencies

1. Written authorization for production backup, encryption, off-host custody
   and production restore.
2. Production role creation/ownership transfer and credential rotation.
3. Owner provisioning and verification of the derived checkpoint table in
   production (not in the migration manifest).
4. Decision to pre-provision the shadow-strategy tables or accept the
   verify-only runner deferring that lane.
5. Deliberate unbinding/deletion of the 10 retired/never-deployed services.
6. Preflight’s `startup_ddl_free_verified` and
   `full_schema_equivalence_verified` remain `false` by design; the zero-DDL trace
   covers exercised runner paths, not every future code path.
