# December 22 operational conversion audit

Schema `DEC22_OPERATIONAL_CONVERSION_AUDIT_V1`; source CSV SHA-256 `a0f471b094d747e4358fe090af5006812b6000f8f0a66905f4ee425c5e984f65`.

## Raw linkage

{'fixtures_with_raw_observations': 20, 'fixtures_without_raw_observations': 47, 'raw_observation_rows': 632, 'fixtures_with_odds_snapshots': 20, 'odds_snapshot_rows': 1260, 'fixtures_with_pre_start_parsing_or_mapping_defect': 0, 'fixtures_with_only_post_start_unmatched_rows': 1, 'unmatched_raw_must_not_be_called_market_unavailability': True, 'fixture_level_request_evidence': 'Request ledger has endpoint/bookmaker/correlation but no canonical fixture key; aggregate day-level attempt accounting is reported separately and not attributed to individual fixtures without proof.'}

## Parsing/normalization classification

{'ALL_RETAINED_RAW_NORMALIZED': 19, 'NO_RAW_RESPONSE_RETAINED_REQUEST_LEDGER_NOT_FIXTURE_LINKABLE': 47, 'RETAINED_RAW_NORMALIZED_POST_START_ROWS_NOT_ADMISSIBLE:2': 1}

## December 1 request ledger aggregate (not fixture-linked)

{'FAILURE|404|HTTP_404': 1, 'SUCCESS|200|': 85}

## Checks

All consistency checks passed.
