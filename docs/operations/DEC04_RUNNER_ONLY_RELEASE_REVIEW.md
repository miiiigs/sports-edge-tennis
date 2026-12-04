# Runner-only reliability release proposal — NO-GO until approved

Production baseline: ad65894f553d550d647341bf601e1ef92851b95a.
Source: green operational stack PR450 0d1d8c54d1231346e70fb368ef4ac15d35e24520 plus exact distinct-fixture health implementation and tests from green PR451 b7dd1b58819515af4038f44ed9683f6616354de5. This is a separate minimal deployment scope from pricing, not a new feature branch. The newer mixed-event cache correction is intentionally excluded pending its exact regression gate.

Scope: fixture/transport diagnostics, surface aliases and conflict handling, typed intentional HALT, terminal reporting and pending-refresh warning, reported run ID reconciliation, distinct/repeat counts, observer accounting. Existing forecast, settlement and provider rules remain. No pricing guard integration, new bookmaker scope, pending-market prototype, dashboard changes, schema migration files, thresholds or scheduling changes. Existing runtime schema bootstrap functions are retained, not proof they will perform zero DDL. Verify current production schema before authorization; stop if an existing bootstrap would require an unapproved change.

Before approval:
- Verify exact candidate diff against pinned deployed baseline, CI at exact candidate head, current service config and cron, schema readiness, production lock, existing HALT and dashboard withdrawal.
- Independently test fixture failure, partial committed forecasts, typed HALT recovery, settlement failure, observer unavailable and no-BET HALT; verify historical records and no publish.
- Record provider request scope and existing allowance; do not manually run production jobs.
- Verify a rebuild/redeploy of approved previous runner revision in an isolated environment using the same build configuration and dependency lock. Railway reported native rollback unavailable for deployment 30f877dd-e71d-447c-bb62-209190cb5eea; do not assume a rollback button. Pin prior artifact or exact approved source/config and verify availability. No dashboard rollback to before 3ca20c2f853c1d8c4f42b932cdb6efb0484b33c0.
- Obtain Brian's written exact-revision runner-only authorization. Separate approval for pricing, migration, provider exercise, reopening and prospective activation.

After authorized release only: observe natural scheduled execution, exact deployed SHA, actual lock/start/end, run IDs and DB counts, unique/repeated targets, settlement/observer status, global HALT and zero new publications. Record partial failures, compare to prior evidence. If integrity or release scope fails, stop and use separately approved pinned rollback under HALT. Do not ENABLE or issue offers. No manual rerun.

Known limits: upstream provider failure root cause unclassified; Chisinau original surface absent and completed; durable crash-before-return run ownership and exact scheduler ledger not established; observer receipt not independent; no pending-market runtime protection or genuine reopening. This package is a proposal, not operational acceptance or release authorization.

## Read-only preflight and remaining startup DDL finding

Added validation.runner_release_preflight.inspect_runner_schema: one bounded read-only repeatable-read transaction, existing bootstrap sentinel checks plus ledger column/index presence, explicit HALT state. It never invokes any bootstrap function. The isolated tests cover missing policy and missing index. No actual production run of the checker yet. These are necessary sentinels, not complete catalog/constraint/trigger equivalence or authorization.

Important confirmed existing behavior: production_batch._ensure_oddspapi_ledger_schema executes the 0015 CREATE TABLE/INDEX IF NOT EXISTS SQL on every target-odds startup, even on a complete schema. Therefore unchanged migration files do NOT establish a DDL-free release. A separately reviewed startup guard must avoid this DDL (and fail closed on any missing bootstrap prerequisites), or Brian must explicitly approve the existing bootstrap behavior. Do not deploy until this and schema preflight, pinned rollback and exact-build acceptance are addressed. No runtime or migration changes in this amendment.

## Verify-only startup amendment

The proposed runner-only entrypoint now calls the read-only preflight instead of the nine explicit bootstrap helpers. Missing prerequisites block live batch execution rather than auto-applying a migration. Existing explicit administration helpers are retained. Tests forbid each helper on ready/missing paths. This guard runs after provider authority resolution (which may itself probe/persist circuit state); it is not a guarantee of zero provider calls before a failed preflight. The existing shadow-strategy subsystem separately invokes ensure_shadow_strategy_schema (unconditional CREATE TABLE/INDEX/trigger SQL), including activation and downstream observation/settlement paths. It is not covered by this amendment; whole-run DDL-free acceptance remains NO-GO until the shadow and other runtime schema/policy initialization paths are traced and controlled. No production test or migration has been executed.

## Pre-provider verification amendment

Initial verify-only CI: 2,411 passed, one staging failover failure. The staging fixture had relied on the old bootstrap to seed Manager v2. Explicit test-only setup now asserts actual schema sentinels before exercising the existing circuit. The runner verifies configured primary prerequisites before provider resolution, preventing recovery probes on missing schema; if primary schema is absent, even a potentially usable fallback is conservatively blocked. Unexpected expansion of selected odds scope is blocked. The remaining shadow DDL and policy initialization paths still require separate acceptance. No production run or rollback rehearsal performed.

## Scoped shadow verify-only amendment

The production main scopes shadow schema access to existing tables, valid indexes and enabled named append-only triggers, and requires the already-existing matching strategy registry activation. It neither executes shadow DDL nor creates a missing registry row; explicit administration/setup functions retain their existing behavior outside this scope. A missing prerequisite defers/fails the existing fail-isolated shadow lane, with its existing logs, not the primary forecast. Isolated tests check existing activation inside READ ONLY, a missing index and absent registration. Full catalog/trigger semantics, broader policy initialization and other entrypoints still require review; shadow failure reporting and coverage must be independently reconciled. No new research trial authorized.

## Regression correction

CI 47274720584: 2,412 passed, two failed. The configuration rejection log dropped the established TARGET_RUNTIME_NOT_ACTIVATABLE reason, now retained as a bounded known code. The shared test fixture does not clear the append-only shadow registry, so the missing-activation test now uses a distinct synthetic strategy and checks that no row or registry count changes. No runtime guard weakened. Revised exact CI required before acceptance.
