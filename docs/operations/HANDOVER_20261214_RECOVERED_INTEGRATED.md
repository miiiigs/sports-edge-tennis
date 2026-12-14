# Handover — recovered and integrated private candidate, 14 December 2026

Supersedes the 13–14 December handover for **this laptop's** state. The accepted
production revision is unchanged and HALT is preserved.

## 1. State at a glance

| Item | Value |
|---|---|
| Accepted production | `ff810f04d725fe7c98ddf246c6e847ad29778d84` — still deployed, HALT intact |
| Original private revision | `0b2df3be40dc77c8affb5f3c185e84ebb5022772` — **unrecoverable** (never pushed) |
| Original tree | `42fe4a756bb4dd6d2183a2a3efcf0c58e23649fe` — **not reproducible** (§3) |
| Reconstruction commit | `350f3fac` — new identity, parent `ff810f0`, tree `4a50719` |
| Provenance/evidence commit | `86f11dbd` |
| Integrated application commit | `a044ad64` |
| Schema-snapshot correction | `2513c873` |
| Harness isolation correction | `aef96bce` |
| Science, visibility, delivery corrections | `3aa5b29b` |
| Acquisition runtime seam | `e5e4a6a7` |
| Environment record commit | `f6290010` (docs-only over `a044ad64`) |
| Branch | `recovery/dec14-source-reconstruction` (no upstream, never pushed) |
| Environment | Windows 11, Ryzen 7 7445HS (6c/12t), 15.2 GB RAM, 124 GB free |
| Python | 3.13.14 venv, 36 installed packages recorded in `ENVIRONMENT_SNAPSHOT_20261214.json` |
| PostgreSQL | 18.7, isolated user-owned cluster, `127.0.0.1:55441`, SCRAM loopback, `tennis_test` + `tennis_rehearsal` |
| Docker | not installed and not needed — no test requires a container |

## 2. Baseline acceptance of the recovered tree (`86f11dbd`)

`pytest tests -q -rf` on the recovered revision:

```
1 failed, 3779 passed in 1227.76s (0:20:27)    3 780 collected, 0 skipped
FAILED tests/test_credential_rotation_rehearsal.py::
       test_rotation_accepts_new_and_rejects_old
```

The failure was a **real defect the historical skip was hiding**, not an
environment artefact. On `0b2df3b` this test was the known skip because that host
authenticated loopback with `trust`; this cluster uses SCRAM, so the test executed
and `verify_scram_login` raised instead of returning `False` for a rejected
credential. Fixed in `a044ad64`; the module now passes 4/4, including two new
controls (unknown role = rejection, unreachable server = raise).

Historical acceptance on `0b2df3b` (3 761 passed / 1 skipped / 0 failed) is
preserved as history and is **not** substituted for this run.

## 3. Source reconstruction and the tree difference

The handover ZIP is a `git archive` of `0b2df3b` — proven by its ZIP comment —
restricted to `src tests db ops Procfile pyproject.toml railway.toml README.md`.
`ops/validation/source_export_reconciliation_20261214.py` records:

```
archive_is_git_archive_of_claimed_commit             true
every_exported_path_present_in_recovered_tree        true   993/993
no_extra_file_inside_exported_scope                  true
every_exported_path_byte_identical                   true   992 raw + 1 LF canonicalisation
omissions_are_outside_the_archive_pathspec           true
recovered_tree_equals_original                       false
```

So the executable product is provably identical to the original commit; the 322
omitted paths (`docs/ specs/ research/ artifacts/ .github/` and root dotfiles) were
excluded by the export pathspec and are inherited unchanged from `ff810f0`. At
least one of them changed privately
(`docs/research/DEC13_INTEGRATED_RECONCILIATION_20261213.md`), so the root tree
cannot be reproduced and is not claimed. Details: `RECOVERY_PROVENANCE_20261214.md` §5.

Independent cross-check of the correction chain: applying the five hash-matched
Brian patches to a clean `ff810f0` reproduces the documented reference tree
`a0d3445…` **exactly**, and the 9 files touched only by those patches are
byte-identical in the recovered tree.

## 4. Application work delivered (`a044ad64`)

### 4.1 Two-sided offered-offer lifecycle, enforced in the real publication path

New module `src/sports_edge_tennis/odds/offer_lifecycle.py` plus migration
`0031_two_sided_offer_requirement` (opt-in policy flag `odds_two_sided_required`,
default `FALSE`) wired into `publish_new_bet_decision`.

The gap it closes is real, not theoretical: publication previously validated only
the **selected side** of the offered book. A decision could therefore publish
against a market that existed on one side only, or whose other side was suspended.

Enforced properties, all on persisted rows and with no new write path:

- both sides, same book, same market, same observation;
- market `OPEN` on both sides — a suspended latest observation never falls back to
  an older convenient one;
- non-crossed booksum, valid prices, policy staleness window;
- the decision's own book is what gets validated (no substitution of a better book);
- refusal reasons surface as `INCOMPLETE_PAIR`, `MARKET_SUSPENDED`, `STALE_MARKET`,
  `CROSSED_MARKET`, `INVALID_PRICE`, `EXPIRED`.

### 4.2 Delayed-receipt classification

`delayed_receipt_candidates` separates "the provider emitted this before the
decision but we stored it after" (recoverable research evidence, explicitly not
original-time evidence) from what the decision could actually see. Nothing is
promoted silently.

### 4.3 Credential verification fix

`verify_scram_login` now returns `False` only for authentication failures and
re-raises everything else, so a broken rehearsal can never look like a rejected
credential.

## 5. Measured results

### 5.1 Connected private journey (real services, isolated PostgreSQL 18.7)

`ops/validation/private_operational_journey_20261214.py`, Australian Open format
(`GRAND_SLAM`, best-of-five), policy with the two-sided requirement **enabled**:

| Stage | Result |
|---|---|
| Forecast | `run_full_slate` COMPLETED, run 1 |
| Manager | `CONSENSUS`, side 1, p = 0.5580505 |
| Pricing | `ADMISSIBLE`, 2.050000 on `JOURNEY_BOOK`, booksum 1.0141207, gate `PUBLICATION_ALLOWED` |
| Publication | decision 1 published at `2026-11-25T08:40+08`; second publish returned the same timestamp (no-op); 1 published row |
| Dashboard | same fixture/decision/price/book, tier `GRAND_SLAM` |
| Delivery | simulated `ConnectionError` before any byte; reconciled as absent; retry delivered 1 message; repeat delivery returned the same id; 0 duplicates |
| Settlement | `WON`; first insert 1, second 0 (idempotent) |
| Reporting | 1 decision, 1 settled, 1 won, rate 1.0 |
| **Bypass attempt: one-sided offer** | refused — `two-sided offered offer unavailable at publication: INCOMPLETE_PAIR` |
| **Bypass attempt: other side suspended** | refused — `… MARKET_SUSPENDED` |
| Published rows after both attempts | still 1 |

Both bypass attempts are structurally valid for every legacy check: selected side
`OPEN`, price equal to the decision price, inside the staleness window. They are
refused **only** by the new gate.

### 5.2 Australian Open integrated acceptance

Re-run after the change with the flag at its default:

| Case | Result |
|---|---|
| `consensus` | published exactly once, settlement `WON`, second settlement insert 0 |
| `abstention` | `NO_BET`, 0 decisions published, BET under a NO_BET parent refused by the DB |
| `halt` | genuine consensus under HALT raised and rolled back, 0 published |

### 5.3 18 December frozen comparison

See `docs/research/DEC18_FROZEN_MODEL_COMPARISON_20261214.md`.

| Arm | Issued | Graded | Correct | Accuracy |
|---|---:|---:|---:|---:|
| A1 surface Elo | 681 | 647 | 410 | 63.37% |
| A2 hierarchical Markov | 526 | 488 | 295 | 60.45% |
| Actual Manager | 138 | 128 | 82 | 64.06% |
| Simple overall Elo | — | — | — | unknown (no original ratings supplied) |

Brian's unchanged `manager_replay.py` reproduces the accepted P06 totals exactly
(681 / 675 / 138 / 126 / 81, added-removed-reversed 0/0/0, Brier and log-loss
delta 0.0). The prior per-tour split (42/96) is not reproducible; membership was
reconciled by canonical fixture id across 138 fixtures with **zero** tour
disagreements, and the discrepancy is recorded rather than forced.

### 5.4 Harness isolation defect found by the first integrated acceptance run

The first full run on `f6290010` produced **109 failed / 1 error**. Root cause was
not infrastructure:

1. the `0031` schema snapshot had been generated by inserting the `ALTER` after
   *every* `COMMIT;` in the copied dump, so applying it referenced
   `market_policy_versions` before migration `0008` created it;
2. that failure occurred inside one multi-statement transaction, leaving the
   fixture connection `INERROR`;
3. teardown's `_reset_db` then raised `InFailedSqlTransaction`, and the public
   schema was left empty;
4. every subsequent PostgreSQL test ran against an empty database.

Permanent corrections, not resets that hide the defect:

- `db/schema/0031_*.sql` is now the exact `\n\n` concatenation of all up
  migrations `0001..0031`, the same construction the `0030` snapshot uses
  (verified equal for `0001..0030`). `test_latest_cumulative_snapshot_matches_migrated_schema`
  now passes and is the guard that caught it.
- `tests/conftest.py`: `_reset_db` rolls back an aborted transaction before doing
  anything, and the `db` fixture verifies the migrated baseline exists, re-applying
  the manifest and emitting a `UserWarning` only when it does not. The failing test
  still fails; the next hundred no longer inherit an empty database.
- `tests/test_harness_isolation.py`: an ordered pair that drops the schema in one
  test and asserts the next receives a fully migrated one.
- `tests/test_two_sided_policy_migration_postgres.py`: `0031` upgrade, downgrade,
  re-upgrade, `FALSE` backfill of pre-existing rows, policy-loader round trip and
  dataclass default ? on a scratch database that is dropped afterwards.

### 5.5 Full acceptance on the accepted revision

`pytest tests -q -rf` on `aef96bce` (tree `163a39c8`), PostgreSQL 18.7, schema
rebuilt from a dropped `public` schema by the session fixture (`_reset_public_schema`
+ all 31 manifest migrations), i.e. a verified-clean database:

```
3816 passed, 1 warning in 1463.78s (0:24:23)
0 failed, 0 skipped, 3816 collected
```

The one warning is the new isolation guard firing exactly once, on the
deliberately destructive control in `tests/test_harness_isolation.py`. Log:
`full_suite_ACCEPTED_aef96bce.log`.

Historical context, kept separate: the recovered baseline at `86f11dbd` ran
3 779 passed / 1 failed / 0 skipped and the failure was fixed (`verify_scram_login`
raised instead of returning `False`). The first integrated run on `f6290010`
failed 109/1 and its root cause is documented in ?5.4. Neither is presented as
acceptance.

Release artifacts are regenerated from this revision: see
`release/attestation.json` in the handover ZIP.

## 6. Safety posture

- No push, force-push, branch deletion or merge.
- No deployment, no Railway change, no production migration.
- No production read or write; no production credential retrieved or reused.
- No publication, supplier/sportsbook traffic or spend.
- No credential rotation executed — prepared only.
- Production `ff810f0` and HALT untouched.

## 7. Blockers

See `REMAINING_EXTERNAL_REQUIREMENTS_20261214.md`: production rotation authority,
hosted start/stop + migration authority, one authorised forward fixture for C48,
competitor evidence for P08, and the missing original rating/receipt/dump data
(kept unknown).


## 8. Hardening round 2 (after the 3 816 acceptance)

| Change | Evidence |
|---|---|
| Frozen comparison corrected and generated from machine output | `DEC18_FROZEN_MODEL_COMPARISON_20261214.md`; `--check` guards |
| Customer visibility split `WITHHELD / PUBLISHED / DELIVERED / SETTLED` | `tests/test_dashboard_visibility_postgres.py` (4 tests) |
| Acknowledgment-loss delivery across restart and concurrency | `tests/test_ambiguous_delivery_postgres.py` (3 tests) |
| Injectable acquisition runtime, disabled by default | `src/.../live/acquisition_runtime.py`, `tests/test_acquisition_runtime.py` (8 tests) |
| Authorization matrix | `AUTHORIZATION_MATRIX_20261214.md` |

### 8.1 Scientific correction

The earlier table used the outcome-bearing population (647 graded, A1 410). The
independently reproduced figures (401/629) use `COMPLETED` only. The difference is
exactly the 18 outcome-bearing-but-not-completed grades (15 `RETIRED` + 3 `WALKOVER`),
of which 9 were A1 correct. Both populations are now reported separately, and a
methodological bug was fixed: equal-selection ranking no longer filters on grading
availability. Corrected equal-selection result: A1 96/127 (75.59%), A2 85/126
(67.46%), Manager 82/128 (64.06%).

### 8.2 Customer visibility

`MarketDecisionView.visibility` distinguishes WITHHELD / PUBLISHED / DELIVERED /
SETTLED and exposes `customer_visible`. `get_issued_market_decisions` defaults to
`include_withheld=False`, so an unpublished decision cannot appear in the actionable
Value path; operator diagnostics opt in and still see it labelled WITHHELD.

### 8.3 Acknowledgment loss

The transport writes to the isolated sink and then raises. The uncertainty marker is
committed before the send and survives restart; a reconciled delivery is recorded
without a resend; no-evidence uncertainty fails closed; two workers cannot both
claim.

### 8.4 Acquisition runtime

The production hook is already bound through `--preissue-manifest` (authorised
path). The new module provides the dependency-injection seam with supplier
execution **disabled by default**, fixture inputs read from the database, budget and
tournament deduplication reused, and supplier failures downgraded to
`PROVIDER_ERROR` rather than aborting a cycle. No production path changed.
