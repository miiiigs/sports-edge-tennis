# December operational integration — 2026-12-01

Status: isolated candidate, NOT approved for merge, deployment, migration, paid calls or prediction-policy activation.

## Pinned lineage
- Production runner: a28af39b97ed529272d466d9d02e6cef603d6dd3 (Railway df5aaaf3-1d5d-4114-8d42-711c1ee4121c).
- Combined operational base: PR 404, 11b30c56438a462e20ebc7299c35c1b4e78a9808, 254 commits ahead of deployed runner; PR 394 is an ancestor (26 later commits); PR 389 and 391 heads are ancestors too. Ancestry is not operational acceptance.
- PR 406 hotfix: 9877a48eec895ca1f6489ffa9767640980147d85, independently tested 2382 passed. Carry the guard and tests, and identical-base persistence patch into this branch; retain PR404's more extensive raw-first adapter and existing tests. No duplicate migration or overwrite of newer adapter.
- PR 405: 94ed0bf5d9ac9627fa82eadbd50b6599c2b207da, separate research only. No A2 strategy promotion.

## Parallel release lanes
1. Dec 2 emergency: exact deployed-base PR406 remains independent. Complete raw-only inactivity and downstream publication path review, 15 original-time decision classifications (7 published BET, 8 NO_BET), test evidence, smallest rollback, owner release decision. No batch rollout dependency.
2. Dec 2 acquisition: actual timestamped account limit/used/remaining/renewal; retention separately. Synthetic engineering demonstration first; four requests maximum only after written retention permission and confirmed allowance, secure authorised execution. Require actual pre-issue receipt of both active same-bookmaker prices and independent retrieval; every missed fixture counted. Earlier provider change time does not establish receipt. No schedule delay.
3. Dec 3–5 proposed operational consolidation: review all runtime changes against exact live runner and dashboard, independent migration 0022–0026 upgrade/down rehearsal and production schema parity, backup/restore and rollback, outbox delivery/retrieval, scheduler/census/alert tests, default-off verification. Split deployment into independently reviewable slices; do not release 254 commits wholesale or promote strategies with infrastructure.
4. Dec 6 Agent 1: exact 81 Challenger fixtures; 22 disagreement cases; qualifying and selection orientation/identity/history; 40 timing exceptions. Original reconstructed 287/475 vs stored 288/475 remain separate; corrected 309 and market 329 are not a claim of original-time market superiority. No threshold changes. Freeze matched cohort and publish paired performance/calibration and failure analysis.
5. Dec 10 Agent 2: lawful PIT opponent-context inputs, same-fixture controls, coverage, uncertainty and calibration; no unvalidated promotion. Agent 3 and Manager selection candidates remain research pending distinct incremental-value evidence.
6. Dec 11–28 proposed operational acceptance: owner-approved staged rollout of qualifying components, shadow receipts, runtime/DB/dashboard version parity, reconciliation and monitoring. AO format/coverage readiness before January. No date guarantees.

## Blocking gates
- Full combined CI on new head; inspect test logs and skips (prior CI is not transferable).
- Exact raw observation without a normalized snapshot is not handled by carried inner-join guard; downstream display and publication consumers require verification.
- Historical replay, secure read-only database execution, actual account checker and independent archive not established here.
- Approval of each deployment slice, verified source permissions and rollback proof. Do not merge this draft to the watched production branch; preserve existing prediction policies and append-only records.
