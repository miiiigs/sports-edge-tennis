# Australian Open January 2027 — operating plan and local readiness

**Execution date:** 20 December 2026. **Scope:** ATP main draw and Challenger men's singles already authorized; WTA is outside existing scope. **Status:** local operating plan VALIDATED COMPLETE; genuine January execution remains **BLOCKED BY EXTERNAL AUTHORIZATION / MISSING OFFICIAL INPUTS** until the external gates in section 3 are resolved. No 2027 fixture, draw, price, forecast, accuracy, ROI or launch readiness is claimed as live.

## 1. Verified local scope and timing contract

- First eligible ATP date: **2027-01-04** (readiness boundary fails closed at/after boundary).
- Australian Open qualifying: **10–16 January 2027**, separate **BO3**, not forecast-enabled as main draw.
- Australian Open main draw: **17–31 January 2027**, **BO5**, hard, GRAND_SLAM; deciding tiebreak `BO5_DECIDER_TB10_AT_6_6`; player-swap symmetry verified.
- Existing authorized tours: ATP_MAIN and CHALLENGER; WTA not authorized in this plan.
- **13 January rehearsal scenarios** pass/as expected; one blocker preserved: `LUCKY_LOSER_REQUIRES_DRAW_DIFF`.
- Draw differences are synthetic-only: declared lucky loser, entry designation change, participant replacement and reschedule detected; actual 2027 draw is not verified or promoted.
- Settlement mapping: completed win WON; completed loss LOST; retired VOID; walkover VOID; cancelled CANCELLED. Bookmaker-specific settlement rules are not modelled.
- No universal January penalty; fixture reschedules retain original start and point-in-time visibility; withdrawals/retirements/walkovers map to VOID/VOID/CANCELLED appropriately.

## 2. Operating stages and fail-closed controls

| Stage | Operating rule | Evidence / gate |
|---|---|---|
| Tournament and fixture ingestion | Ingest only in-scope ATP/Challenger main-draw men's singles; reject unknown status/format; preserve append-only versions and point-in-time cutoffs. | January rehearsal/scope tests; provider rights external. |
| Official draw handling | Require two authorized draw snapshots for lucky-loser/replacement diffs; never synthesize official draws; capture entry lists and main/qualifying draws when published. | Synthetic draw-diff only; actual 2027 draw verification false; official entries/draws external. |
| Qualifying and main-draw transition | Qualifying 10–16 Jan classified BO3 and not forecast-enabled; main draw BO5; never mix qualifying and main-draw populations. | Format/lifecycle tests. |
| Schedule changes, withdrawals, retirements, walkovers | Append-only reschedule versions; retain original start/PIT; fail closed on unknown status; settlement WON/LOST/VOID/CANCELLED. | Lifecycle and settlement tests. |
| Player identity and tournament/surface | Existing identity resolution and surface/tournament mapping; unknown surfaces fail closed; live mapping requires authorized provider data. | Identity/surface tests; live provider mapping external. |
| Bookmaker acquisition / prices | Original forecast before issue; raw-first observations with provider/local clocks; two-sided offer eligibility; stale/suspended/expired/one-sided refused; budget/request ceiling enforced; no traffic without authorization. | Two-sided gate, negative-evidence, warm-omission, budget tests; C48 preflight. |
| Prediction cutoffs / Model Picks | 30-minute pre-match eligibility; original first-issued predictions preserved; price qualification and publication HALT controls; no Model Picks claim without original-time executable prices. | Cutoff/fingerprint/lifecycle tests; production HALT; C72. |
| Customer delivery, retries, duplicates | Private channel only under authority; claim -> DELIVERY_UNCERTAIN -> DELIVERED idempotent; duplicates suppressed; ambiguous delivery fails closed; no public publication under HALT. | Isolated private journey and ambiguous-delivery tests (synthetic). |
| Settlement, reporting, monitoring | Append-only result observations and settlement corrections; exactly-once settlement; reconcile reporting; monitor HALT/health/failed cycles/runner incidents; incident response and rollback procedures. | Settlement, outbox, monitoring, C72 procedure tests; independent delivery receipt external; runner incident report/remediation. |
| Supplier limits / budget | Existing entitlement only; expected <=6 requests for C48; no new spend without written budget; monthly reserve enforced. | C48 preflight/budget tests; authorization external. |
| Prospective performance monitoring | Frozen protocol boundary 2027-01-04, 28-day window + 7-day settlement grace, no refit/floor change, external attestation required before activation; currently PREPARED_NOT_ACTIVATED. | Manager prospective protocol 09376b91...; no observations. |
| Restart / rollback / incident response | No deployment/migration/restart without written window; HALT preserved through rollback; service exact revision verified; runner hourly cron failure fails closed and does not publish; remediation/rollback commands prepared. | C72 validator, runner incident root-cause and remediation procedure; independent backup custody external. |

## 3. External gates before genuine January operation (not engineering items)

1. Official 2027 edition-specific AO rulebook or documented carry-forward decision.
2. Official 2027 entry lists, main/qualifying draws and order of play.
3. API-Tennis `get_draw` entitlement and budgeted probe decision if needed.
4. Written provider rights for January data.
5. Hosted runner/dashboard window, migrations 0030–0032, rollback and HALT acceptance (C72).
6. Independent off-host backup custody with separate key and second-party restore.
7. Private delivery channel authority and independent forward receipt/custodian (C48).
8. API-Tennis account/provider resolution for the current runner incident; production runner deployment authority if the diagnostic candidate is to be deployed.
9. Written owner approval and independent external timestamp/attestation of the prospective protocol before 2027-01-04 if prospective activation is desired (not requested here).

## 4. Evidence pointers

- AO readiness JSON: `08_Australian_Open_Readiness/dec28_ao_operational_readiness_20261228.json`
- AO local contract: `08_Australian_Open_Readiness/AO_2027_JANUARY_READINESS_ACCEPTANCE_20261125.md`
- January rehearsal: `08_Australian_Open_Readiness/JANUARY_2027_REHEARSAL_20261127.md`
- Runner incident: `07_Operational_Acceptance/Runner_Incident_Root_Cause_Report.pdf`
- Remediation/rollback: `07_Operational_Acceptance/Runner_Remediation_and_Rollback_Procedure.pdf`
- C48/C72 preflights: `07_Operational_Acceptance/dec20_c48_private_cycle_readiness.json` and `dec20_c72_hosted_acceptance_preflight.json`

**Local readiness is not genuine hosted or live tournament acceptance.**
