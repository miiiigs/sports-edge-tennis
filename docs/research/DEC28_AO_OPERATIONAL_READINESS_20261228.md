# December 28 Australian Open 2027 operational readiness

Schema `DEC28_AO_2027_OPERATIONAL_READINESS_V1`. Classification `LOCAL_SYNTHETIC_READINESS_ONLY_NOT_LIVE_JANUARY_FORECAST`.
First eligible January date: `2027-01-04`.

## Local checks

- Format checks: {'set_probability_best_of_five_symmetry': True, 'monotone_bo5': True, 'set_level_adjustment_label': 'THEORETICAL_SET_LEVEL', 'qualifying_best_of_three': True, 'ao_main_draw_best_of_five': True}
- Draw diff: {'classification': 'SYNTHETIC_DRAW_DIFF_ONLY', 'before_sha256': 'fd0f7270294ae63887cf4ee7c97244042db0de965971bdc58cfe31b0c0841e5e', 'after_sha256': '3334100575cfafc05394aa8b5cf2b44e5846fb012e941070fad6db5b062c6fcb', 'before_slots': 2, 'after_slots': 2, 'actual_2027_draw_verified': False, 'can_promote': False}
- Fixture lifecycle: {'rescheduled_classification': 'RESCHEDULED', 'original_start_retained': True, 'latest_start_revised': True, 'start_change_count': 1, 'pit_visible_by_original_deadline': False, 'cancelled_classification': 'CANCELLED', 'cancelled_latest_status': 'CANCELLED'}
- Settlement checks: {'completed_win': 'WON', 'completed_loss': 'LOST', 'retired': 'VOID', 'walkover': 'VOID', 'cancelled': 'CANCELLED'}
- Local rehearsal: {'scenario_count': 13, 'all_passed': True, 'blocked_scenarios': ['LUCKY_LOSER_REQUIRES_DRAW_DIFF'], 'preserved_unknowns': {'ao_2027_edition_rulebook': 'NOT_LOCATED', 'entries_published': False, 'draws_published': False, 'qualifying_exact_first_match': 'UNKNOWN_PENDING_OFFICIAL_ORDER_OF_PLAY', 'draw_entitlement': 'UNVERIFIED_NO_PROVIDER_CALL'}}

## Capability matrix

- **existing_authorized_scope**: {'supported_tours': ['ATP_MAIN', 'CHALLENGER'], 'scoped_competitions': 8, 'unsupported_competitions': 5, 'wta_status': 'OUT_OF_EXISTING_ATP_CHALLENGER_SCOPE_NOT_AUTHORIZED_HERE'}
- **qualification_and_main_draw_lifecycle**: {'first_eligible_date': '2027-01-04', 'qualifying_window': ['2027-01-10', '2027-01-16'], 'qualifying_separate_and_not_forecast_enabled': True, 'ao_main_draw_bo5': True}
- **scheduling_and_timezones**: {'time_basis': 'TOURNAMENT_LOCAL_DATE', 'utc_conversion_required': True, 'readiness_boundary_pass': True, 'readiness_boundary_fail_closed': True}
- **player_and_tournament_mapping**: {'status': 'LIVE_MAPPING_REQUIRES_AUTHORIZED_PROVIDER_DATA', 'existing_identity_controls_present': True}
- **surface_metadata**: {'supported_surfaces': ['CARPET', 'CLAY', 'GRASS', 'HARD'], 'ao_surface': 'HARD'}
- **draw_ingestion**: {'synthetic_draw_diff_only': True, 'actual_2027_draw_verified': False, 'can_promote': False, 'replacement_and_lucky_loser_flags': ['DECLARED_LUCKY_LOSER', 'ENTRY_DESIGNATION_CHANGED', 'PARTICIPANT_REPLACEMENT', 'RESCHEDULED'], 'preserves_original_forecast': True}
- **postponements_withdrawals_retirements_walkovers**: {'rescheduled_classification': 'RESCHEDULED', 'original_start_retained': True, 'cancelled_classification': 'CANCELLED', 'synthetic_settlement_grades': {'completed_win': 'WON', 'completed_loss': 'LOST', 'retired': 'VOID', 'walkover': 'VOID', 'cancelled': 'CANCELLED'}}
- **acquisition_timing_pricing_freshness_deadlines**: {'scope_and_rehearsal_checks': 'january_rehearsal_and_existing_lifecycle_tests', 'live_provider_timing_blocked': True, 'pricing_freshness_tests': ['tests/test_final_bet_publication.py', 'tests/test_dec04_combined_pricing_invariants.py', 'tests/test_cached_price_negative_evidence.py']}
- **delivery_settlement_monitoring_recovery**: {'local_delivery_settlement_journey_evidence': 'docs/research/evidence/dec18_* / private AO journey evidence', 'existing_tests': ['tests/test_integrated_real_writer_routes.py', 'tests/test_ambiguous_delivery_postgres.py', 'tests/test_settlement_postgres.py', 'tests/test_forward_evidence_settlement.py', 'tests/test_monitoring_acceptance.py'], 'hosted_and_live_channel_blocked': True}
- **no_universal_january_penalty**: {'primary': 'NORMAL_SEASONAL_INTERRUPTION', 'forecast_adjustment': 0.0, 'january_universal_penalty_applied': False, 'pass': True}
- **local_rehearsal**: {'scenario_count': 13, 'all_passed': True, 'blocked_scenarios': ['LUCKY_LOSER_REQUIRES_DRAW_DIFF'], 'preserved_unknowns': {'ao_2027_edition_rulebook': 'NOT_LOCATED', 'entries_published': False, 'draws_published': False, 'qualifying_exact_first_match': 'UNKNOWN_PENDING_OFFICIAL_ORDER_OF_PLAY', 'draw_entitlement': 'UNVERIFIED_NO_PROVIDER_CALL'}}

## Outstanding external requirements

- **ao_2027_edition_rulebook**: {'status': 'BLOCKED_NOT_LOCATED', 'requirement': '2027 edition-specific AO rulebook or owner confirmation of documented carry-forward assumption', 'responsible': 'Brian/product owner + operator research'}
- **entry_lists_and_draws**: {'status': 'UNKNOWN_NOT_PUBLISHED', 'requirement': 'Official 2027 entry lists and main/qualifying draw publication; no invented fixture', 'responsible': 'Official ATP/AO publication + operator ingestion'}
- **ao_qualifying_exact_first_match**: {'status': 'UNKNOWN', 'requirement': 'Official order of play; only 10-16 January window known', 'responsible': 'Official AO publication'}
- **api_tennis_get_draw_entitlement**: {'status': 'BLOCKED_UNVERIFIED_NO_PROVIDER_CALL', 'requirement': 'Owner-authorized single budgeted probe; no live call made', 'responsible': 'Brian/product owner'}
- **provider_rights_for_january**: {'status': 'BLOCKED_NOT_CONFIRMED', 'requirement': 'Written provider/account rights confirmation for January data', 'responsible': 'Brian/account holder'}
- **hosted_runner_dashboard_and_private_delivery**: {'status': 'BLOCKED_C72_AUTHORITY', 'requirement': 'Hosted deployment/restart/rollback authorization and private channel authority', 'responsible': 'Joel/operator + Brian'}

## Checks

All checks passed.
