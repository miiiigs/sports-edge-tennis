# Hosted release procedure — December 16 exact accepted candidate

**Prepared; production change NOT authorized or executed.** This procedure on
`review/dec16-release-boundary-reconciliation` supersedes the obsolete
`aef96bce` / 0031 target in the previous edition. It does not change the
accepted application revision or PR #459. Do not merge, repoint Railway source
branches, run migrations, activate policy, advance studies, or invoke supplier
transport on the strength of this procedure alone.

## 1. Frozen release and rollback artifacts (new CI evidence)

[Review run 49793122372](https://github.com/miiiigs/sports-edge-tennis/actions/runs/49793122372):
both isolated source-build lanes SUCCESS, Python 3.13.18. Exact clean checkouts,
wheel ZIP integrity, all six required dashboard assets, shared frozen runtime
dependency pins, pip check, and runner import all passed. No runner main,
production connection, provider invocation or deployment.

| | Candidate | Rollback source |
|---|---|---|
| Git SHA | `41ab593688671f4dab11b149f85a6a98631f24b8` | `ff810f04d725fe7c98ddf246c6e847ad29778d84` |
| Git tree | `a7704c74221dca6f69b2397174492144595e7c1c` | `54ce8b9b07f271417eac4511537c23a65cc60df8` |
| Wheel bytes | 1427118 | 1342642 |
| Wheel SHA-256 | `104ee7b957c95c896af2f4d419cef955cf7032756f81ef4c190ab0a8017456e4` | `4dc7fd427cb2117152667fe9a4c7b7d31457f4e36ce02e1cafaa3f356dbf5a67` |
| Artifact ZIP SHA-256 | `50499c28bd7bc309f07b2374c17432757e9c355de5d2b367ba249b4190a2092a` | `4f9da4830c486652690fe7104eba10db42dc096051e56d4872506b2442faf44c` |
| Artifact | [candidate 16997360997](https://github.com/miiiigs/sports-edge-tennis/actions/runs/49793122372/artifacts/16997360997) | [rollback 16996294677](https://github.com/miiiigs/sports-edge-tennis/actions/runs/49793122372/artifacts/16996294677) |

Both wheel filenames are `sports_edge_tennis-0.1.0-py3-none-any.whl`; keep
their archives/directories separate. Artifacts expire 2027-01-15 UTC: retain
both in approved private release custody before expiry, re-hash ZIP and wheel
after transfer, and record custody. This is a newly built source artifact,
NOT the historical Railway image digest or proof of an available hosted image.
Prior four exact-head workflows and native PostgreSQL acceptance remain valid;
this run closes the previously skipped **source-only** rollback build gate.
Build-system resolution is not fully locked; do not describe a future rebuild
as byte-identical without comparing the bytes.

### New cross-run transfer and schema fallback evidence

[Review run 49793634695](https://github.com/miiiigs/sports-edge-tennis/actions/runs/49793634695)
**SUCCESS**. Downloaded both artifacts from run 49793122372 and independently
matched both transferred wheel SHA-256 hashes before installing them separately.
A disposable PostgreSQL 18.7 service was migrated through 0032 (using the
accepted harness's enum-transaction workaround). Both installed wheels ran
their actual read-only runner preflight as the dedicated restricted role:

| Check | Candidate | Rollback |
|---|---|---|
| Schema sentinels | 10/10 PASS | 10/10 PASS |
| Reference data, restricted runtime role, HALT window | PASS | PASS |
| Provider calls | 0 | 0 |
| Exit code | 0 | 0 |

Before and after both preflights: 62 public tables (61 manifest + provisioned
checkpoint), HALT 1 / ENABLE 0, zero published decisions, one synthetic CAPTURED
acquisition row with unchanged evidence digest. Disposable container stopped
successfully. [JSON receipt artifact 16996631743](https://github.com/miiiigs/sports-edge-tennis/actions/runs/49793634695/artifacts/16996631743),
ZIP SHA-256 `bc1c5738a76dc33137a794eed66178a816b5f1156bf47b80d4790c77528603ca`.
This establishes **read-only sentinel compatibility** with additive 0032 and
verified transfer of both wheels within CI, not full old-runner execution,
production schema equivalence, independent backup restore or a live hosted
rollback. Preserve the approved-host transfer and isolated deployment gate.

## 2. Exact hosted bindings (Railway read-only inventory 2026-12-16)

Project `sports-edge-tennis`, ID `c8eda2f4-0b73-43e3-a9e4-186e9e2b4190`;
production environment `6b70ae97-9b39-45c8-91d0-3ff0d8657ce4`. No staged
changes seen during inspection.

| Service | ID | Observed deployment/revision |
|---|---|---|
| tennis-live-runner | `4bf96d81-43e4-4a25-b162-cf20d86ce63b` | `cf69feae-11e8-412f-b5e3-8057ae094f61` / `ff810f04` |
| tennis-dashboard | `bb3a2bc9-a198-401c-9190-12cbf562f9ba` | `c92726c4-306a-4189-8d39-e9f2ca078929` / `ff810f04` |
| Postgres-Sdqz (canonical) | `51139141-be90-4811-9726-54529f506c31` | `563f07d3-0ccb-4c0f-ab52-b163955a52b2` / PostgreSQL 18 template |
| tennis-validation-runner | `548f4310-7872-4efd-a951-ee842da9407e` | `f6957142-6780-44be-ada5-2f02221ed5a7` / `416eb90c` (separate, not targeted) |

Runner and dashboard have source branch `release/dec11-integrated-candidate`.
Dashboard online and no reported recent failures; runner was **running** on its
hourly cron (last execution 2026-12-16T12:00:28Z), validation daily cron last
succeeded. Railway reports current runner canRollback=false and
canRedeploy=false, dashboard both true; dashboard rollback alone is insufficient.
Do not rely on a blanket one-click rollback.

Existing build is Railpack `python -m pip install .` for both; startup also
reinstalls from source. Observed start contracts (not commands to run now):
- Runner: `python -m pip install --quiet . && exec python -m sports_edge_tennis.live.production_batch --days 3`, cron `0 * * * *`, restart NEVER.
- Dashboard: `python -m pip install --quiet . && exec python -m uvicorn sports_edge_tennis.dashboard.production_app:app --host 0.0.0.0 --port $PORT`, health `/healthz`.
- Validation cron `10 8 * * *`; do not repoint its branch.

Before release, prove a controlled hosted build/install of the exact retained
wheel (or other immutable image bound to exact source and verified dependencies)
for both candidate and rollback, without the startup reinstall replacing the
verified artifact. Preserve start entrypoints, health, job schedule, region,
and service credentials. Do not assume a GitHub wheel was installed by
Railpack. Record candidate/rollback artifact or image digest and readback
revision for each service. Do not mutate an auto-deploy branch to test a build.

## 3. Backup and preconditions — hard stop until all are satisfied

Railway canonical DB volume `4744317b-b4c4-45e3-81c1-61eb27ce53f1`:
three visible same-host snapshots, no automatic schedules reported.
Latest 2026-12-12T22:28:53Z, 1254 MB, ID
`595d00b9-4b1b-4f88-898d-542727d541ff`, expires 2027-01-11T22:28:53Z.
Older Dec 8 and Dec 2 manual snapshots are retained. Same Railway project
bucket `tennis-prod-backup-custody` is not evidence of independent custody.

- [ ] Operator + Brian approve the exact candidate, canonical DB, migrations
      0030–0032, runner and dashboard, maintenance window and rollback procedure.
- [ ] Independently controlled encrypted off-host logical backup; separate key
      custodian and second-party restore into a genuinely isolated PostgreSQL
      instance. Signed receipt binds backup digest, restore result, timestamps,
      named custodian and restorer, schema/rows/sequence positions and HALT.
      Prior 69 tables and 48 sequences are reference baselines, not assertions
      about a fresh dump; compare against the actual snapshot's manifest.
- [ ] Verify both downloaded wheels and independent custody; successful isolated
      deployment of rollback artifact and old code on the proposed upgraded
      schema. Capture runtime dependencies and exact immutable deployment IDs.
- [ ] Fresh authorized read-only baseline: canonical DB identity, installed
      schema/owner/grants, HALT 1 / ENABLE 0, historical published count,
      finalized-run and delivery/receipt counts, and runtime-only objects.
      Prior supplied baseline was HALT 1 / ENABLE 0, 610 historical published,
      run 3488; not fresh evidence.
- [ ] Confirm the current live runner has finished, stop further scheduled
      invocations in the authorized window, isolate validation if necessary,
      establish no worker/provider in flight. HALT restricts publication, not
      supplier calls. Do not invoke a real cycle without a separately authorized
      provider window; exercise representative retained/synthetic fixtures
      with transport disabled instead.
- [ ] Establish owner-only migration authority and dedicated restricted runtime
      logins; no runtime DDL, no credential rotation under this procedure.

## 4. Migration 0029 → 0032

Use the canonical release manifest at the accepted SHA and compare a fresh
schema snapshot before applying. Prior isolated 0029-to-production comparison
reported zero shared-object differences. Production had 14 runtime/provisioned
tables and one extra trigger; preserve them. Do not apply against the wrong
cluster or overwrite runtime objects. The earlier `Postgres` service has no
mounted volume in the current inventory and is not assumed to be a suitable
isolated test target. Old hosted harness selects a DSN by environment or DB
name; verify service/cluster identity separately before permitting any DDL.

Only once all preconditions are signed off, use the exact committed up files
in order, each with its own transaction, `psql -X -v ON_ERROR_STOP=1`,
owner-managed restricted connection and safe lock/statement timeout chosen
by operator. Verify each committed file digest and postcondition before the next.
Never reapply blindly if a table/column already exists or a partial run is found.

| Order | Exact manifest migration | Required verification |
|---|---|---|
| 0030 | `db/migrations/0030_source_stat_authority.up.sql` | Five new tables, 3 indexes, append-only receipt/quarantine and input-generation trigger, generation registration |
| 0031 | `db/migrations/0031_two_sided_offer_requirement.up.sql` | `market_policy_versions.odds_two_sided_required BOOLEAN NOT NULL DEFAULT FALSE`; preexisting policy rows remain false |
| 0032 | `db/migrations/0032_acquisition_pending.up.sql` | Table with fixture/deadline uniqueness, version linkage, state constraint, capture evidence constraint and 2 indexes |

Record applied versions in the existing approved migration evidence mechanism.
Run owner-managed role tooling for new objects, verify startup sentinels as
dedicated restricted role; confirm the six added manifest tables and one
column, preserve all runtime-only objects, verify genuine production HALT and
absence of publications after halt. Local 18.7 rehearsal through 0032 and
rollback/re-upgrade already passed. No manifest 0033 is required.

Sample read-only postcondition (use only on the verified canonical connection):
```sql
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT action, count(*) FROM publication_control_events GROUP BY action;
SELECT table_name, column_name, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema='public' AND table_name='market_policy_versions'
  AND column_name='odds_two_sided_required';
SELECT count(*) FROM market_policy_versions WHERE odds_two_sided_required;
SELECT to_regclass('public.source_stat_receipt_state'),
       to_regclass('public.source_stat_receipt_history'),
       to_regclass('public.source_stat_conflict_quarantine'),
       to_regclass('public.source_stat_contest'),
       to_regclass('public.reference_invalidation_generation'),
       to_regclass('public.acquisition_pending');
ROLLBACK;
```

Keep existing policy version selected; **do not insert or activate v3-two-sided**.
Negative pricing proofs are isolated and do not authorize altering policy.

## 5. Hosted acceptance and recovery — not yet executed

After preconditions and migration readback, deploy the bound candidate with
schedules prevented from generating traffic, first verify dashboard
`/healthz`, then runner import/startup schema verification without provider
transport. Verify exact deployment SHA/digest, restricted role, no runtime DDL,
HALT and same baseline publication count/no new post-HALT publication, no
unexpected delivery. Perform isolated retained-fixture replay, one-sided,
suspended, stale and HALT refusals and delivery retry/idempotency with isolated
sink. An actual supplier cycle is a separate gate; do not substitute quote row
counts for qualified prices or make production deliveries to prove acceptance.

Stop release on any mismatch. Prefer restoring verified previous application
revision on the upgraded schema (after that compatibility has been proven).
Do not automatically drop 0032, 0031 or 0030:
- 0032 down refuses captured rows. Even other pending-state evidence may be
  important; preserve it.
- 0031 down removes policy contract column; no automatic destructive downgrade.
- 0030 down refuses nonempty receipt/contest evidence, and may remove generation
  state even if receipt rows are empty. Preserve evidence and use independently
  approved recovery point for exceptional database recovery, not blind reversal.

Recheck HALT and existing delivery/publication state after any fallback.
No rollback or release action is supported solely by currently visible Railway
runner deployment IDs. Require approved and proven build/install rollback path
on a genuinely separate instance before switching canonical services.

## 6. Release disposition

Source build and rollback source import: **PASS**. Cross-run transfer and
candidate/rollback read-only sentinel compatibility on 0032: **PASS**. Exact-head
engineering acceptance: prior PASS. Hosted artifact transfer/readback, independent
custody/second-party restore, exact hosted rollback rehearsal, migration and
deployment authorization, live acceptance: **NOT SATISFIED**. Supplier window,
study activation and independent original-forecast receipts are separate.
The accepted head and PR #459 remain unchanged; no production writes, migration,
deployment, publication enable, provider request, spend, study activation or
credential change occurred in preparing this procedure.
