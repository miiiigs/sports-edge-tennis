# Permanent research and negative-result register V1 — 29 November 2026

Independent sources motivate experiments, not verified commercial performance. Do not copy third-party data/code without checking rights. All research candidates stay inactive. Register preserves negative and inconclusive results and a reason for revisiting; append new version rather than deleting old outcomes.

| ID | Source and evidence class | Finding / implication | Decision and revisit condition |
|---|---|---|---|
| EXT01 | Kovalchik 2016, https://doi.org/10.1515/jqas-2015-0059 (peer-reviewed, 2,395 ATP 2014 matches) | Career-to-date history improved lower-ranked players' Elo accuracy 59% to 64%; not the same as Challenger proof | Authorized results-history ablation before extra features |
| EXT02 | Market Efficiency Lab, https://github.com/Volodymyr4K/market-efficiency-lab/blob/main/sports/tennis/docs/RESULTS.md (author-reported) | ATP Elo Brier .2091 -> .2032 with lower-tier inputs, market .1949; closing and opening residual tests no improvement; set/game total confusion fabricated signal | Scope/market-type validation; test history completeness, never equate accuracy with edge |
| EXT03 | Ingram 2019, https://doi.org/10.1515/jqas-2018-0008 (peer-reviewed) | Dynamic hierarchical point model 66.3% -> 68.8%, log loss .641 -> .592 on 2014 ATP | Test one historical schedule adjustment first; no Bayesian rebuild |
| EXT04 | https://doi.org/10.3233/JSA-200345 (peer-reviewed; 7,622 ATP matches 2014–16) | Shrinkage and schedule correction address sparse/biased point rates | Already shrink; test opponent-adjusted history on same rows |
| EXT05 | https://doi.org/10.1177/22150218251412670 (peer-reviewed) | Markov ensembles competitive around 70%; major-event evaluation, mixed sexes | No universal claim; preserve scoring core; test conditional contribution |
| EXT06 | https://arxiv.org/abs/2510.20454 (preprint) | Graph signal complements weighted Elo but weaker alone | A3 support and common-opponent audit first; no GNN rebuild |
| EXT07 | https://www.nickoak.com/posts/tennis-xgboost-autoresearch/ and https://github.com/tortuga-re/tennis (developer report) | Autonomous evaluation optimization and leakage generated misleading gains | Immutable evaluator, pre-registered cohorts and untouched forward lockbox |
| EXT08 | https://doi.org/10.1016/j.ijforecast.2024.06.012 (peer-reviewed replication) | One incorrectly recorded price materially distorted a reported betting result; extended test failed to sustain profits | Price provenance, outlier sensitivity, market type and timestamp controls |
| EXT09 | https://github.com/zachdcali/tennis-prediction (portfolio only, private pipeline) | 629 ATP/CH/ITF settled; v2 65.7% vs closing 66.8%; >20 rejected feature hypotheses reported | No new expensive features by default; compare on identical eligible fixtures |
| EXT10 | https://github.com/ItsLowe/atp-tennis-forecasting (dissertation-reported, source data absent) | 39,154 ATP rows; 7,725 chronological test; same-day forecasts before update; not independently rerun | Useful same-day ordering guard; do not acquire third-party source spreadsheets |
| EXT11 | https://github.com/jackkli9/tennis_prediction_project (README verified; FINDINGS retrieval blocked this session) | Author reports chronology-safe XGBoost. Brian reports 71 extra features did not help; detailed numbers not reverified | Retain as owner-supplied claim pending direct review; no feature expansion |
| EXT12 | https://github.com/ulpati/atp-tennis-predictor (developer report) | 66.3% on 19,086 held-out matches | Hash and chronology guards; no independent market comparison inferred |
| EXT13 | https://github.com/TApop26/tennis-match-predictor (repository overview) | Elo, LightGBM, fatigue and court speed; incremental effect not established by overview | Review only if reliable covariates and authorized evidence exist |
| EXT14 | https://github.com/DhruvDhariwal/Tennis-Prediction-Engine (repository located) | Detailed performance not verified | No replication priority |
| EXT15 | https://github.com/urwishpatel2003/tennis-engine (repository overview) | Elo and Barnett–Clarke Markov combination | Already tested related architecture; need controlled incremental evidence |
| EXT16 | https://doi.org/10.1111/rssa.12464 (peer-reviewed) | Dynamic surface-specific player strengths and match format matter | Separate Grand Slam cohorts, no arbitrary January penalty |
| EXT17 | https://doi.org/10.3233/JSA-240670 (peer-reviewed, 5,013 men's GS matches) | Tournament-level evaluation; some high-accuracy arms had negative reported returns | Evaluate BO5 format and market quality separately |
| INT01 | PR330 (prior historical report) | Brier .22809 -> .22619, accuracy unchanged 64.29% | Calibration exploratory; no promotion |
| INT02 | PR332 (prior historical report) | Equal Elo/Markov worsened Brier ~3.78%, log loss ~3.64% | No indiscriminate averaging |
| INT03 | PR334 (prior historical report) | Confidence shrinkage worsened Brier ~1.3%, log loss ~1.6% | Do not repeat absent new holdout/hypothesis |
| INT04 | PR341 (prior historical report) | 75/25 selective 167W/63L, 72.61% at 49.25%; unfiltered probability quality worse | Preserve separately, no promotion. Exact artifact/config and unseen evaluation required |
| INT05 | PR394 a1_selective_performance_20261126.json | 596->655 top800; 291 replacements each side, 509 common; reused data | Four-arm strict replay required; protect B/D |
| INT06 | PR394 manager_c_cohort_reconciliation_real_20261127.json | A1 181/254 vs C 179/254; p=.727; well-supported A2 n82 exploratory | Conditional A2 only; no Manager redesign |
| INT07 | PR394 a1_reliability_actual_20261127.json | Unbridged baseline, +5 winners at 45%; small inconclusive | Not corrected baseline; see INT08 |
| INT08 | PR394 a1_corrected_reliability_transfer_20261128.json | +3 at 45/50%, no consistent November gain; fixed thresholds lose coverage | Retain A1 alone; no A3 promotion |
| INT09 | PR394 reliability_offset_synthetic_20261128.json | Signal case improves; null control deteriorates; offset not superior to free fit | Synthetic only; no historical fitting until rights |
| INT10 | PR394 AO format census and chronology | BO3 metadata fix zero A1 changes across 3,284 settled; 720 synthetic GS evaluation records | Genuine authorized BO5 required |
| INT11 | PR394 identity_and_specialist_scope_20261129.json | 1,160 target live IDs; 297 with unresolved slot; creation-time stricter top800 +52 | Census entire historical input population and strict row-by-row visibility; not causal |
