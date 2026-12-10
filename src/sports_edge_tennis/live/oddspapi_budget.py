from __future__ import annotations

"""OddsPapi request-budget planning and enforcement.

OddsPapi has no usage endpoint, so the live pipeline must bound its own
consumption. This module computes the *exact* request plan for a cycle before
any request is sent and fails closed when the plan would exceed the configured
per-cycle ceiling or the projected monthly allowance.

Design targets (hourly cadence, ~720 cycles/month, ~5,000/month allowance):

* qualification odds are only fetched for Manager-eligible matches, so a
  zero-consensus cycle plans **zero** OddsPapi requests;
* tournament ids are batched at most ``tournaments_per_call`` (5) per request;
* each request carries exactly one bookmaker;
* normal cycles stay well under the per-cycle ceiling, leaving reserve for
  retries and busy slates.
"""

from dataclasses import dataclass
from datetime import datetime
from math import ceil
from typing import Iterable, Sequence


class OddspapiBudgetError(RuntimeError):
    """Raised when a planned OddsPapi request set would exceed the budget."""


@dataclass(frozen=True)
class OddspapiBudgetPolicy:
    monthly_limit: int = 5000
    reserve: int = 500
    per_cycle_limit: int = 5
    tournaments_per_call: int = 5
    cycles_per_month: int = 744

    @property
    def usable_monthly(self) -> int:
        return max(0, self.monthly_limit - self.reserve)

    @property
    def effective_cycle_limit(self) -> int:
        """Same conservative limit for planning, fallbacks and physical attempts."""
        if self.cycles_per_month < 1 or self.per_cycle_limit < 1:
            raise ValueError("invalid budget policy")
        return min(self.per_cycle_limit, self.usable_monthly // self.cycles_per_month)

    def projected_monthly(self, requests_per_cycle: int) -> int:
        return int(requests_per_cycle) * self.cycles_per_month


@dataclass(frozen=True)
class OddspapiRequestPlan:
    tournament_ids: tuple[int, ...]
    books: tuple[str, ...]
    discovery_requests: int
    odds_requests: int
    total_requests: int

    @property
    def is_empty(self) -> bool:
        return self.total_requests == 0


def plan_oddspapi_qualification(
    *,
    tournament_ids: Iterable[int],
    books: Sequence[str],
    discovery_book: str,
    policy: OddspapiBudgetPolicy,
    include_discovery: bool = True,
) -> OddspapiRequestPlan:
    """Compute the exact request plan for consensus-eligible tournaments.

    ``discovery_book`` is the single bookmaker used for the cheap fixture
    discovery call; ``books`` are the per-book odds calls. Tournament ids are
    de-duplicated and sorted so the plan is deterministic.
    """
    if policy.tournaments_per_call < 1:
        raise ValueError("tournaments_per_call must be >= 1")
    unique_tournaments = tuple(sorted({int(value) for value in tournament_ids}))
    if not unique_tournaments:
        return OddspapiRequestPlan((), (), 0, 0, 0)
    clean_books = tuple(dict.fromkeys(str(b).strip() for b in books if str(b).strip()))
    if not clean_books:
        raise ValueError("books must be non-empty when tournaments are planned")
    discovery_requests = 1 if include_discovery else 0
    chunks = ceil(len(unique_tournaments) / policy.tournaments_per_call)
    odds_requests = chunks * len(clean_books)
    return OddspapiRequestPlan(
        tournament_ids=unique_tournaments,
        books=clean_books,
        discovery_requests=discovery_requests,
        odds_requests=odds_requests,
        total_requests=discovery_requests + odds_requests,
    )


def enforce_oddspapi_budget(
    plan: OddspapiRequestPlan,
    *,
    policy: OddspapiBudgetPolicy,
    monthly_used_estimate: int = 0,
    max_retries_per_request: int = 0,
) -> None:
    """Fail closed if the plan exceeds the per-cycle or monthly ceiling.

    Retries are counted against the budget: the worst-case request count is
    ``total_requests * (1 + max_retries_per_request)``.
    """
    if policy.per_cycle_limit < 1:
        raise ValueError("per_cycle_limit must be >= 1")
    worst_case_cycle = plan.total_requests * (1 + max(0, int(max_retries_per_request)))
    if worst_case_cycle > policy.per_cycle_limit:
        raise OddspapiBudgetError(
            "oddspapi_cycle_budget_exceeded "
            f"planned={plan.total_requests} worst_case={worst_case_cycle} "
            f"limit={policy.per_cycle_limit}"
        )
    projected = int(monthly_used_estimate) + policy.projected_monthly(worst_case_cycle)
    if projected > policy.monthly_limit:
        raise OddspapiBudgetError(
            "oddspapi_monthly_budget_exceeded "
            f"used={monthly_used_estimate} projected={projected} limit={policy.monthly_limit}"
        )


def bounded_qualification_plan(
    *,
    tournament_ids: Iterable[int],
    books: Sequence[str],
    discovery_book: str,
    policy: OddspapiBudgetPolicy,
    discovery_performed: bool,
    slot: datetime,
) -> tuple[OddspapiRequestPlan, tuple[int, ...]]:
    """Choose complete multi-book tournament batches, never an over-cap plan.

    Preserve the existing request ledger and physical attempt cap. The
    calendar projection is a conservative planning bound, not account usage.
    Rotate the deterministic ordering each UTC hour for stable busy slates;
    changing slate membership does not guarantee a maximum wait.
    """
    if slot.tzinfo is None or slot.utcoffset() is None:
        raise ValueError("slot must be timezone-aware")
    if policy.tournaments_per_call < 1 or policy.cycles_per_month < 1 or policy.per_cycle_limit < 1:
        raise ValueError("invalid budget policy")
    ids = tuple(sorted({int(value) for value in tournament_ids}))
    clean_books = tuple(dict.fromkeys(str(b).strip() for b in books if str(b).strip()))
    if ids and not clean_books:
        raise ValueError("books must be non-empty when tournaments are planned")
    limit = policy.effective_cycle_limit
    discovery = int(discovery_performed)
    if discovery > limit:
        raise OddspapiBudgetError("discovery exceeds effective cycle limit")
    chunks = max(0, limit - discovery) // max(1, len(clean_books))
    capacity = chunks * policy.tournaments_per_call
    if ids and capacity < len(ids):
        # datetime.timestamp is UTC-normalized for aware datetimes.
        offset = int(slot.timestamp() // 3600) % len(ids)
        ordered = ids[offset:] + ids[:offset]
        selected = ordered[:capacity]
    else:
        selected = ids
    plan = plan_oddspapi_qualification(
        tournament_ids=selected, books=clean_books, discovery_book=discovery_book,
        policy=policy, include_discovery=discovery_performed,
    )
    # Discovery may already have occurred even when no identity was mapped.
    if discovery_performed and not selected:
        plan = OddspapiRequestPlan((), (), 1, 0, 1)
    enforce_oddspapi_budget(plan, policy=policy)
    return plan, tuple(value for value in ids if value not in selected)


def qualification_odds_required(*, manager_consensus_count: int) -> bool:
    """Rule A: zero Manager consensus means zero qualification odds requests."""
    return int(manager_consensus_count) > 0


@dataclass(frozen=True)
class SchedulingItem:
    match_id: int
    tournament_id: int
    scheduled_start: datetime
    has_cached_identity: bool


@dataclass(frozen=True)
class SchedulingOutcome:
    scheduled_match_ids: tuple[int, ...]
    deferred_match_ids: tuple[int, ...]
    scheduled_tournament_ids: tuple[int, ...]
    planned_requests: int
    needs_discovery: bool


def schedule_oddspapi_work(
    items: Iterable[SchedulingItem],
    *,
    books: Sequence[str],
    policy: OddspapiBudgetPolicy,
) -> SchedulingOutcome:
    """Deterministically schedule which matches get priced within the cycle ceiling.

    Scheduling rule (market-fetch ordering only; never model scores):

    1. cached OddsPapi identity first, then earliest scheduled start, then match_id;
    2. include a match for free when its tournament is already scheduled;
    3. otherwise tentatively add the tournament and recompute
       ``books * ceil(tournaments / tournaments_per_call) + discovery``; commit
       only if it stays within ``per_cycle_limit``, else defer the match.

    Deferred matches stay fail-closed (unpriced) and are re-considered next cycle.
    """
    ordered = sorted(
        items,
        key=lambda item: (
            0 if item.has_cached_identity else 1,
            item.scheduled_start,
            item.match_id,
        ),
    )
    clean_books = tuple(dict.fromkeys(str(b).strip() for b in books if str(b).strip()))
    if not clean_books:
        raise ValueError("books must be non-empty")
    scheduled_tournaments: list[int] = []
    scheduled_matches: list[int] = []
    deferred_matches: list[int] = []
    scheduled_need_discovery = False

    for item in ordered:
        if item.tournament_id in scheduled_tournaments:
            scheduled_matches.append(item.match_id)
            if not item.has_cached_identity:
                scheduled_need_discovery = True
            continue
        candidate = scheduled_tournaments + [item.tournament_id]
        chunks = ceil(len(candidate) / policy.tournaments_per_call)
        needs_discovery = scheduled_need_discovery or not item.has_cached_identity
        requests = len(clean_books) * chunks + (1 if needs_discovery else 0)
        if requests > policy.per_cycle_limit:
            deferred_matches.append(item.match_id)
            continue
        scheduled_tournaments.append(item.tournament_id)
        scheduled_matches.append(item.match_id)
        scheduled_need_discovery = needs_discovery

    return SchedulingOutcome(
        scheduled_match_ids=tuple(scheduled_matches),
        deferred_match_ids=tuple(deferred_matches),
        scheduled_tournament_ids=tuple(scheduled_tournaments),
        planned_requests=len(clean_books) * ceil(len(scheduled_tournaments) / policy.tournaments_per_call)
        + (1 if scheduled_need_discovery and scheduled_tournaments else 0),
        needs_discovery=bool(scheduled_tournaments) and scheduled_need_discovery,
    )


__all__ = [
    "OddspapiBudgetError",
    "OddspapiBudgetPolicy",
    "OddspapiRequestPlan",
    "SchedulingItem",
    "SchedulingOutcome",
    "bounded_qualification_plan",
    "enforce_oddspapi_budget",
    "plan_oddspapi_qualification",
    "qualification_odds_required",
    "schedule_oddspapi_work",
]
