# December release approval register — 1 December 2026

**Status: build/test only; NOT authorised for production release.** This register pins the code versions below, not a blanket approval or proof of live deployment.

| Lane | Candidate | Exact reviewed revision | Evidence |
| --- | --- | --- | --- |
| Emergency pricing | PR 406 | ff611606890c235f7dd68b11de48fe8f75f0f4f6 | CI 46664763387: 2392 passed |
| Operational integration | PR 407 | e62ede66472622a26ee1a44e27de914f21563eee | CI 46665825517 in progress; predecessor 956977f: 3173 PG +25 Windows, 1 skipped |
| Agent research | PR 408 | b7766d2ff6e942189e1445a250cc8cd5ed5a781b | CI 46665855875 queued; predecessor 5d179e6: 3217 PG +25 Windows, 1 skipped |

Operational and research candidates now contain identical five safety files from the tested emergency revision. Research branch also contains aligned 15-decision replay. Do not transfer predecessor CI results to later heads. No paid API requests or production DB writes.

## Emergency release scope and proof
Deployed runner a28af39b97ed529272d466d9d02e6cef603d6dd3, Railway df5aaaf3-1d5d-4114-8d42-711c1ee4121c. Controlled deployed selector 2.10 -> 2.10 -> 2.10 on open, reduced, suspended; candidate 2.10 -> 1.90 -> no offer. Type A/B regression, raw-only explicit suspension, exact event/feed identity and explicit normalized reactivation. No claim of new erroneous BET publication. Current deployed control not safe as a rollback without separately approved containment.

Before approval: verify downstream runner and dashboard price selection, exact deployed-base diff and historical replay; review raw guard query plan/runtime, no missing-lineage inference. Exact 15 original decisions remain unexecuted; do not report changed/unchanged classifications until data retrieved.

## Operational release scope
PIT feature snapshots, identity provenance, bookmaker identity/receipt and preissue manifests, independent fixture census/monitoring, forward original outbox/receipt/retrieval/settlement, AO match-format safeguards. Release in discrete compatible slices, not wholesale branch replacement. Migration 0022->0026 test in tests/test_b365_evidence_migration_upgrade.py rehearses down/up on isolated CI PostgreSQL, preserves prior player and prohibits collected-identity deletion. Existing production readiness probe dated 26 November is stale for release; re-run current read-only ledger/constraints/lock/size and backup verification. Verify fresh backup and tested restore to isolated environment before applying any migration. Do not reverse evidence-bearing schemas; prefer application rollback with additive compatible schema retained, or approved forward recovery. Restore to new service and reconcile any data after backup before cutover.

## Production parity and rollback
Last verified dashboard deployment c51dd9e5-ac4c-4acc-9d49-7f7111b784ac at 4d22a28235cb18c11043fb1acc19f5f1bbb90b73, different watched branch from runner. Comparison with operational head diverged (531 ahead, 183 behind); compare is not complete dashboard read-path proof. Do not switch watched branches or assume automatic dashboard parity. Verify exact per-service commit and scheduled execution, original forecast/history preservation, source-to-display price, no unsupported model change, independent receipt, and alert/settlement checks. Rollback order: halt affected publishing using an explicitly approved containment path, restore prior compatible app versions if necessary while retaining evidence, verify health and immutable history, then resume only after owner approval. No containment flag assumed available without proof.

## Research releases
A1 bridge/provenance remains frozen; December 6 strict 81/22, separate 40 timing exceptions, Manager C 158/149/96 exact IDs. A2 opponent-context research comparison December 10; no source rights or actual matched improvement yet proven. A3 optional capture OFF; December 14 graph/abstention study, December 18 incremental agent/Manager comparisons, December 22 AO rehearsal, December 28 acceptance. No automatic promotion.

## External gates
Latest verified V2 nonempty capture Dec 1 12:02:53 UTC, 5 records, not independent readback or eligible price denominator. Actual OddsPapi balance, renewal, written retention, private independent archive and authorised secure read-only operator required. LSports sole reply: no historical data. No additional purchases or calls.
