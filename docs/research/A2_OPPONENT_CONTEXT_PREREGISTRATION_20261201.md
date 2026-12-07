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
