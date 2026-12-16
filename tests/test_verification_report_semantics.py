"""Reporting regressions; invented payloads, native functions, no provider/DB."""
from datetime import UTC, datetime, timedelta
import pytest

from sports_edge_tennis.live.genuine_bookmaker_verification import _book_evidence
from sports_edge_tennis.odds.providers.oddspapi_tennis import build_oddspapi_tennis_observation

RECEIPT = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def _payload(first, second, *, bookmaker_first=None, bookmaker_second=None):
    legs = {}
    for outcome, price, change, bookmaker in (
        ('121', 1.8, first, bookmaker_first), ('122', 2.0, second, bookmaker_second)):
        legs[outcome] = {'players': {'0': {'active': True, 'price': price,
            'changedAt': change, 'bookmakerChangedAt': bookmaker}}}
    return {'fixtureId': 'id-report-synthetic', 'participant1Id': 11,
            'participant2Id': 12, 'sportId': 12,
            'bookmakerOdds': {'bet365': {'bookmakerIsActive': True,
                'suspended': False, 'markets': {'121': {'marketActive': True,
                    'outcomes': legs}}}}}


class _Cursor:
    def __init__(self, value): self.value = value
    def fetchone(self): return self.value
    def fetchall(self): return self.value


class _RetainedRows:
    """Only supplies the two query results read by the native report formatter."""
    def __init__(self, payload): self.payload = payload
    def execute(self, query, params):
        if 'FROM raw_odds_observations' in query:
            return _Cursor((7, self.payload, RECEIPT, 'synthetic-hash',
                            'synthetic-observation', 'synthetic-response'))
        if 'FROM odds_snapshots' in query:
            return _Cursor([])
        raise AssertionError('Unexpected query')


def _report(payload):
    return _book_evidence(_RetainedRows(payload), fixture_slug='bet365', raw_ids=[7],
                         received_at=RECEIPT,
                         request_started_at=RECEIPT-timedelta(seconds=1),
                         collection_book={'status':'STORED_UNQUALIFIED','normalized':0})


def _ago(seconds):
    return (RECEIPT-timedelta(seconds=seconds)).isoformat()


def test_stable_price_keeps_receipt_time_and_does_not_claim_staleness():
    payload = _payload(_ago(7200), _ago(10800))
    observation = build_oddspapi_tennis_observation(
        event_payload=payload, received_at=RECEIPT, response_id='synthetic-receipt')
    assert observation.received_at == RECEIPT
    assert observation.provider_observed_at is None
    assert len(observation.markets) == 1
    assert observation.markets[0].market_status == 'OPEN'
    report = _report(payload)
    assert 'fresh_inside_15_minutes_at_receipt' not in report
    timing = report['price_change_timing']
    assert timing['oldest_change_age_seconds_at_receipt'] == 10800
    assert timing['newest_change_age_seconds_at_receipt'] == 7200
    assert timing['freshness_basis'] == 'RECEIPT_TIME_AND_EXISTING_OFFER_GATE'
    assert timing['establishes_offer_admissibility'] is False


def test_recent_change_on_one_side_does_not_hide_the_older_other_side():
    timing = _report(_payload(_ago(60), _ago(3600)))['price_change_timing']
    assert timing['per_side']['PLAYER_1']['provider_change_age_seconds_at_receipt'] == 60
    assert timing['per_side']['PLAYER_2']['provider_change_age_seconds_at_receipt'] == 3600
    assert timing['both_prices_changed_within_15_minutes_of_receipt'] is False
    assert timing['oldest_change_age_seconds_at_receipt'] == 3600


@pytest.mark.parametrize('bad_value,expected_status', [
    (None, 'MISSING'), ('', 'MISSING'), ('not-a-time', 'INVALID'),
    ('2026-12-14T11:59:00', 'INVALID')])
def test_absent_or_invalid_other_clock_is_not_silently_discarded(bad_value, expected_status):
    timing = _report(_payload(_ago(60), bad_value))['price_change_timing']
    assert timing['per_side']['PLAYER_2']['provider_change_clock_status'] == expected_status
    assert timing['both_provider_change_clocks_parsed'] is False
    assert timing['both_prices_changed_within_15_minutes_of_receipt'] is None
    assert timing['oldest_change_age_seconds_at_receipt'] is None


def test_future_clock_is_retained_with_signed_age_instead_of_zero():
    timing = _report(_payload(_ago(-0.25), _ago(5)))['price_change_timing']
    first = timing['per_side']['PLAYER_1']
    assert first['provider_change_age_seconds_at_receipt'] == -0.25
    assert first['provider_change_clock_status'] == 'AHEAD_OF_RECEIPT'
    assert first['price_changed_within_15_minutes_of_receipt'] is False


def test_recording_delay_and_clock_skew_are_not_price_age():
    timing = _report(_payload(_ago(100), _ago(60),
        bookmaker_first=_ago(100.38), bookmaker_second=_ago(59.75)))['price_change_timing']
    one, two = timing['per_side']['PLAYER_1'], timing['per_side']['PLAYER_2']
    assert one['provider_recording_delay_seconds'] == pytest.approx(0.38)
    assert one['provider_change_age_seconds_at_receipt'] == 100
    assert two['provider_recording_delay_seconds'] == -0.25
    assert two['recording_delay_clock_order'] == 'NEGATIVE_CLOCK_DIFFERENCE'


def test_change_age_boundary_is_descriptive_and_preserves_receipt_latency():
    report = _report(_payload(_ago(900), _ago(0)))
    timing = report['price_change_timing']
    assert timing['both_prices_changed_within_15_minutes_of_receipt'] is True
    assert timing['establishes_offer_admissibility'] is False
    assert report['acquisition_latency_seconds'] == 1.0
    assert report['received_at_utc'] == RECEIPT.isoformat()
    assert report['both_price_legs'] is True
