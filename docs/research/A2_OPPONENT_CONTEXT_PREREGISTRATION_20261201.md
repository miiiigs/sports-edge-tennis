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
