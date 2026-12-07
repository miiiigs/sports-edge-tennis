# Australian Open 2027 January readiness acceptance report — 25 November 2026

**Branch / PR:** `workstream/ao-2027-format-readiness-20261125` (PR #389)
**Baseline:** `f6ee17b28820f95fd63534aa15fa6d6de1b58c28`
**Status:** **CONDITIONAL / NOT RELEASED.** The format and pipeline work is
implemented and rehearsed; the 2027 edition-specific regulation, a real AO
forecast cohort and owner approval are still missing.
**Mode:** read-only production research plus isolated local PostgreSQL
rehearsals. No provider calls, purchases, production writes, deployment or
forecast-quality claim.
**Test-clock correction:** the earlier future-dated synthetic clock could not
satisfy PostgreSQL's `created_at >= as_of` guard; the regression now uses a
November 2026 observation/run clock for a January 2027 fixture, with no guard
relaxed. See
[`AO_2027_TEST_CLOCK_RECONCILIATION_20261125.md`](AO_2027_TEST_CLOCK_RECONCILIATION_20261125.md).

## 26 November 2026 reconciliation

Brian's Phase 2 acceptance questions are reconciled against the existing
rehearsals. No new forecast or provider call was made.

| Item | Reconciled result | Evidence |
|---|---|---|
| Isolated BO5 rehearsal | PASS (synthetic). One AO 2027 `R128` fixture persisted as `GRAND_SLAM`/`HARD`/BO5, crossed Agent 2, Manager handoff, publication and settlement. | `ao_january_pipeline_rehearsal_20261125.json` |
| Realistic Agent 2 support | PASS as a support condition only. 58,179 stored observations; 356/356 stored AO main-draw pairings above the support gates; synthetic 2027 pairing `PREDICTED`, cold start `ABSTAINED`. | `ao_2027_a2_support_rehearsal_20261125.json` |
| Qualifying exclusion | PASS. `Q1`–`Q3` parse as BO3/qualifying; Agent 2 returns no scoring rule; future stripped-label qualifying is rejected fail-closed. | `test_qualifying_classified_separately_but_not_enabled_for_agent2`, `test_qualifying_draw_with_main_draw_round_label_is_rejected_generically` |
| United Cup exclusion | PASS. United Cup remains `ATP_TOUR`/BO3 and never resolves the AO BO5 rule. | `test_united_cup_is_not_ao_2027_scope` |
| Fixture rescheduling | PASS (isolated). Append-only second version; original start and PIT retained; target guard still excludes inside the original 30-minute deadline. | `ao_2027_reschedule_rehearsal_20261125.json` |
| Manager | PASS for plumbing only. The real synthetic-slate Manager result is `NO_BET`/`TWO_OR_MORE_ABSTENTIONS`; the forced consensus is explicitly labelled and is not a Manager decision. | rehearsal JSON `forced_consensus_for_downstream_rehearsal` |
| Publication | PASS (synthetic). A BET decision publishes only with the required consensus parent and publication control. | rehearsal JSON |
| Settlement | PASS (synthetic). One completed synthetic AO result settles one `WON` decision. | rehearsal JSON |
| Official 2027 regulations | **CONDITIONAL.** General Slam/AO format is verified from the official AO scoring guide; the edition-specific 2027 rulebook was not located. | `AO_2027_REGULATION_VERIFICATION_20261125.md` |
| Simple set-probability regression | PASS. At set-win probability 0.60, BO3 = 0.648 and BO5 = 0.68256. | `test_simple_independent_set_probability_reference_at_sixty_percent` |
| Serve-based Markov verification | PASS (mathematical). Independent point-to-match reference, deciding-set TB10 vs advantage, first-server marginalisation and player symmetry. | `test_existing_markov_against_independent_point_to_match_reference`, `test_serve_based_markov_deciding_set_tiebreak_is_effective_and_symmetric` |
| Agent 1/2/Manager format dependency | PASS (controlled). A1 delta 0; A2 one Markov conversion (+0.0349056986...); Manager exactly one third of the A2 delta and no second adjustment. | [`AO_MATCH_FORMAT_DEPENDENCY_MATRIX_20261126.md`](AO_MATCH_FORMAT_DEPENDENCY_MATRIX_20261126.md) |
| API-Tennis request timezone | PASS (code/test). Every fixture window requests explicit UTC; the draw request now does too; non-UTC is rejected before the call. | `tests/test_api_tennis_timezone.py` (PR #391) |
| Australian local time and European DST | PASS (unit conversion). AO final 19:30 AEDT = 08:30Z; Berlin spring/fall transitions are represented explicitly. | `tests/test_api_tennis_timezone.py` (PR #391) |
| `get_draw` + `include_qualification` entitlement | **UNVERIFIED.** Request path and offline summariser exist; no live call was made. | [API-Tennis timezone/draw audit (PR #391)](https://github.com/miiiigs/sports-edge-tennis/blob/research/official-census-daily-waterfall-20261125/docs/research/API_TENNIS_TIMEZONE_AND_DRAW_AUDIT_20261126.md) |

**Release status is unchanged: conditional, not released.** The missing
edition-specific 2027 rulebook and owner approval remain blockers. The
best-of-three historical defect and its dependency analysis are recorded in
[`AO_ROOT_CAUSE_AND_DEPENDENCY_20261126.md`](AO_ROOT_CAUSE_AND_DEPENDENCY_20261126.md).

## Acceptance matrix

| Area | Evidence | Result |
|---|---|---|
| AO 2027 main draw is best-of-five | Official AO scoring guide; `resolve_scoring_rule` for every `R128`-`F` round | **PASS** |
| Agent 1/2/Manager format effect is understood and single-counted | Controlled offline counterfactual; A1 invariant, A2 one conversion, Manager mean only | **PASS** |
| API-Tennis request timezone is explicit UTC | Transport tests for fixtures, history window and draw; non-UTC rejected | **PASS (code/test)** |
| Tournament-local and DST conversions are explicit | Melbourne AEDT and Berlin CET/CEST unit tests | **PASS (unit)** |
| First-issue cutoff is exactly start - 30 min | Boundary test: 30:00 eligible, 29:59 excluded | **PASS** |
| `get_draw` qualification entitlement | No live call; public docs only | **BLOCKED / UNVERIFIED** |
| Deciding set uses a 10-point tiebreak at 6–6 | AO official guide (AO 2019 onward, uniform from 2022); `BO5_DECIDER_TB10_AT_6_6`; independent Markov reference | **PASS** |
| AO 2027 edition-specific rulebook | No 2027 rulebook located; 2026 is the latest found | **BLOCKED** |
| Qualifying is best-of-three and not enabled for Agent 2 | `Q1`–`Q3` parse as BO3/qualifying; resolver returns no scoring rule | **PASS** |
| United Cup is outside AO 2027 scope | Parser keeps it `ATP_TOUR`/BO3; resolver returns BO3, never AO BO5 | **PASS** |
| January tournament discovery | Brisbane, Hong Kong, Adelaide, Auckland, Australian Open parse with the expected formats/tiers | **PASS (parser)** |
| AO identity/round/surface/edition anomalies | Historical census: 128 AO 2026 BO3 rows, split editions 2248/2249, NULL surface/end date, 40 QF flag rows, 115 stripped qualifying labels | **PASS (measured, not rewritten)** |
| 2026 AO correction | No historical rewrite without the official draw | **BLOCKED** |
| Ingestion → Agent 2 → Manager → publication → settlement | Isolated rehearsal, BO5 persisted through every boundary | **PASS (synthetic)** |
| Rescheduling | Append-only version rehearsal; original start and PIT retained; guard still excludes inside the original deadline | **PASS** |
| Realistic Agent 2 support | Real stored history snapshot (58,179 observations); 356/356 stored AO main-draw pairings above the support gates; synthetic 2027 pairing `PREDICTED` at 0.426741 vs cold-start `ABSTAINED` | **PASS (support condition only)** |
| Runner compatibility | PostgreSQL full-slate BO5 regression | **PASS locally; CI at head required** |
| Dashboard compatibility | Model Picks read model has no tournament/season filter and reads the same Manager/prediction/version tables | **PASS (structural)** |
| January operational rehearsal | Synthetic fixture only; no real January provider slate | **CONDITIONAL** |
| Independent official census/denominator | No authorised complete 2027 export | **BLOCKED** |
| Original AO forecast cohort | Zero original AO prediction targets in stored runs | **BLOCKED** |
| Owner approval and deployment | Not requested | **BLOCKED** |

## Operational event and settlement matrix (January 2027)

| January item | Current implementation / evidence | Acceptance status |
|---|---|---|
| Tournament classification | AO 2027 parser enforces `GRAND_SLAM`; other January events retain their own tier | **PASS (parser)** |
| Men's singles eligibility | `ATP_MAIN` men's singles is the only AO scope; women/doubles/ITF/junior tokens are rejected | **PASS** |
| Qualifying draw | `Q1`-`Q3` parse as BO3/qualifying; Agent 2 has no scoring rule; A2 scope not enabled | **PASS (classification), NOT ENABLED (forecast)** |
| Main draw | `R128`-`F` parse as BO5/`GRAND_SLAM`/`HARD` | **PASS** |
| BO3 and BO5 formats | Explicit scoring rules; no missing-format BO3 default for AO | **PASS** |
| Deciding-set tiebreak | BO5 decider TB10 at 6-6 for AO 2027 | **PASS** |
| Withdrawals | Provider status map covers `Cancelled`/`Postponed`; no dedicated withdrawal event type; unknown status fails closed | **PARTIAL / UNVERIFIED** |
| Lucky losers | Draw may expose `seed="LL"`, but entitlement is unverified and no two-snapshot diff is implemented | **BLOCKED** |
| Late replacements | Requires a draw diff/change feed; not implemented in this branch | **BLOCKED** |
| Rescheduling | Append-only version; original start and PIT retained; target guard excludes inside the deadline | **PASS** |
| Walkovers | Parsed as `WALKOVER`; provider-neutral settlement is `VOID` | **PASS (policy), bookmaker-specific grading NOT MODELLED** |
| Retirements | Parsed as `RETIRED`; provider-neutral settlement is `VOID` | **PASS (policy), bookmaker-specific grading NOT MODELLED** |
| Official sporting settlement | Synthetic completed-result settlement only; no independent 2027 official result feed | **CONDITIONAL** |
| Bookmaker-specific market settlement | `settlement/service.py` deliberately uses one provider-neutral rule: COMPLETED settles WON/LOST; RETIRED/WALKOVER/DEFAULTED are VOID; CANCELLED is CANCELLED. No bookmaker rule table or per-book grading exists | **BLOCKED / NOT IMPLEMENTED** |
| Result corrections | Result observations are append-only. An equivalent result preserves the committed settlement; a genuinely different derived status fails closed rather than rewriting history. No automatic official correction application | **PARTIAL** |
| Opening Week vs qualifying | Opening Week public activity is not treated as the qualifying schedule; qualifying remains a separate draw/scope | **PASS (scope document)** |
| Official 2027 regulations | General Slam/AO format verified; edition-specific 2027 rulebook not located | **CONDITIONAL** |
| Owner approval and deployment | Not requested | **BLOCKED** |

The bookmaker-specific settlement gap is material for any claim that a
particular bookmaker's retirement or walkover rule is reproduced. The current
policy is intentionally conservative and provider-neutral; it must not be
described as bookmaker-specific.

## January pipeline evidence

| Stage | Result |
|---|---|
| Discovery/parser | AO `R128` becomes `GRAND_SLAM` / `HARD` / BO5 / `Australian Open 2027`; qualifying and United Cup remain separate |
| Ingestion | Isolated local database persists the BO5 version; no production write |
| Agent 2 | Resolves `BO5_DECIDER_TB10_AT_6_6`; real-history support rehearsal produces a prediction; cold-start control abstains |
| Manager | Real synthetic-slate result is `NO_BET` / `TWO_OR_MORE_ABSTENTIONS` because A2/A3 lack history; a clearly labelled forced consensus is used only for downstream rehearsal |
| Publication | BET decision published with publication control enabled |
| Rescheduling | Second append-only version moves the start; original start/PIT retained |
| Settlement | Synthetic completed result settles one `WON` decision |
| Runner | Full-slate AO BO5 regression completes and keeps the format |
| Dashboard | Read model is tournament/season agnostic and uses `match_versions` PIT lateral |

## What the evidence does not show

- It is **not** a 2027 forecast, an accuracy result, a Brier/log-loss result or
  an ROI result.
- It does **not** prove the real 2027 draw, entry list, seedings, byes,
  qualifying format or schedule.
- It does **not** show official fixture coverage; the stored history is internal
  evidence, not a licensed complete export.
- The forced-consensus publication step is a plumbing test, not a Manager
  decision on an AO fixture.

## Release checklist

- [ ] Official 2027 edition-specific Grand Slam/AO regulations located, frozen
      and cited.
- [ ] Owner confirms the 2026 format carries forward if no 2027 document exists.
- [ ] Exact pushed head has green PostgreSQL foundation CI.
- [ ] Reviewed diff of the ingestion/resolver path against the deployed runner.
- [ ] Real January discovery dry-run when the 2027 provider slate is available
      (no paid calls without approval).
- [ ] Read-only audit of the real AO 2027 provider tournament IDs, aliases,
      rounds, flags, surface and versions.
- [ ] Independent archive and settlement parity for the January window.
- [ ] Dashboard check with a real issued AO pick (not synthetic).
- [ ] Rollback plan and one-command redeploy rehearsed.
- [ ] Owner approval and a controlled-release window.
- [ ] Post-release attendance/watchdog review after the first two AO days.

## Decision

**Do not release as an approved AO 2027 production scope yet.** The code is
fail-closed and the rehearsals pass, but the edition-specific regulation and a
real January slate are missing. No production change, purchase or forecast claim
is made by this report.

## 7 December commercial acceptance overlay (review-only)

Controlling roadmap: https://trello.com/c/wDK0Jshu ; consolidated record:
https://github.com/miiiigs/sports-edge-tennis/blob/e1e22fdc1c7ff109572eec78c89729d852787dd8/docs/research/JANUARY_READINESS_RECONCILIATION_20261207.md.
Inspected source head `bfc1fb5786cae710a4833c6a785a51ef5f7fd4a3`; exact-head CI
https://github.com/miiiigs/sports-edge-tennis/actions/runs/45956113752
reported **2472 passed in 115.15s**, no failures or skips reported, and dashboard wheel asset packaging passed. This is prior CI, not a new repository test run on December 7. A fresh isolated check of the exact copied pure settlement classifier (19 cases, 19 passed, 0 failed) covers both winners/sides, retired/walkover/defaulted with absent or present winner, cancelled, invalid winner/selection, postponed and withdrawn. It is not database, browser, provider or delivery acceptance. Repository checkout in the isolated environment was unavailable (GitHub DNS failure).

### Commercial gaps identified by source inspection

- `dashboard/aligned_model_picks.py`: Today and history share the aligned read model, selecting the earliest qualifying evaluation per match, including labelled A1+A2 wide-spread tracking cases even when Manager is NO_BET. The current-rule query is not evidence of actual first delivery. Do not call the reconstructed population an original issued receipt; retain original Manager audit history and independently witnessed deliveries separately.
- `dashboard/model_pick_history.py` selects latest terminal sporting truth, while `settlement/service.py` retains immutable financial settlement and raises on genuinely conflicting newer truth. A changed winner can therefore change displayed sporting W/L while financial settlement remains unchanged. This is a static source finding, not a reproduced production incident. Require explicit correction/conflict disclosure and independent reconciliation; never overwrite settlement.
- Cancelled sporting picks are displayed as VOID; wager settlement classifies CANCELLED separately. Require explicit reporting semantics and reconciliation rather than silently treating the two ledgers as identical.
- `validation/january_rehearsal.py` defines all_passed as PASS or BLOCKED; 12 of 13 scenarios passed, lucky-loser remains blocked. Do not use exit 0 as full commercial acceptance. The earlier AO pipeline used forced consensus solely for downstream plumbing.
- No Telegram implementation path was located in the inspected PR389 tree or default-branch code search. PR394 already owns inactive immutable first-issue and append-only delivery/receipt work; do not duplicate it. Identify actual Telegram publisher, queue, message receipts and approved destination before parity testing.
- PR451 owns dashboard offer containment, base/today/value templates and publication; PR456 owns runner and overlapping API-Tennis source/publication. Coordinate changes instead of modifying their branches. Existing mobile layout and owner-auth tests are not device/browser or subscriber-entitlement acceptance.
- Existing provider-neutral settlement cannot substantiate bookmaker-specific financial returns for retirements/walkovers. Keep model accuracy distinct from actual wager accounting; verify bookmaker rules and original obtainable prices/stakes, fees and void/cancel denominators before commercial claims.

### December 22 and December 28 scenario matrix

All listed gates require the integrated candidate SHA, immutable fixture/pick IDs, original cutoff, source evidence, expected and observed result, test/receipt link and reviewer. PASS at a component is not PASS for integrated acceptance. UNKNOWN/BLOCKED must not count as pass.

| ID | December 22 integrated isolated acceptance | December 28 release evidence | Owner / dependency |
|---|---|---|---|
| C01 | ATP/Ch main draw BO3, AO men's main draw BO5 and TB10; qualifying BO3 excluded from product | Authoritative edition rules and licensed actual roster reconciled; no misclassification | PR389 + acquisition |
| C02 | Three agent outcomes including abstention -> genuine Manager selection/rejection -> displayed Model Pick; no forced votes | Two witnessed complete cases; original run/policy/target receipts | Science + PR456 + PR394 |
| C03 | Missing/duplicate/reversed identity/late fixtures, no-run vs no-eligible vs incomplete slate | Independent denominator and three-slot acquisition evidence; no unexplained disappearance | Acquisition + PR456 |
| C04 | Same fixture selected repeatedly, revised side/probability, degraded next run; original immutable and visible, revisions labelled | First-issued archive and Today/history/delivery ID parity, zero unexplained missing/duplicate issues | PR394 + product |
| C05 | Tracking-only wide spread vs Manager consensus vs market-qualified offer; no false promotion | Product wording and signed-off primary Model Picks definition; separate actual-issued and aligned totals | Product + science + PR451 |
| C06 | Fresh/stale/suspended/reopened offers, pending commit, late receipts, HALT/restart | PR451/456 runtime acceptance, zero unauthorized publications and queued sends | PR451 + PR456 + PR394 |
| C07 | Normal W/L, winnerless walkover, retirement, default, cancellation, postponement; idempotent settlement | Independent sporting result and bookmaker-specific financial reconciliation, explicit policy/denominator | Settlement + acquisition |
| C08 | Withdrawal, replaced participant, lucky loser, late draw amendment, reschedule across local midnight; preserve original cutoff | Two authorized draw snapshots and source/version trace; no pick silently transfers to replacement | PR389 + acquisition |
| C09 | Equivalent result replay and changed winner/void correction; original receipt and settlement untouched, conflict surfaced | Approved append-only resolution and sporting vs financial ledger parity/disclosure | PR394 + settlement + product |
| C10 | Original vs aligned vs revised reporting, pending/void/cancel separated; actual and simulated net performance separated | Frozen cohort and independently reconciled actual returns/fees/price provenance, not retroactive reconstruction | Science + settlement + PR394 |
| C11 | Website + Telegram mock/sandbox transport: selection, issue time, price/status, result and correction parity; retries idempotent | Authorized isolated recipient, actual delivery receipts and no unsent duplicate backlog; no customer sends during QA | PR394 + Telegram owner (identify) + PR451 |
| C12 | Mobile narrow/wide viewport, keyboard, login/logout/expiry, unauthenticated API, errors and empty states | Device/browser captures; role/entitlement access verified, no false healthy or loss claims | Product + PR451 |
| C13 | Missed scheduler slot, supplier failure, DB outage, archive failure, settlement conflict and restart | Three-slot runtime evidence, alert/owner, recovery without loss or unsafe replay; full schema/zero-DDL and actual artifact/config rollback | PR456 + PR451 + PR394 |
| C14 | Timezone and original/revised/actual start, first-eligible cutoff boundary, January schedule and scope | January rehearsal manifest pinned to approved build/config before first eligible fixture; conditional Jan17 AO readiness | PR389 + orchestrator |

December 22 is integrated product/format acceptance; December 28 is independent operational go/no-go. January rehearsal requires approved isolated environment, lawful data/roster and result access, independent receipt destination, known account limits, frozen version/config/policies, operational owner, rollback and no queued customer sends. Preserve HALT and customer withdrawal until separate explicit authorization. No runtime, production, supplier, model policy or historical evidence change made by this overlay.
