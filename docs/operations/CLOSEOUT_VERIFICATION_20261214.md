# Closeout verification — positive lifecycle, binding parity, pending state

14 December 2026. Accepted application revision `51597f69` (tree `b821092f`),
acceptance 3 836 passed / 0 failed / 0 skipped, preserved.

## 1. Positive automated runner lifecycle — executed

`ops/validation/automated_acquisition_rehearsal_20261214.py` drives the real
`run_live_mvp` entry point twice with the acquisition runtime on `preissue_collect`
and an isolated simulated supplier. No decision row is inserted by hand, no veto is
bypassed, no policy is weakened.

| Step | Measured |
|---|---|
| Ingestion | 1 fixture, GRAND_SLAM, `LIVE_MVP_SUCCESS` |
| Forecast + Manager | A1 0.9254, A2 0.9009, Manager **CONSENSUS** side 1, p **0.9131365** |
| Initial price unavailability | supplier called once, returned nothing, **0** odds snapshots |
| Durable pending | **1** pending record (`data_health_checks`, `dataset_name=acquisition_pending`) |
| Restart | second cycle on a new connection |
| Delayed two-sided receipt | supplier returns `2.05 / 1.90`; **2** snapshots persisted by the runtime |
| Fresh evaluation | real Market service: decision **BET**, reason `NONE`, price `2.050000` |
| Publication | real boundary: published `2026-12-14T11:45:11+08` |
| Customer visibility | `published_match_ids = [1]`, `withheld = []` |
| Persistent delivery | outbox states `PENDING → DELIVERY_UNCERTAIN → DELIVERED`, **1** message, **0** duplicates, payload sha `2f016162…` |
| Settlement | `WON`, first insert **1**, second insert **0** |
| Reporting | 1 BET / 1 published / 1 settled |

The veto was satisfied legitimately: the corpus is tier-matched and the most recent
completed match is three days old, so `RETURN_FROM_6W_ABSENCE` cannot fire. The
acquisition horizon is widened for this rehearsal only (400 days) because the
Australian Open fixture is in January; the production default stays three days.

## 2. Production binding parity — measured, not assumed

Both callbacks are installed on the same `preissue_collect` hook and share the
contract the orchestrator enforces:

| Property | `preissue_manifest.bind_collector` | `acquisition_runtime.build_preissue_collector` |
|---|---|---|
| Hook signature `(conn, ids, cutoff)` | yes | yes |
| One callback per batch/slate | yes | yes |
| Bounded attempt cap | shared `OdddsapiAttemptCap` | same primitive passed through |
| Failure isolated by orchestrator | yes | yes |
| Never marks a forecast qualified | yes | yes |
| Requires explicit authorisation | **approved manifest + claim file + expiry** | `enabled` flag + injected client |
| Execution engine | `collect_approved_preissue` (OddsPapi-specific) | generic planner + `SupplierClient` |
| Durable artefacts | private claim + report in a directory | injected writers |

**Conclusion: they are not the same implementation and `bind_collector` does not
call the runtime seam.** Parity is at the contract and safety level, not the code
level. The direct-injection rehearsal therefore does not prove the authorised
manifest path's internals.

Recommended follow-up (not implemented, because it changes the authorised
production path and cannot be supplier-tested here): have `bind_collector` construct
a `SupplierClient` from `collect_approved_preissue` and delegate planning/execution
to `build_preissue_collector`, leaving the manifest gate, claim file and expiry in
`bind_collector`. That would make one executor serve both paths.

## 3. Pending acquisition persistence — actual state

The rehearsal marks pending state in `data_health_checks`. That is a real table, but
the write is a rehearsal-specific convention, not an application service.

What exists in the application today:

- the OddsPapi **request ledger** records every attempt (durable, append-only);
- fixtures remain eligible and are re-planned from persisted state each cycle
  (`load_preissue_fixtures` reads the database, never a provider payload);
- `plan_preissue_acquisition` re-derives the schedule from the current clock.

What does **not** exist: a first-class pending-acquisition record/service with a
state machine (`PENDING → CAPTURED/EXPIRED/ABANDONED`). The gap is real and is
recorded rather than papered over. The minimal correction is either a small
`acquisition_pending` table with a service (migration + tests), or an explicit
reuse of the ledger as the pending projection. Neither is implemented in this round.

## 4. Portable package — corrections completed and independently rehearsed

| Correction | State |
|---|---|
| Bundle filename in the package/README | carried from the build manifest, no hard-coded name |
| Exact HEAD/tree verification | `restore.ps1 -ExpectedHead/-ExpectedTree`; refuses on mismatch |
| Dependency lock installation | installs `environment/requirements.lock.txt`, then the editable project |
| Accurate acceptance counts | 3 836 passed on `51597f69` / tree `b821092f`, warning described |
| Configurable destination | `-Bundle`, `-Target` parameters; any external SSD path |
| Independent restoration rehearsal | executed: ZIP extracted, manifest read, clone verified, venv built, lock installed |

Rehearsal output: `restored … at 931719d2… (tree 10c40eb2…)`, exit 0,
`venv Python 3.13.14`.

## 5. Operator procedures — see `OPERATOR_RUNBOOK_20261214.md`

Consolidated exact commands for security rotation, hosted acceptance and the
controlled forward bookmaker verification, with the authorisation each step needs.
