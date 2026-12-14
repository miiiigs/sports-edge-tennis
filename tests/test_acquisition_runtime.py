"""Runtime acquisition binding: disabled by default, injectable, fail closed."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sports_edge_tennis.live.acquisition_runtime import (
    AcquisitionRuntimeConfig,
    build_preissue_collector,
)
from sports_edge_tennis.live.oddspapi_budget import OddspapiBudgetPolicy
from sports_edge_tennis.live.preissue_acquisition import (
    AcquisitionStatus,
    PreIssueFixture,
)

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
START = NOW + timedelta(hours=3)


class SimulatedSupplier:
    def __init__(self, *, prices=("2.05", "1.90"), identity="id-1", fail=False):
        self.prices = prices
        self.identity = identity
        self.fail = fail
        self.identity_calls = 0
        self.price_calls = 0

    def resolve_identity(self, match_id):
        self.identity_calls += 1
        if self.fail:
            raise TimeoutError("simulated supplier timeout")
        return self.identity

    def fetch_prices(self, match_id, identity):
        self.price_calls += 1
        return self.prices


def _fixtures(*match_ids):
    return tuple(
        PreIssueFixture(match_id=match_id, tournament_id=100 + match_id,
                        scheduled_start=START, first_issue_at=START)
        for match_id in match_ids
    )


def _collector(**kwargs):
    messages: list[str] = []
    kwargs.setdefault("log", messages.append)
    kwargs.setdefault("clock", lambda: NOW)
    kwargs.setdefault("load_fixtures", lambda conn, ids: _fixtures(*ids))
    return build_preissue_collector(**kwargs), messages


def test_default_configuration_is_inert_and_says_why():
    supplier = SimulatedSupplier()
    collect, messages = _collector(config=AcquisitionRuntimeConfig(), client=supplier)

    assert collect(None, (1,), NOW) == ()
    assert supplier.identity_calls == 0 and supplier.price_calls == 0
    assert messages == ["ACQUISITION_DISABLED_NO_AUTHORISATION"]


def test_authorised_mode_without_a_client_fails_closed():
    collect, messages = _collector(config=AcquisitionRuntimeConfig(enabled=True), client=None)

    assert collect(None, (1,), NOW) == ()
    assert messages == ["ACQUISITION_NO_SUPPLIER_CLIENT"]


def test_simulated_supplier_capture_is_persisted():
    supplier = SimulatedSupplier()
    persisted = []
    collect, messages = _collector(
        config=AcquisitionRuntimeConfig(enabled=True), client=supplier,
        persist_capture=lambda conn, result: persisted.append(result))

    results = collect(None, (1,), NOW)
    assert [r.status for r in results] == [AcquisitionStatus.CAPTURED]
    assert len(persisted) == 1
    assert persisted[0].match_id == 1
    assert supplier.identity_calls == 1 and supplier.price_calls == 1
    assert any(m.startswith("ACQUISITION plan_items=") for m in messages)


def test_unavailable_price_records_durable_pending():
    supplier = SimulatedSupplier(prices=())
    pending = []
    collect, _ = _collector(
        config=AcquisitionRuntimeConfig(enabled=True), client=supplier,
        record_pending=lambda conn, result: pending.append(result))

    results = collect(None, (7,), NOW)
    assert [r.status for r in results] == [AcquisitionStatus.PRICE_UNAVAILABLE]
    assert [r.match_id for r in pending] == [7]


def test_supplier_failure_is_isolated_not_raised():
    supplier = SimulatedSupplier(fail=True)
    persisted = []
    collect, _ = _collector(
        config=AcquisitionRuntimeConfig(enabled=True), client=supplier,
        persist_capture=lambda conn, result: persisted.append(result))

    results = collect(None, (1,), NOW)
    assert [r.status for r in results] == [AcquisitionStatus.PROVIDER_ERROR]
    assert persisted == []


def test_exhausted_monthly_allowance_sends_no_request():
    supplier = SimulatedSupplier()
    collect, _ = _collector(
        config=AcquisitionRuntimeConfig(enabled=True, monthly_remaining=0),
        client=supplier)

    results = collect(None, (1, 2), NOW)
    assert all(r.status is AcquisitionStatus.MONTHLY_ALLOWANCE_EXHAUSTED for r in results)
    assert supplier.identity_calls == 0 and supplier.price_calls == 0


def test_planning_deduplicates_tournaments_across_the_slate():
    """Two fixtures in one tournament cost the same as one fixture."""
    def _single(conn, ids):
        return (PreIssueFixture(1, 100, START, START),)

    def _same_tournament(conn, ids):
        return (PreIssueFixture(1, 100, START, START),
                PreIssueFixture(2, 100, START, START))

    one, one_messages = _collector(config=AcquisitionRuntimeConfig(enabled=True),
                                   client=SimulatedSupplier(), load_fixtures=_single)
    two, two_messages = _collector(config=AcquisitionRuntimeConfig(enabled=True),
                                   client=SimulatedSupplier(), load_fixtures=_same_tournament)

    one(None, (1,), NOW)
    two(None, (1, 2), NOW)

    def requests(messages):
        line = next(m for m in messages if m.startswith("ACQUISITION plan_items="))
        return int(line.rsplit("estimated_requests=", 1)[1])

    assert requests(one_messages) == requests(two_messages)
    assert requests(one_messages) >= 1


def test_loader_reads_only_persisted_fixtures(db):
    """The planner inputs come from the database, never from a provider response."""
    from sports_edge_tennis.live.acquisition_runtime import load_preissue_fixtures
    from tests.abstention_helpers import insert_match

    match_id = insert_match(db)
    fixtures = load_preissue_fixtures(db, [match_id])
    assert len(fixtures) == 1
    assert fixtures[0].match_id == match_id
    assert fixtures[0].scheduled_start is not None
    assert fixtures[0].has_cached_identity is False
