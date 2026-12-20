# December 20 production runner incident — root cause and remediation status

**Classification:** GENUINE READ-ONLY RAILWAY DEPLOYMENT/RUNTIME LOG EVIDENCE; root cause established, production remediation **PREPARED — NOT EXECUTED / REQUIRES AUTHORIZATION**; conservation HALT preserved; no production mutation, restart, migration, publication, supplier traffic or spend performed during this investigation.

## 1. Executive finding

The `tennis-live-runner` service is an hourly Railway cron batch job (`cronSchedule=0 * * * *`, `restartPolicyType=NEVER`, `startCommand=python -m pip install --quiet . && exec python -m sports_edge_tennis.live.production_batch --days 3`) on revision `ff810f04d725fe7c98ddf246c6e847ad29778d84`. It is not a persistent web worker; each scheduled run creates an ephemeral deployment which exits when the batch ends. `REMOVED` on older deployments and `CRASHED` on the latest deployment record therefore describe an exited cron run, not an always-on service being down.

The incident deployment requested as `354fb3ce-bf07-4b50-8907-ab83c1f17d37` (created `2026-12-20T12:03:11.663Z`) built, started, connected to PostgreSQL, acquired the production lock and passed schema preflight with `publication_control=HALT`. Its batch then failed closed with exit code **2** and terminal reason **`LIVE_FAILURE`** because API-Tennis `get_fixtures` returned HTTP 200 JSON with an unrecognized envelope on all three daily slates (`2026-12-20`, `2026-12-21`, `2026-12-22`).

The exact logged provider shape is:

`diagnostic=UNCLASSIFIED envelope=OBJECT success=MISSING result=LIST method=get_fixtures ... http_status=200 result_key=PRESENT result_type=LIST result_length=1 object_items=1 invalid_items=0`

Production transport requires `success == 1` and a list result. Because `success` is missing, it raises `PROVIDER_ERROR` (`LIVE_PILOT_API_TENNIS_FAILED`). All three slates are unavailable, `LIVE_BATCH_FAILED_NO_SUCCESSFUL_SLATES` is logged, live ingestion does not invent fixtures or prices, pending-result refresh runs in DB-only/read-only recovery mode, and the batch exits 2. This is correct fail-closed behaviour.

## 2. Incident timeline and quantified impact

- **Last successful prediction run:** run **3588**, started `2026-12-18T22:02:12.396603Z`, finalized `2026-12-18T22:04:54.923663Z`, ended `2026-12-18T22:04:54.923669Z`. Latest completed ingest runs are `144407/144408` at `2026-12-18T22:04:59Z`.
- **First observed failed hourly deployment:** `35f4ab40-efab-45cd-b7a9-6a214023fffe`, created `2026-12-19T00:02:02.506Z`.
- **Target incident deployment:** `354fb3ce-bf07-4b50-8907-ab83c1f17d37`, created `2026-12-20T12:03:11.663Z`, runtime log `2026-12-20T12:05:12.989Z`–`12:05:31.879Z`, exit **2**.
- **Latest deployment at observation:** `d800deb6-b827-43bb-a4ce-407b97dab1cf`, created `2026-12-20T13:01:48.325Z`, runtime start `13:03:49.835Z`, exit **2**; observed status `CRASHED` with instance status `CRASHED` and `deploymentStopped=true`.
- **Observed failed attempts since last success:** **38 consecutive hourly deployments** (all on `ff810f04`), **all 38** ending `PRODUCTION_CYCLE_OUTCOME status=FAILED exit=2`, each with **3** failed slate requests: **114 failed slate requests**.
- **Successful prediction runs after `3588`:** **0**.
- **Observed gap at `2026-12-20T13:20:45.918770Z`:** **2,355.8 minutes (~39 h 16 m)** since finalization of run 3588.
- **Pending result fixtures logged in target cycle:** `135243`, `135244`, `135245` — reason `PROVIDER_FIXTURE_NOT_REOBSERVED`, age buckets `24H_72H` (2) and `6H_24H` (1); recovery action `VERIFY_RECENT_PROVIDER_EVENT`, read-only, no inferred results.
- **Missed operational processing:** no new fixtures, odds observations, forecasts, Manager consensus rows, published decisions, deliveries or settlement progression after run 3588. Existing published decisions remain historical; HALT prevents publication in any case.

## 3. Current active deployment and health

At the read-only Railway/PostgreSQL observation:

- `tennis-live-runner`: latest deployment `d800deb6-b827-43bb-a4ce-407b97dab1cf` is the active cron deployment record, stopped/exited `CRASHED` after its `13:01Z` run returned exit 2; commit `ff810f04`.
- `tennis-dashboard`: active deployment `c92726c4-306a-4189-8d39-e9f2ca078929` remains `SUCCESS`/`RUNNING` on commit `ff810f04` (`createdAt 2026-12-11T10:45:59.935Z`).
- Production PostgreSQL is reachable read-only; server `18.7`, **69** public tables, **`transaction_read_only=on`**, HALT **1**, ENABLE **0**, **610** published decisions with `max_published_at=2026-12-01T16:02:09.540899+00:00`, all five forward tables **0**, latest finalized run **3588**.

## 4. Root-cause assessment (evidence-based, not inferred symptoms)

**Established cause of the exit-2 incident:** external API-Tennis `get_fixtures` response contract failure. Every attempted request returned HTTP 200 with `success` absent and a one-item `result` list object; the application's documented envelope gate rejected it as `PROVIDER_ERROR` and failed closed with exit 2 after three unavailable slates. The exact same production code `ff810f04` completed hourly prediction runs through `2026-12-18T22:04Z`; no production deployment change occurred around the first failure, and build/runtime logs show successful container start, build, DB connect, schema preflight, lock acquire/release, and no traceback/OOM/timeout/database/lock failure. The provider response shape changed or an account/provider contract condition began returning a nonconforming error envelope.

**Limit of available evidence:** production logs intentionally redact raw provider text and record only the bounded shape/diagnostic. The exact provider-side reason (account/key state, plan/quota, provider contract change or provider outage) cannot be established from available logs without an authorized API-Tennis account/provider check. No supplier API request was made during this investigation, so no further provider traffic or account state is claimed.

**Contributing operational factors:** the service uses an hourly cron job with `restartPolicyType=NEVER` and `maxRetries` none; each failed hourly cycle becomes a short-lived deployment whose final status is `REMOVED` or, for the current latest record, `CRASHED`. There is no persistent retry/backoff or alert delivery in this cron configuration; the batch did correctly log `LIVE_BATCH_GAP_ALERT` (`previous_prediction_run_id=3588`, age 2280 minutes at 12:05Z, threshold 90 minutes) and `LIVE_OPERATIONAL_HEALTH status=ERROR`, but those logs did not stop the schedule from attempting another failing cycle every hour. This is a monitoring/escalation gap, not the cause of the first failure.

## 5. Engineering correction prepared in the isolated review branch

Branch `review/dec20-final-remediation-20261220` adds a **diagnostic-only** enhancement to `src/sports_edge_tennis/live/transport.py`: when a failed API-Tennis envelope wraps an error/message/code object or string inside a bounded `result` list, `api_tennis_failure_category()` inspects that allowlisted shape and can classify safe categories (`AUTH_OR_KEY`, `QUOTA_OR_RATE`, `ACCOUNT_OR_PLAN`) without logging provider text or credentials. It does **not** relax the `success == 1` requirement, does not retry/failover provider requests, and does not alter production publication, pricing, model, schema or policy behaviour. Regression tests cover the exact `success=MISSING`, one-item list-object shape and prove fail-closed `PROVIDER_ERROR` with secret redaction.

This correction cannot fix an upstream provider response by itself; it improves the next authorized diagnostic cycle's category. The actual service recovery requires Brian/account holder to resolve the API-Tennis account/plan/contract/provider issue and Joel/operator to authorize a production deployment if desired. Candidate remediation and rollback procedure are in `DEC20_RUNNER_REMEDIATION_AND_ROLLBACK_PROCEDURE_20261220.md`.
