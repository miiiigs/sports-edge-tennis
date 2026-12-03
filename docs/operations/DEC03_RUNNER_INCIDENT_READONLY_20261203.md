# December 3 runner incident — bounded actual evidence

The approved emergency dashboard deployment 6175d678-1a09-44c6-b885-c84eb997e76d / 3ca20c2f remained online 1/1; the independent runner still uses a28af39. Scheduled runner failed at 03:06:18.662 UTC (2ebcd86a-c7e2-4227-9e2f-67421afaee48) and 04:07:09.906 UTC (10524bab-80ee-4d34-8786-783976b5d469). Railway automatic diagnosis was null. RailQL not enabled, no runtime log access. Do not attribute failure to pricing protection or guess provider failure. No rerun or supplier call initiated.

## Actual read-only production database health audit
- PostgreSQL 18.6, database bytes 896472767, one current connection (audit), no blocked queries or waiting locks at observation; 149 indexes, zero invalid, no builds.
- Historical cumulative stats: table cache 79.4%, index hit 99.96%; 32284 temporary files, 237757244368 bytes; stats reset null. Not a per-incident rate or proof of crash cause.
- match_source_ids hit 37.47%; match_stat_observations 47.37%; match_version_sources 15.81%. Hot indexes already exist (including player_id/as_of). Do not add duplicate indexes or change server settings on this evidence alone.
- pg_stat_statements absent; statement attribution unavailable. Consider separately approved supported observability improvement; no extension/config changes performed.
- Catalog confirms publication_control_events exists, representative new tables prediction_feature_snapshots, oddspapi_event_identity_history, identity_resolution_provenance and forward_originals absent. Pricing-only candidate needs none of these. Do not apply 0023–0026.

## Recovery evidence gate
1. Preserve current HALT and deployed dashboard. Never force a runner that could consume new calls or write decisions as a diagnostic.
2. Retrieve exact failed deployment logs from authorized Railway account; identify the first stable error, provider authority/readiness, schema, live-status or settlement lane and UTC time. No raw supplier payload or credentials in review.
3. Run the new read-only diagnostic from an authorized checked-out environment: `python ops/validation/dec03_runner_incident_readonly.py --since 2026-12-03T00:00:00Z`. It reports bounded run/ingest/health/ledger aggregates, HALT, post-HALT publication counts and original record counts, plus actual catalog markers. It cannot diagnose a failure before persisted evidence exists.
4. If a future normal cron run succeeds, record recovery time and check original forecasts, no new publication and coverage; do not infer cause or authorize offer reopening.
5. Only exact corrective candidate with evidence, bounded tests and separate owner approval may be deployed. Rollback must not reopen pricing. December 6/10 research remains independent.

No production mutation or rollout was performed by this diagnostic workstream.
