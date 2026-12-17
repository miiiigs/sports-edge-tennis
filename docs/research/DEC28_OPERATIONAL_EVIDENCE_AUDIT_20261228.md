# December 28 operational evidence accountability audit

Schema `DEC28_OPERATIONAL_EVIDENCE_AUDIT_V1`.

## Raw linkage

{'fixtures_with_raw_observations': 20, 'fixtures_without_raw_observations': 47, 'raw_observation_rows': 632, 'fixtures_with_odds_snapshots': 20, 'odds_snapshot_rows': 1260, 'fixtures_with_pre_start_parsing_or_mapping_defect': 0, 'fixtures_with_only_post_start_unmatched_rows': 1, 'unmatched_raw_must_not_be_called_market_unavailability': True, 'fixture_level_request_evidence': 'Request ledger has endpoint/bookmaker/correlation but no canonical fixture key; aggregate day-level attempt accounting is reported separately and not attributed to individual fixtures without proof.'}

## Acquisition-attempt accountability

{'fixtures_with_raw_observations': 20, 'fixtures_without_raw_observations': 47, 'missing_response_classes': {'NO_RAW_RESPONSE_ACQUISITION_ATTEMPT_NOT_PROVEN': 4, 'NO_RAW_RESPONSE_NEVER_SELECTED_NOT_ACQUISITION_PROOF': 43}, 'raw_observation_rows': 632, 'normalized_rows': 1260, 'pre_start_parsing_or_mapping_defects': 0, 'post_start_inadmissible_fixtures': 1, 'unmatched_raw_must_not_be_called_market_unavailability': True}

## Mapping provenance

{'rows': 1260, 'mapped_rows': 1260, 'unmapped_rows': 0, 'class_mismatch_rows': 0, 'mapping_ids_present': 1260, 'status': 'READY_WITH_MAPPING_PROVENANCE', 'mapped_bookmakers': ['1XBET:OFFERED', 'BET365:OFFERED', 'PINNACLE:SHARP'], 'provider_mapping_rows': 18, 'distinct_mapping_identities': ['API_TENNIS:10Bet->10BET:OFFERED:v1', 'API_TENNIS:1xBet->1XBET:OFFERED:v1', 'API_TENNIS:888Sport->888SPORT:OFFERED:v1', 'API_TENNIS:BetVictor->BETVICTOR:OFFERED:v1', 'API_TENNIS:Betano->BETANO:OFFERED:v1', 'API_TENNIS:Betfair->BETFAIR:OFFERED:v1', 'API_TENNIS:Marathon->MARATHON:OFFERED:v1', 'API_TENNIS:Pncl->PNCL:OFFERED:v1', 'API_TENNIS:Sbo->SBO:OFFERED:v1', 'API_TENNIS:Superbet->SUPERBET:OFFERED:v1', 'API_TENNIS:Unibet->UNIBET:OFFERED:v1', 'API_TENNIS:WilliamHill->WILLIAMHILL:OFFERED:v1', 'API_TENNIS:bet365->BET365:OFFERED:v1', 'ODDSPAPI:1xbet->1XBET:OFFERED:v1', 'ODDSPAPI:bet365->BET365:OFFERED:v1', 'ODDSPAPI:pinnacle+30->PINNACLE:SHARP:v1', 'ODDSPAPI:unibet->UNIBET:OFFERED:v1', 'PINNAPI:pinnacle->PINNACLE:SHARP:v1']}

## Request-to-fixture correlation

{'ledger_rows': 86, 'raw_rows': 632, 'explicit_common_keys': 0, 'fixture_linkable': False, 'classification': 'AGGREGATE_ONLY_NOT_FIXTURE_LINKABLE', 'raw_rows_with_provider_response_id': 632, 'raw_rows_with_provider_request_id': 0, 'ledger_attempts_20261201': 86, 'ledger_status_counts': {'FAILURE|404|HTTP_404': 1, 'SUCCESS|200|': 85}, 'ledger_aggregate_note': 'Request ledger attempts are aggregate day-level accounting only; without a provider request/response key or fixture key they are never assigned to individual fixtures by timestamp guessing.'}

## Delivery / settlement correlation

{'expected_decisions': 7, 'delivered_decisions': 0, 'settled_decisions': 7, 'settled_without_delivered_receipt': [56153, 56213, 56265, 56316, 56362, 56389, 56413], 'delivered_without_settlement': [], 'checks': [], 'decision_rows_total': 2469, 'bet_decisions_total': 7, 'published_decision_rows': 7, 'delivery_table_note': 'forward_delivery_events correlated by match_id to BET decisions; retained rows only. Empty retained rows are unavailable evidence, not proof of zero delivery.', 'retained_delivery_rows': 0, 'delivery_receipt_unavailable_is_not_zero_delivery': True}

## Negative evidence policy

{'retained_negative_evidence_ledger_present': False, 'contract_examples': [{'valid': True, 'reason': 'VALID_NEGATIVE_EVIDENCE'}, {'valid': False, 'reason': 'EMPTY_OR_UNKNOWN_RESPONSE_IS_NOT_PROVEN_BOOK_ABSENCE'}], 'existing_runtime_implementation': ['src/sports_edge_tennis/live/oddspapi_odds.py', 'tests/test_cached_price_negative_evidence.py', 'tests/test_dec17_warm_fixture_omission.py'], 'note': 'Negative evidence requires a successful covering response with returned rows; 404/empty/unknown responses are not proof of book absence.'}

## Evidence completeness versus price-qualified volume

{'before_qualified': 1, 'after_qualified': 1, 'delta': 0, 'classification': 'EVIDENCE_COMPLETENESS_ONLY_NO_VOLUME_INCREASE', 'price_qualified_volume_increased': False, 'original_time_executable_price_pairs': 0, 'note': 'Audit improves evidence labels and accounting; it does not create original-time executable prices or increase qualified selection volume.'}

## Consistency checks

All consistency checks passed.
