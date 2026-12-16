"""Runtime binding for pre-issue bookmaker acquisition.

The orchestrator already exposes a ``preissue_collect`` hook that runs before
forecasts and isolates a failed batch from the rest of the cycle. This module turns
that hook into a configured, injectable collector:

* **disabled by default** - no supplier client is constructed, nothing is called,
  and the cycle records why (`ACQUISITION_DISABLED_NO_AUTHORISATION`);
* **fail closed** - an authorised mode with no injected client records
  `ACQUISITION_NO_SUPPLIER_CLIENT` instead of guessing credentials;
* **isolated supplier responses** - the caller injects a client; tests use a
  simulated one and production would inject the OddsPapi adapter, which is gated by
  explicit supplier authorisation;
* **durable pending state** - a captured price is persisted through an injected
  writer, and an unavailable one through an injected pending recorder, so the next
  cycle can retry from stored evidence rather than from memory.

No network call is made here and no credential is read.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import psycopg

from sports_edge_tennis.live.oddspapi_budget import OddspapiBudgetPolicy
from sports_edge_tennis.live.preissue_acquisition import (
    DEFAULT_HORIZON,
    DEFAULT_LEAD,
    DEFAULT_MAX_WAIT,
    AcquisitionPlan,
    AcquisitionResult,
    AcquisitionStatus,
    PreIssueFixture,
    execute_preissue_acquisition,
    plan_preissue_acquisition,
)

DEFAULT_BOOKS = ("pinnacle+30", "1xbet", "bet365")


@dataclass(frozen=True)
class AcquisitionRuntimeConfig:
    """Explicit, auditable switch for supplier execution."""

    enabled: bool = False
    books: tuple[str, ...] = DEFAULT_BOOKS
    lead: timedelta = DEFAULT_LEAD
    horizon: timedelta = DEFAULT_HORIZON
    max_wait: timedelta = DEFAULT_MAX_WAIT
    monthly_remaining: int | None = None
    max_retries_per_request: int = 0

    @property
    def supplier_execution_allowed(self) -> bool:
        return self.enabled


class SupplierClient(Protocol):
    """Minimal supplier surface. Implementations own their own transport budget."""

    def resolve_identity(self, match_id: int) -> object | None: ...

    def fetch_prices(self, match_id: int, identity: object) -> Iterable[object]: ...


def load_preissue_fixtures(conn: psycopg.Connection,
                           match_ids: Sequence[int]) -> tuple[PreIssueFixture, ...]:
    """Build planner inputs from already-persisted fixtures only."""
    rows = conn.execute(
        """SELECT mv.match_id, t.tournament_id, mv.match_start_at,
                  EXISTS (SELECT 1 FROM match_source_ids s
                          WHERE s.match_id = mv.match_id
                            AND s.source_system = 'ODDSPAPI') AS has_identity
           FROM match_versions mv
           JOIN matches m ON m.match_id = mv.match_id
           JOIN tournament_editions te ON te.tournament_edition_id = m.tournament_edition_id
           JOIN tournaments t ON t.tournament_id = te.tournament_id
           WHERE mv.match_id = ANY(%s)
           ORDER BY mv.match_id, mv.as_of DESC""",
        (list(match_ids),),
    ).fetchall()
    seen: set[int] = set()
    fixtures: list[PreIssueFixture] = []
    for match_id, tournament_id, start, has_identity in rows:
        if match_id in seen:  # newest version per fixture only
            continue
        seen.add(match_id)
        fixtures.append(PreIssueFixture(
            match_id=match_id, tournament_id=tournament_id, scheduled_start=start,
            first_issue_at=start, has_cached_identity=bool(has_identity)))
    return tuple(fixtures)


def build_preissue_collector(
    *,
    config: AcquisitionRuntimeConfig,
    client: SupplierClient | None = None,
    policy: OddspapiBudgetPolicy | None = None,
    load_fixtures: Callable[[psycopg.Connection, Sequence[int]], tuple[PreIssueFixture, ...]] = load_preissue_fixtures,
    persist_capture: Callable[[psycopg.Connection, AcquisitionResult], None] | None = None,
    record_pending: Callable[[psycopg.Connection, AcquisitionResult], None] | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    log: Callable[[str], None] = print,
) -> Callable[[psycopg.Connection, tuple[int, ...], datetime], tuple[AcquisitionResult, ...]]:
    """Return a ``preissue_collect`` callback for ``run_live_mvp``.

    The callback is safe to install unconditionally: with the default configuration
    it performs no work and reports that supplier execution is not authorised.
    """

    def collect(conn: psycopg.Connection, match_ids: tuple[int, ...],
                cutoff: datetime) -> tuple[AcquisitionResult, ...]:
        if not config.supplier_execution_allowed:
            log("ACQUISITION_DISABLED_NO_AUTHORISATION")
            return ()
        if client is None:
            log("ACQUISITION_NO_SUPPLIER_CLIENT")
            return ()
        fixtures = load_fixtures(conn, match_ids)
        if not fixtures:
            log("ACQUISITION_NO_TARGETABLE_FIXTURES")
            return ()
        plan: AcquisitionPlan = plan_preissue_acquisition(
            fixtures, now=clock(), policy=policy or OddspapiBudgetPolicy(),
            books=config.books, lead=config.lead, horizon=config.horizon,
            monthly_remaining=config.monthly_remaining,
            max_retries_per_request=config.max_retries_per_request,
        )
        results = execute_preissue_acquisition(
            plan, resolve_identity=client.resolve_identity,
            fetch_prices=client.fetch_prices, clock=clock, max_wait=config.max_wait,
        )
        deadlines = {item.fixture.match_id: item.deadline for item in plan.items}
        captured = pending = 0
        for result in results:
            if result.status is AcquisitionStatus.CAPTURED:
                captured += 1
                if persist_capture is not None:
                    persist_capture(conn, result)
            elif result.status is AcquisitionStatus.PRICE_UNAVAILABLE:
                pending += 1
                if record_pending is not None:
                    record_pending(conn, result)
                else:
                    from sports_edge_tennis.live import acquisition_pending as pending_state
                    pending_state.record_pending(
                        conn, match_id=result.match_id,
                        deadline=deadlines[result.match_id],
                        reason=result.reason or "PRICE_UNAVAILABLE")
        log(f"ACQUISITION plan_items={len(plan.items)} ready={len(plan.ready)} "
            f"executed={len(results)} captured={captured} pending={pending} "
            f"estimated_requests={plan.estimated_requests}")
        return tuple(results)

    return collect


@dataclass(frozen=True)
class Authorisation:
    """The authorisation envelope for one execution, independent of its executor.

    Both the approved-manifest path and any future direct binding must present one
    of these. It carries only references and limits; the caller owns authentication.
    """

    authorization_reference: str
    retention_reference: str
    allowance_reference: str
    allowance_observed_at: datetime
    expires_at: datetime
    max_attempts: int
    verified_remaining: int

    def __post_init__(self) -> None:
        for name in ("authorization_reference", "retention_reference", "allowance_reference"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        for name in ("allowance_observed_at", "expires_at"):
            if getattr(self, name).tzinfo is None:
                raise ValueError(f"{name} must be timezone-aware")
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 5:
            raise ValueError("max_attempts must be 1..5")
        if type(self.verified_remaining) is not int or self.verified_remaining < 1:
            raise ValueError("verified_remaining must be positive")
        if self.expires_at <= self.allowance_observed_at:
            raise ValueError("expiry must follow the allowance observation")


class BoundedAttemptCap:
    """A view of the shared cap, further bounded by this authorisation."""

    def __init__(self, cap, *, authorisation: Authorisation, start_used: int, clock):
        self._cap = cap
        self._authorisation = authorisation
        self._start_used = start_used
        self._clock = clock

    @property
    def used(self) -> int:
        return self._cap.used

    @property
    def remaining(self) -> int:
        if self._clock() >= self._authorisation.expires_at:
            return 0
        spent = self._cap.used - self._start_used
        return min(self._cap.remaining,
                   max(0, self._authorisation.max_attempts - spent))

    def take(self) -> None:
        if self.remaining <= 0:
            from sports_edge_tennis.live.oddspapi_ledger import OddspapiBudgetExceeded
            raise OddspapiBudgetExceeded("approved acquisition attempt cap exhausted")
        self._cap.take()


def authorisation_block_reason(authorisation: Authorisation, *,
                               now: datetime, used: int) -> str | None:
    """One place that decides whether an authorised execution may start."""
    if now >= authorisation.expires_at:
        return "BLOCKED_EXPIRED_OR_EXHAUSTED"
    if now < authorisation.allowance_observed_at:
        return "BLOCKED_EXPIRED_OR_EXHAUSTED"
    if used >= authorisation.max_attempts:
        return "BLOCKED_EXPIRED_OR_EXHAUSTED"
    return None


def execute_authorised_acquisition(
    conn,
    match_ids: tuple[int, ...],
    cutoff: datetime,
    *,
    authorisation: Authorisation,
    attempt_cap,
    start_used: int,
    clock: Callable[[], datetime],
    executor: Callable,
    report_hook: Callable[[dict], None] | None = None,
) -> dict:
    """The single authorisation-and-execution envelope.

    ``executor`` is injected: the production binding passes
    ``collect_approved_preissue``; a rehearsal passes a simulated callable with the
    same signature. Expiry, allowance and the bound attempt cap are enforced here,
    so no executor can widen them.
    """
    now = clock()
    used = attempt_cap.used - start_used
    blocked = authorisation_block_reason(authorisation, now=now, used=used)
    if blocked is not None:
        report = {"status": blocked, "provider_calls": 0, "qualified": 0}
        if report_hook is not None:
            report_hook(report)
        return report
    bounded = BoundedAttemptCap(attempt_cap, authorisation=authorisation,
                                start_used=start_used, clock=clock)
    report = executor(
        conn, match_ids, cutoff,
        authorization_reference=authorisation.authorization_reference,
        retention_reference=authorisation.retention_reference,
        entitlement_verified=True,
        verified_remaining=authorisation.verified_remaining - used,
        attempt_cap=bounded, clock=clock,
    )
    if report_hook is not None:
        report_hook(report)
    return report


__all__ = ["AcquisitionRuntimeConfig", "SupplierClient", "build_preissue_collector", "load_preissue_fixtures",
           "Authorisation", "BoundedAttemptCap", "execute_authorised_acquisition",
           "authorisation_block_reason"]
