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
