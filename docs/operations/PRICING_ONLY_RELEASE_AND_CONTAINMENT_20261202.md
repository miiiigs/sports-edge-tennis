# Pricing-only release and temporary containment — 2 December 2026 (PHT)

**Owner decision required. No production mutation, route suspension, deployment, migration or paid request has been performed.** This package is distinct from the operational/AI rollout.

## Verified baseline
- Production runner: a28af39b97ed529272d466d9d02e6cef603d6dd3, Railway deployment df5aaaf3-1d5d-4114-8d42-711c1ee4121c. Exact proposed runner revision PR406 7dd6cb4a6e241ecb86edc53eaa176989a0e8d14e, 13 commits ahead and 0 behind deployed SHA, CI 46669401468, 2,395 passed.
- Production dashboard: 4d22a28235cb18c11043fb1acc19f5f1bbb90b73, deployment c51dd9e5-ac4c-4acc-9d49-7f7111b784ac. Dashboard PR409 ff0390a1a3dc6f4b5e2f1e92e7a6e1129600e23f, CI 46686531950, 2,125 passed (cross-run, unpublished and raw guard regression). First dashboard CI was 2,121 pass / 2 fail; corrected subsequent version green.
- Follow-up dashboard head 7e49484602f9ff1feb3df64166296baeccb38b2c adds lifecycle API containment (stored BET no longer VALUE_BET_NOW or current price) and no-store offer HTML/API with new tests. Require completed exact-head CI; previous 2,125 result is not transferable. No full live browser acceptance yet.
- Operational PR407 5353deb CI 46686271033, 3,179 PG +25 Windows, one skipped; AI PR408 9118c3d CI 46669547212, 3,231 PG +25 Windows, one skipped. Later final-publication safeguard copies on PR407 c15cdd0 and PR408 2c09541 require combined CI. No production AI policy changes.

## Temporary containment (owner-approved operator only)
1. In the existing authorised runner environment, with its secret-injected database connection, run read-only:
   `python -m sports_edge_tennis.ops.publication_control status`
2. After explicit Brian approval, append a HALT event using the verified deployed CLI:
   `python -m sports_edge_tennis.ops.publication_control halt --source OPERATOR --actor "<actual authorised operator>" --reason "December pricing incident: pending current-offer and replay verification"`
   Verify status again, and verify no new BET publication timestamps after HALT. Do not delete or modify original decisions. Forecasting and scientific recording remain active; verify scheduler health.
3. The OLD dashboard does not consume HALT for current offers. Separately restrict access to offer-bearing routes or deploy an expressly approved, tested pricing-only dashboard revision while HALT is active. Do not claim HALT alone protects old cards. Current route set includes /today, /value, /api/dashboard/today, /api/dashboard/value, upcoming snippets, guide quotes and /api/dashboard/pick-lifecycle. Historical/result routes remain read-only, with legacy inferred publication times treated as unverified historical evidence, never current. Existing browser tabs/screenshots cannot be recalled; notify customers to refresh/ignore old quotes if Brian approves. No outbound price-alert sender independently verified; inspect actual delivery configuration and pause any such channel before release. Operational health logs are not proof of customer alerts.
4. Approve exact per-service revision and source-to-display evidence; do not merge wholesale into a watched branch with a different head. No migration required by this pricing-only scope; verify existing schema and read-only queries first. With HALT active, use isolated browser/API smoke tests (both selected sides, exact issue time, cut/suspension, actual issued history and lifecycle). Price data without exact fresh lineage fails closed. Missing independent rights/receipt is not proof of active pricing.
5. Rollback: keep HALT active; if runner rollback is needed, restore previous compatible runner deployment df5aaaf3 only with containment retained. If dashboard rollback to c51dd9e5 is unavoidable, restrict current-offer pages/API before rollback because the old dashboard ignores HALT. Do not enable current offers until the exact approved fixed revisions and customer-path checks pass. Preserve historical records, don't reverse evidence migrations.
6. Only after separate explicit Brian approval to resume, use the existing operator enable command with actual actor/reason; verify status, current offer proof, cache headers, runner/dashboard health, no stale alerts, append-only history. Never auto-enable.

## Replay execution (read-only)
Use an authorised operator in a secure environment; obtain the exact deployed evaluator file from a28af39 without modifying the live checkout, and run the isolated PR407 replay script against the existing DB using a secret-injected TENNIS_DATABASE_URL. The script requires the pinned Git blob, read-only transaction, exact original decision/run/policy/agent IDs and cutoff. Private output path must be new. Do not log secrets or licensed payloads. Compare the fifteen rows with Brian's seven-fixture 7 BET/8 NO_BET register; retain missing evidence reasons. Actual replay not executed, no classifications certified. Independent pre-issue price/receipt and OddsPapi account/rights remain unresolved. The four-request test is still gated.

## Approval checklist
- Exact completed runner and dashboard test runs; controlled cases including already-issued card and Results lifecycle.
- Confirm enabled customer routes and actual notification delivery configuration; no actionable historical guide or legacy price.
- Secure original-time replay and raw/normalized positive-path DB check; report gaps rather than invent results.
- Owner approval for temporary containment and each version-specific release/resume.
