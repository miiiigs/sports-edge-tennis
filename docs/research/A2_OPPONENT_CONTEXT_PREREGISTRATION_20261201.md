# December 10 — Agent 2 opponent-context experiment V1

Research-only candidate; no production integration. Freeze existing A1 predictions, thresholds, A2 control, minimum history gates, shrinkage constants and Markov scoring. Do not use historical outcomes from the target or later data to estimate opponent strength. Existing A2 adjusts the target matchup but does not explicitly standardize prior point results for prior opponent quality. The candidate standardizes historical point rates using pre-match opponent serve/return and contemporaneous population context as fixed log-odds offsets in the binomial likelihood; existing shrinkage pseudo-counts remain. No new hyperparameters fitted. It rejects missing or late context, non-finite rates, incomplete history IDs or point totals, and does not expand control coverage. Reference strings require actual independent rights/provenance review; passing these checks is not such verification.

## Frozen experimental comparisons

1. Existing A2 on unchanged request and exact history.
2. Opponent-adjusted A2 on identical fixture, history and scoring rules.
3. Frozen corrected A1 on the common support.
4. Equal-weight A1 + control A2 and A1 + adjusted A2, fixed before inspecting outcomes. Compare both blends against A1 alone and each other. No changes to production Manager or A1 thresholds.

Record exact target prediction IDs, player orientation, run and model hashes, chronological source and feature visibility, history IDs, support and exclusions; source-specific rights and evidence manifest. Require lawful inputs and exact original-cutoff reconstruction; if not available, report no strict result and reason, not proxy data. Report settled/pending/void, full eligible denominator, overlap, per-tour and surface coverage, accuracy, Brier, log loss, calibration, paired tournament/day-block uncertainty. Separate already-inspected historical research from prospective validation. No threshold tuning on evaluated fixtures, no claim of sustainable accuracy or profitability.

This implementation has no real opponent-strength data loader or approved training/validation dataset. Synthetic regression only. Next: recover exact lawful point-in-time historical opponent rate inputs, run paired evaluation and quantify missingness. Any alternate context method needs separately versioned preregistration before evaluating.

## Original participation acceptance

The strict `run_bound` entrypoint now requires the original persisted A2 status and source reference on each target. Use the original prediction row's `prediction_status`, `abstain_reason_code` and exact prediction/run ID, not the presence of a reconstructed probability. Predicted, abstained and unknown are counted independently of A1 binding and five-arm scoring; missing fixture rows remain unknown. Legacy abstentions may have a null reason (record as unknown reason, never infer). The per-fixture status census is for private operator review; an asserted source reference is not independent verification. Reconcile the reported 2,216 predicted and 1,007 abstained against the exact frozen register, report discrepancies, and do not equate this historical cohort with independently eligible commercial coverage. Legacy `run_frozen` retains its previous behavior.

Use `load_original_a2_records(conn, anchors)` for the exact original same-run database join in a read-only transaction. Extract each anchor as (prediction_id, match_id, prediction_run_id, as_of, prediction_created_at) from the hash-verified frozen A1 CSV; no later A1 or A2 rows may be substituted. The result retains raw stored selection side/probability representation and counts unknown anchors/rows/cutoffs separately. It is a participation census, not feature reconstruction or commercial proof. Keep the returned records private, and verify probability orientation before constructing `FrozenTarget.original_a2_p1`.


## Local execution (pinned A1 participation census)

From the repository root at the reviewed PR444 revision, first run offline:

`python -m sports_edge_tennis.validation.agent2_original_a1_binding`

This validates the exact retained A1 archive hash and 3,223 anchor rows without touching the database. The authorized operator may then securely set the dedicated `BRAZZY_A2_READONLY_DSN` environment variable (never paste its value into logs, chat or commands) and execute:

`python -m sports_edge_tennis.validation.agent2_original_a1_binding --execute-read-only`

The default output is aggregate-only. If permitted, append `--private-output <new-access-controlled-local-path>` for the original stored records; existing paths are rejected. A repeatable-read read-only transaction and explicit rollback are enforced. This is the retained A1 population's same-run A2 participation census, not the independently frozen A2 experiment membership or evidence of original feature visibility, source rights, or model improvement. No supplier traffic or production policy changes. Do not rerun earlier schema probes merely to substitute for missing original inputs.

The 7 December CLI initially pinned a digest from an operator handover that did not match the committed bytes. Exact Git blob `59b7be92c47b68f58b783254d46480cd4518a428`, 2,236,243 bytes, has SHA-256 `0b662ad741b6555f4f0a8aa34c248c3ab013f71dd5ef8783df66478cb5fe0d34` (independently decoded from the repository binary response). Use these exact LF bytes, not a translated Windows checkout or another archive. A differently hashed private file must not be silently substituted. The mismatch regression is retained.


## December 7 — operator-reported actual stored participation census

Operator executed the exact previously green head `a3b2ad1519e629ee7a5c4ff923550d4fdbb0c55d` in a detached local worktree. Offline preflight and aggregate-only repeatable-read read-only census exited 0; no private rows exported, no writes reported. Membership SHA-256 `ff2eedff2c00145b50d1a19c3aaa0e115b2295d6bb0e6f87a3e76b97de4ae628`. Same-run status: 3,223 eligible archive anchors, 2,216 predicted, 1,007 abstained, zero unknown/inconsistent. Abstentions: unknown legacy reason 437, insufficient history 349, unknown surface 168, unsupported/unknown 51, insufficient point history 2. Local focused tests 13 passed, 1 skipped. These are operator-reported results, not independently rerun by the orchestrator. This resolves the stored-count reconciliation only, not independent eligibility, feature visibility, source rights or five-arm scores. No promotion.

Material access deviation: the dedicated DSN/role was absent; the operator used the existing owner login within a read-only transaction. The stored census remains evidence with that limitation, requiring owner ratification. Future CLI execution requires a direct restricted login with read privileges and no write privileges on public.predictions; these are necessary sentinels, not full role-equivalence proof. Do not repeat the census merely to produce another report; rerun only for required restricted-role acceptance or genuinely new evidence. Canonical LF checkout is enforced for the one pinned CSV using path-specific Git attributes; no archive bytes are changed. Original feature snapshots, exact independent experiment membership, orientation/provenance and lawful original opponent context remain missing. December 10 strict comparison remains open.


## December 8 — offline reviewed-input execution

The existing five-arm strict evaluator now has a hash-bound CLI. The operator supplies an independently frozen fixture membership digest and the exact reviewed private input bytes digest. Manifest version `A2_REVIEWED_EXPERIMENT_MANIFEST_V1` has six top-level fields: `version`, `expected_fixture_ids`, `freeze_reference`, `targets` (FrozenTarget records), `original_a1` (OriginalA1 records), and `reviewed_inputs` (ReviewedInput records with nested PredictionRequest and OpponentHistory records). ISO 8601 timezone-aware clocks; Decimal probabilities as strings; scoring-rule enum values as strings. Duplicate JSON keys and evidence IDs are rejected. Missing evidence stays excluded from the common support, not imputed.

`python -m sports_edge_tennis.validation.agent2_reviewed_experiment_cli --manifest <private-reviewed-json> --sha256 <externally-recorded-bytes-digest> --membership-sha256 <external-frozen-membership-digest>`

Stdout is aggregate-only; no private input or per-fixture status census is emitted. Hash consistency is not proof of rights, external freezing or original visibility. No source access, model activation, or real five-arm result is claimed. Do not commit private manifests. Existing missing lawful original inputs remain the critical dependency.


## Shared-history identity integrity

The shadow evaluator also validates the intersection of the two reviewed player histories. The same canonical historical match must identify reciprocal opponents, the same surface and start, and complementary serve/return point counts. Matching each player's marginal totals alone is insufficient to demonstrate coherent match-level evidence. An inconsistent shared record excludes the reviewed input; no repair, imputation or widened support is performed. Non-overlapping history is unchanged. This is an integrity gate for the existing frozen experiment, not a change in opponent-strength estimation, thresholds or production scoring. Synthetic tests only; actual lawful original-time context and external review remain required.


## December 10 — original 466 reconciliation execution against stored records

Executed from branch `review/dec04-a2-original-control-binding` at `f8fb0e1a7b926a7514426c4e3df6b546571f9a59` with the authorised read-only database and the committed archives. The durable runner is `ops/validation/a2_original_support_reconciliation_exec_20261210.py`; aggregate evidence is `docs/research/evidence/a2_original_support_reconciliation_20261210.json` (SHA-256 `71eef2c8171435a6ff6130d4fa94f61e8486021ffd3853ee29a09e1738b9b433`). Per-row outputs remain private and are not committed.

**Access.** PostgreSQL 18.6 `railway`, repeatable-read read-only transaction (`transaction_read_only=on`), no writes, migrations, deployments, provider calls, spending or promotion. The `tennis_research` role is SELECT-only on `public.predictions` (INSERT false) but lacks SELECT on `agent_config_versions` and `match_version_sources`. The frozen evidence join therefore ran as the authorised owner inside the read-only transaction; this is a recorded access deviation, not role-equivalence proof. HALT observed as the single `publication_control_events` row (action `HALT`, operator, 2026-12-02) and preserved unchanged.

**Recovered cohort.** Re-derived from stored original first-issue rows over the frozen 2026-10-15 to 2026-11-21 window at `2026-11-21T03:30:00Z`: 656 later fixtures, 599 settled, 466 with a stored A2 forecast, 133 without. The published support labels reproduce exactly: `MET_OLD_MINIMUM` 257, `OTHER` 209, well-supported 82, well-supported plus substantial disagreement 35, substantial disagreement 253. All four published category Brier pairs reproduce to `1e-5`: minimum 257 A1 0.23449 / A2 0.23611; well-supported 82 A1 0.24400 / A2 0.23412; disagreement 253 A1 0.22018 / A2 0.23590; well-supported plus disagreement 35 A1 0.25563 / A2 0.23213. Counts and scores are not an independently attested membership manifest.

**Member digests.** Match IDs `d08d2c81a6627fe06a02b5bb0b60038fa588701bf7d352fefa2e167fc98d8f5c`; prediction IDs `e993eff5c3489300c2c3418e14ee8a4d91578c5d602ac9808634915991a951b3`; match-version IDs are recorded in the evidence file. Roster SHA-256 `70839b5f8362901cbe0fb92938b85333972bd3eba779b980a59a045b87a02388`.

**Unchanged zero-adjustment control.** On the 466 common fixtures the stored A1 arm scores accuracy 0.62661 / Brier 0.22245 and the stored A2 control scores accuracy 0.60300 / Brier 0.23424. Every one of the 466 has `cutoff <= prediction_locked_at < match_start_at`. No adjustment is applied in this verification.

**Strict module execution.** `sports_edge_tennis.validation.agent2_original_support_reconciliation` exited 0 with 466 located, 0 unlocated, `original_membership_counts_complete=true`, `independent_provenance_verified=false`, strong 82/82 and strong-disagreement 35/35. The actual movement matrix is:

| Original label | PASS | FAIL | UNKNOWN |
|---|---:|---:|---:|
| `MET_OLD_MINIMUM` | 0 | 0 | 257 |
| `OTHER` | 0 | 0 | 209 |
| `UNKNOWN` | 0 | 0 | 0 |

Reason for every row: `ORIGINAL_ANCHOR_INCOMPLETE`. No movement can be certified.

**Remaining irrecoverable records.** All 466 original A2 diagnostic payloads are absent: no `prediction_feature_snapshots` table and no diagnostic/payload column on `predictions`, `prediction_runs` or `prediction_run_targets`; repository log/evidence archives contain no `AGENT_DIAGNOSTIC`/`a2_usable` rows for this cohort and Railway retains no November deployment logs. All 466 original model-input digests are absent. All 466 reviewed input-visibility records and all 466 lawful original opponent-context records are absent. The independent original membership manifest is absent. The archived 257/209 labels were derived with a `sum(return_points_won)` proxy; that proxy was not substituted into the strict module.

**Full and reduced experiment attempts.** The preregistered five-arm evaluator was executed on the full 466 and the reduced 257 minimum-supported set. Both returned 0 paired settled fixtures (466/466 and 257/257 excluded as `ORIGINAL_A2_DIAGNOSTICS_AND_REVIEWED_INPUTS_MISSING`). No adjusted arm, reviewed input or lawful opponent context exists, so no full or reduced opponent-strength result is claimed and no reconstructed input was used.

**CI and safety.** PR444 head `f8fb0e1` is green on PostgreSQL Foundation, Windows archive portability and GitGuardian; local full suite after LF normalization is 2,441 passed, 860 skipped. PR416 head `bc19e15` is green on the same checks; local full suite is 2,357 passed, 830 skipped. The intermediate PR444 failures at `f4c3f18` and `e216cd6` were superseded by `f8fb0e1` and are not reproducible at head. Two local-only failures were CRLF checkout artifacts: the committed Git blobs match the expected hashes and disappear in an LF checkout. HALT is unchanged; no production deployment, database mutation, supplier spend or model promotion occurred.
