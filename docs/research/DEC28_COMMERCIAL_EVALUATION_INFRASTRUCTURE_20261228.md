# December 28 commercial evaluation infrastructure

Schema `DEC28_COMMERCIAL_EVALUATION_INFRASTRUCTURE_V1`. Classification `COMMERCIAL_INFRASTRUCTURE_VERIFIED_WITH_CONTROLLED_SYNTHETIC_FIXTURES_NOT_REAL_PERFORMANCE`.

## Genuine P06 status

- Status: `UNAVAILABLE` / `UNAVAILABLE_NO_ORIGINAL_TIME_EXECUTABLE_PRICES`
- Original executable price rows across arms: 0
- ROI: `None` (null, not zero)
- Crosswalk SHA-256: `e145e9afca9a2e3dc3669a5a584cebd0a26afe8d508e9b514fc9956f26d0fb91`

## Controlled synthetic calculation demonstration

Label: `CONTROLLED_SYNTHETIC_FIXTURES_NOT_REAL_PERFORMANCE`.

{'selections_total': 5, 'settled_won_lost': 4, 'void_push_cancelled': 1, 'pending': 0, 'wins': 2, 'losses': 2, 'win_rate': 0.5, 'units_risked': Decimal('4'), 'units_returned': Decimal('3.80'), 'profit_units': Decimal('-0.20'), 'roi': Decimal('-0.05'), 'max_drawdown_units': Decimal('2.00'), 'max_drawdown_fraction_of_peak_equity': Decimal('0.01978239366963402571711177052'), 'max_losing_streak': 2, 'current_losing_streak': 0, 'max_winning_streak': 1, 'odds_distribution': {'1.50-1.99': 2, '2.00-2.99': 2, '3.00-4.99': 1}, 'periods': {'2027-01-04': {'selections': 2, 'settled': 2, 'units_risked': Decimal('2'), 'profit_units': Decimal('0.10'), 'roi': Decimal('0.05')}, '2027-01-05': {'selections': 2, 'settled': 2, 'units_risked': Decimal('2'), 'profit_units': Decimal('-0.30'), 'roi': Decimal('-0.15')}, '2027-01-06': {'selections': 1, 'settled': 0, 'units_risked': Decimal('0'), 'profit_units': 0, 'roi': None}}, 'period_roi_range': Decimal('0.20'), 'stake_units': Decimal('1'), 'starting_bankroll': Decimal('100')}

Execution/settlement reconciliation: {'executions': 4, 'settlements': 4, 'pending_execution_without_settlement': [], 'settlement_without_execution': [], 'odds_mismatch_decisions': [], 'problems': [], 'reconciled': True}

Competitor comparison (synthetic only): common=3, P08 met=False

## P08 competitor requirement

{'required_common_settled_fixtures': 300, 'available_genuine_fixtures': 0, 'status': 'OPEN_BLOCKED_EXTERNAL_PRESERVED', 'synthetic_control_does_not_satisfy_p08': True}

## Checks

All checks passed.
