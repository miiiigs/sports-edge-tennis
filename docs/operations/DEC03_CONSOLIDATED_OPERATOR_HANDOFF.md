# December 3 consolidated operator handoff

Review-only integration. Pinned source: PR418 51917b0, PR416 b355833 (five exact matched original blobs), PR419 bb675f3 (three additive paths), PR413 591b6932 (two additive paths). Retain pricing PR417 separately pending owner approval.

## Operator sequence (no automatic mutation)
1. Read Railway runtime exception for the latest failed runner. Do not restart blindly. RailQL was rejected as account-disabled; secure operator shell/log view remains developer-owned.
2. In the authorized existing DB environment run the PR419 incident diagnostic with a recent UTC cutoff (within seven days). Preserve its JSON privately. Verify current HALT and post-HALT counts; distinguish missing evidence from zero.
3. Run `python ops/validation/dec03_private_operations_scorecard.py incident.json scorecard.html` locally. The offline HTML is an allowlisted evidence summary, not a live admin endpoint or independent archive. A provisional one-hour snapshot age is for display only; no release policy change.
4. Run existing migration preflight. Require independent ledger and backup/restore proof; do not infer readiness from schema markers.
5. In existing authorized browser, record Today and Value with URL, UTC clock, fresh visit and refresh, history links and original fields. A genuine predeployment tab only if still preserved; otherwise duration unknown. Do not fabricate old-tab evidence. Isolated candidate browser regression is separate.
6. Audit outbound notification paths and verify no actionable prices while HALT; don't send test notifications to customers. Require exact release SHA, schema compatibility, rollback retaining HALT and separate owner approval.
7. Keep all original forecasts and frozen research inputs immutable. No provider requests, retention assumptions, migration or release based on this report.

This integration is not root-cause recovery, a live dashboard, prospective validation, or production approval.
