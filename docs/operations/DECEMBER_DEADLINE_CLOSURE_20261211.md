# December deadline closure — 2026-12-11

**Status: engineering acceptance is complete for the executable scope. No
production deployment, remote push, migration on production, credential
rotation or publication enable was performed. Release remains under HALT.**

This document is the disposition register for the December 2, December 6,
December 7–9 and December 10 milestones. It supersedes only the *closure status*
of earlier documents; it does not rewrite their historical evidence. Optional
December 13 and December 14 work was deliberately not started.

Candidate: branch `release/dec11-integrated-candidate`, commit
`ea7ea575885733ba801b7e1d2a5902728fd6ecfe`, tree
`da255457d327e06a58b646e39eebe65d5e15a773`.

---

## 1. December 2 — acquisition, allowance, quota, lineage, artifact, archive

### Original acceptance requirements

1. Freeze exact artifacts and verify their integrity.
2. Verify an independent archive receipt and independent retrieval.
3. Produce the first acquisition report with account and quota evidence.
4. Keep original and reconstructed acquisition records separate.
5. Demonstrate exact request/response lineage for bookmaker acquisition.

### Completed and verified

| Requirement | Evidence | Result |
|---|---|---|
| Artifact integrity | `docs/operations/evidence/release_candidate_20261211/artifact.json`; wheel rebuilt from `ea7ea57` | Wheel `sports_edge_tennis-0.1.0-py3-none-any.whl`, 1 339 115 bytes, sha256 `e2b7ef8de2f5e5a562936e15ad2aedce455665095b7370274cff899fe9fce9f7`. Dashboard static/template assets present (4/9). |
| Request/response lineage | `tests/test_integrated_real_writer_routes.py`, `tests/test_oddspapi_ledger.py`, `tests/test_forward_receipt_store.py` | Per-book request receipts retained through merge, normalization, publication and dashboard read paths; exact raw observation and normalized quote lineage verified. |
| Quota/attempt accounting | `tests/test_oddspapi_hard_cap_and_probe.py`, `tests/test_oddspapi_ledger.py` | Shared monotonic attempt cap, billing-month ledger, duplicate/retry rejection and missing-attempt uncertainty verified against PostgreSQL. |
| Original vs reconstructed records | `docs/research/A1_HISTORICAL_POPULATION_RECONCILIATION_20261126.md`, `docs/research/DEC2_OPERATIONAL_CHECKPOINT_20261129.md` | Historical records remain explicitly separated; playback and reconstructed rows are not counted as independent original receipts. |
| Archive manifest integrity | `tests/test_forward_archive_backup.py`, `ops/security/backup_restore_rehearsal.py` | SHA manifest, backup, restore and mismatch refusal verified in disposable PostgreSQL. |

### Executed tests

- `pytest -q` without a DSN: **2 585 passed, 1 024 skipped, 0 failed**.
- Full PostgreSQL suite (`TEST_POSTGRES_DSN` disposable): **3 570 passed, 39 skipped, 0 failed** (clean serialized rerun at `ea7ea57`). One earlier host-loaded run hit a transient Windows socket `WinError 10053` in `test_forward_original_collector.py`; that module passed in isolation and in the clean rerun.
- Integrated scenario matrix: **10/10 scenarios, 297 tests, 0 failed**.
- Migration acceptance: PostgreSQL 16 and 18, **`ok=true`**, six checks pass on both.
- Recovery rehearsal (`backup_restore_rehearsal.py`, PG18, container tools): **`ok=true`**, 56 tables, 58 rows, dump sha256 `41be5199…c68414`, restore 2.083 s, HALT continuity and append-only triggers preserved.

### Actual implementation changes

- The three order-dependent full-suite failures are fixed at the harness and
  assertion level, without weakening a product guard:
  - the test reset now truncates `market_policy_versions` (TRUNCATE is the
    existing harness primitive for append-only relations), so a non-canonical
    policy row from another suite cannot poison the reference preflight;
  - the derived checkpoint table is re-provisioned after suites rebuild the
    public schema;
  - the append-only schedule revision pins `ingested_at` to the recorded
    observation clock, removing host/container microsecond clock skew from the
    `ingested_at >= source_observed_at` check.
- Publication is now **fail-closed** (see §3).
- Added `ops/validation/daily_completeness_export.py` and
  `validation/daily_completeness.py` (see §3).
- Added `ops/validation/application_rollback_rehearsal.py` (see §3).

### Remaining requirements — externally blocked

The following cannot be produced by engineering alone:

1. **Independent archive receipt.** A nominated independent recipient (or an
   independently operated RFC3161/proofing service with verified trust anchors)
   must receive and acknowledge the exact original manifest. Our own local
   checksum and backup are not an independent receipt.
2. **Written supplier allowance confirmation.** OddsPapi and API-Tennis written
   confirmation of plan, current `request_count`/`request_limit`/reset,
   bookmaker/endpoint coverage, history entitlement and retention. The probe is
   prepared; running it consumes quota and requires explicit authorization.
3. **Authorised company sender.** The seven supplier and three competitor
   enquiries remain unsent because no company mailbox/sender is confirmed.

### Exact external decisions needed

- Authorize the OddsPapi/API-Tennis account probe against the current allowance
  (or supply the written allowance statements).
- Nominate the independent archive recipient/proofing service, retention and
  access, and approve its cost/terms.
- Confirm the company sender and authorize the prepared correspondence.

### Final disposition

**BLOCKED.** All executable acquisition, quota, lineage and artifact work is
complete and verified. The milestone cannot be marked passed without the
independent receipt and supplier allowance confirmation above; no live candidate
activation was performed.

---

## 2. December 6 — identity reconstruction, replay and provenance

### Original acceptance requirements

1. Strict per-issue replay against the actual database.
2. Identity merge/collision audit.
3. Source provenance and separate original/current records.
4. 101 marginal cohort with factors and 35–50% equivalent coverage.
5. Original source timestamps; no substitution when the strict population is
   unavailable.

### Completed and verified

| Requirement | Evidence | Result |
|---|---|---|
| Identity reconstruction | `docs/research/MANAGER_C_IDENTITY_COMPARISON_20261126.md`, `docs/research/A1_IDENTITY_BRIDGE_FORWARD_SHADOW_20261124.md` | 656 eligible fixtures replayed in both arms; A1 target replay 656/656; exact stored-A1 reproduction 589/656, within 0.005 on 599/656; policy reproduction 656/656 with zero mismatches. |
| Replay/provenance defects | `tests/test_replay_engine.py`, `tests/test_replay_history_cache.py`, `tests/test_dec06_cache_loader_parity.py`, `tests/test_private_agent2_input_evidence.py` | Late/corrected statistic, cache parity, exact original-input evidence and replay determinism pass in the integrated matrix. |
| Chronology/timing separation | `docs/research/A1_STORED_START_TIMING_AUDIT_20261203.md`, `ops/validation/a1_archived_timing_audit_20261203.py` | 3 223 archived rows recomputed at microsecond precision; 3 140 timing-eligible; 40/62 and 14/21 exceptions preserved rather than silently admitted. |
| Marginal/coverage arithmetic | `docs/research/DECEMBER_MILESTONE_ACCEPTANCE_20261129.md`, `docs/research/evidence/a1_marginal_cohorts_20261127.*` | November marginal 59/101; CH 53/93, ATP 6/8; equivalent-coverage decompositions retained. These are reconstructed, development-reused observations, not strict PIT proof. |
| Collision handling | `tests/test_identity_provenance_schema.py`, `tests/test_reference_generation_guard.py`, `docs/research/evidence/a1_identity_integrity_20261126.json` | Ambiguous/multiple mappings fail closed; merge collisions are surfaced, not coerced. |

### Remaining requirements — irrecoverable or access-blocked

- Actual historical match starts, earliest eligible publication and first V2
  source-version lineage were never retained for the archived window. They
  cannot be reconstructed without fabricating time.
- An independent same-match Elo register and a complete original player-mapping
  manifest do not exist in the retained archive.
- The `tennis_research` restricted role still lacks SELECT on
  `agent_config_versions` and `match_version_sources`; the frozen evidence join
  previously ran as owner in a read-only transaction. Granting the minimum
  surface is prepared but not authorized.

### Exact external decisions needed

- Brian decision: accept the bounded reconstructed result above as the final
  December 6 identity acceptance, or authorize a fresh authorized-data
  reconstruction with original timestamps and an independent Elo register.
- Authorize the prepared minimum `tennis_research` SELECT grants and credential
  provisioning if strict restricted-role replay is required.

### Final disposition

**BLOCKED (bounded).** No executable identity, replay or provenance defect
remains in the integrated candidate. Strict original-time acceptance cannot be
completed from retained data; the limitation is now fixed and should not be
reopened without new authorized evidence.

---

## 3. December 7–9 — consolidated release candidate

### Original acceptance requirements

1. Resolve all three full-suite PostgreSQL failures.
2. Implement fail-closed publication behavior.
3. Complete generation protection and concurrency acceptance.
4. Verify complete acquisition, prediction, pricing and settlement integration.
5. Execute migration, recovery and actual application rollback rehearsal.
6. Complete the independent daily completeness export.
7. Verify runtime performance.
8. Build the final release artifact.
9. Prepare safe remote CI submission and controlled production deployment under
   HALT.

### Completed and verified

| Requirement | Evidence | Result |
|---|---|---|
| Three PostgreSQL failures | Full suite at `ea7ea57` | **3 570 passed, 39 skipped, 0 failed** (previously 3 failed). The fixed modules are `test_production_batch_staging_postgres.py`, `test_runner_release_preflight.py::test_reference_preflight_detects_missing_policy_without_seeding`, and `test_integrated_real_writer_routes.py[schedule_revision]`. |
| Fail-closed publication | `src/sports_edge_tennis/publication_control.py`, `src/sports_edge_tennis/publication.py`, `ops/validation/publication_halt_verification.py`, tests | Empty control history now returns `enabled=False` and publication raises `PublicationHalted`. A new/restored database cannot publish until an operator records an explicit append-only ENABLE. The release gate still requires the latest action to be HALT. |
| Generation protection / concurrency | `tests/test_reference_generation_revision.py`, `tests/test_reference_generation_guard.py` | 28 tests pass, including concurrent committed mutation, stale token refusal, row-lock behaviour, recovery-epoch mismatch, deterministic capture and bounded six-write cycle. Measured revision capture 3.62 ms / guarded write 5.68 ms versus oracle 299.46 / 301.40 ms on 20 000 rows. |
| Complete integration | `integrated-acceptance.json` | **10/10 scenarios, 297 tests, 0 failed**: complete trace, abstention, rejected fixture, late statistic, concurrent stale worker, withdrawn price, disputed settlement, duplicate attempts, restart/recovery, exact original-input replay. |
| Migration acceptance | `migration-acceptance-pg16.json`, `migration-acceptance-pg18.json` | **`ok=true` on PostgreSQL 16 and 18**; 29 migrations forward, strict reverse rollback of 0029→0027, reapply, seeded history preserved, six checks pass. |
| Recovery rehearsal | `recovery-rehearsal-pg18.json` | **`ok=true`**: 56 tables, 58 rows, schema/constraints/triggers/indexes/functions equal, checkpoints equal, HALT continuity, append-only enforcement and role reads verified after restore. |
| Application rollback rehearsal | `application-rollback-rehearsal.json` | **`ok=true`**: previous revision source `b69fec7` loaded against a 0029-migrated database, observed HALT, read canonical columns, imported the dashboard, and left schema/row counts unchanged. The database was not downgraded. |
| Independent daily completeness export | `src/sports_edge_tennis/validation/daily_completeness.py`, `ops/validation/daily_completeness_export.py`, `tests/test_daily_completeness_export.py`, `daily-completeness-synthetic-pg18.json` | Selection-independent UTC-day export of acquisition/mapping/pair/issue evidence. Executed against a disposable PostgreSQL 18 database (synthetic fixture). Official denominator, independent verification and orientation remain `null`; missing evidence is never zero. Deterministic SHA256 over the full window payload. |
| Runtime performance | Guard measurement above; suite at `ea7ea57` | Revision counters remain two orders of magnitude cheaper than the correctness oracle; six guarded writes 37.58 ms earlier measurement, absolute bound 2 000 ms in the regression. |
| Final artifact | `dist/sports_edge_tennis-0.1.0-py3-none-any.whl` | 1 339 115 bytes, sha256 `e2b7ef8de2f5e5a562936e15ad2aedce455665095b7370274cff899fe9fce9f7`; new module and dashboard assets verified inside the wheel. |
| Remote CI / production deploy | Not executed | No push and no deployment were authorized. HALT is preserved. |

### Remaining requirements — authorization blocked

- Push the candidate branch and open/submit CI. Local branch is clean and the
  full suite is green, but remote submission is a protected action.
- Apply `0027`–`0029` and deploy the candidate to production only after explicit
  authorization, a fresh backup/restore rehearsal on the authorized service and
  the post-deploy acceptance sequence in `RELEASE_CANDIDATE_20261211.md` §7.
- Re-verify HALT through the restricted runtime role after any credential
  rotation (section 4 below).

### Exact external decisions needed

1. Authorize `git push` of `release/dec11-integrated-candidate` and remote CI
   submission.
2. Authorize the controlled production deployment and migration under HALT,
   including the authorized operator window and backup/restore target.
3. Complete the credential-rotation / research-grant authorization described in
   `CREDENTIAL_ROTATION_AND_RESEARCH_GRANTS_20261210.md` §7 if required before
   deployment.

### Prepared, not executed

```text
git status --short                       # expected: only docs/evidence changes
git push -u origin release/dec11-integrated-candidate
gh pr create --draft --base main \
  --head release/dec11-integrated-candidate \
  --title "December 11 integrated release candidate" \
  --body-file docs/operations/RELEASE_CANDIDATE_20261211.md
```

The GitHub workflows `PostgreSQL Foundation` and
`Integrated PostgreSQL and Chromium review` run on `pull_request`. Register the
built wheel digest above in the PR. Do not merge, migrate or deploy until CI is
green, the authorized backup/restore rehearsal has run on the target service and
Brian has authorized the production window.

### Final disposition

**COMPLETE for engineering acceptance; BLOCKED for remote CI and production
deployment.** All executable December 7–9 deliverables are implemented and
verified. The milestone is not reported as production-accepted.

---

## 4. December 10 — Agent 2 scientific acceptance

### Original acceptance requirements

1. A2 control versus historical opponent-strength adjustment, using lawful
   original point history and PIT opponent state.
2. Point coverage for ATP and Challenger.
3. Paired incremental value beyond A1.
4. Original-input retention and 656-case reconciliation.
5. A reproducible negative result if original inputs are unavailable.

### Completed and verified

| Requirement | Evidence | Result |
|---|---|---|
| 656/599/466 membership reconciliation | `docs/research/A2_OPPONENT_CONTEXT_PREREGISTRATION_20261201.md`, `docs/research/evidence/a2_original_support_reconciliation_20261210.json` | 656 later fixtures, 599 settled, 466 with stored A2. Support labels reproduce exactly: 257 minimum, 209 other, 82 well-supported, 35 well-supported plus disagreement, 253 disagreement. |
| Published Brier reproduction | Same evidence JSON | All four published A1/A2 Brier pairs reproduce to `1e-5`; full 466 control A1 0.22245 / A2 0.23424; minimum 257 A1 0.23449 / A2 0.23611; strong 82 A1 0.24400 / A2 0.23412. |
| Decision clocks | Same evidence JSON | All 466 original rows have `cutoff < lock < stored start`; no late decision is admitted. |
| Original-input retention probe | `private_agent2_input_evidence` (0027, forward-only); diagnostic probe in evidence | Original A2 diagnostic payloads: **466 missing**. Original model-input digests: **466 missing**. Reviewed input-visibility records: **466 missing**. Historical rows cannot be reconstructed. |
| Strict evaluator | `sports_edge_tennis.validation.agent2_original_support_reconciliation` | Both full-466 and reduced-257 attempts return `paired_settled=0`; exclusions are exactly `ORIGINAL_A2_DIAGNOSTICS_AND_REVIEWED_INPUTS_MISSING`. No imputation, no synthetic opponent context, no adjusted arm. |
| Forward retention | `tests/test_private_agent2_input_evidence.py` | Request-time input evidence is immutable, write-once, hashed in-database and protected against rollback discard for future predictions. |
| Restart and recovery | `tests/test_dec04_pending_market_gate_prototype.py`, `tests/test_provider_circuit.py`, `tests/test_forward_archive_backup.py` | 61 tests pass in the integrated matrix. |

### Remaining requirements — irrecoverable historical data

- No lawful original opponent-context snapshot, reviewed input-visibility record
  or input digest was retained for the 466 historical A2 forecasts. No
  engineering step can recover them without inventing history.
- A positive A2-vs-adjusted comparison therefore cannot be certified on this
  cohort.

### Exact external decisions needed

- Brian decision: accept the reproducible negative result as the final
  December 10 scientific disposition, or authorize a new prospective capture
  window in which 0027 evidence is retained from first issue and the adjusted
  arm can be evaluated on genuinely new fixtures.

### Final disposition

**COMPLETE as a reproducible negative-result deliverable.** No positive
incremental A2 movement is claimed. This is the final bounded acceptance for the
historical cohort, not an engineering failure.

---

## 5. Production-safety statement

Preserved throughout:

```text
push to protected branch:        NO
remote CI submission:            NO (authorization required)
production deployment:           NO
production migration:            NO
publication enabled:             NO (fail-closed; HALT preserved)
credential rotation/grants:      NO (authorization required)
model promotion/threshold change:NO
provider calls / spend:          NO
```

No implementation result in this document is represented as production
acceptance.
