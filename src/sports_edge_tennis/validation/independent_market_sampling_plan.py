"""Offline planning only for selection-independent engineering capture.

A plan is not authorization, provider entitlement, a request, or a scheduler.
Input population must be supplied from an independently frozen fixture census.
No prediction, confidence, Manager, price or outcome fields drive selection.
"""
from __future__ import annotations

from datetime import datetime
from typing import Iterable, Mapping

MAX_ENGINEERING_ATTEMPTS = 4
MAX_TOURNAMENTS_PER_GROUP = 5
SUPPORTED_TOURS = ("ATP_MAIN", "CHALLENGER")


def plan_cycle(
    fixtures: Iterable[Mapping[str, object]], *,
    cutoff: datetime, window_end: datetime, cycle_index: int,
    bookmaker_codes: Iterable[str], remaining_attempts: int | None,
    population_reference: str,
) -> dict[str, object]:
    """Rotate through disjoint, explicitly verified tournament groups.

    Each nonempty plan reserves one discovery attempt and at most three board
    attempts, even if entitlement is larger. Never carry unknown allowance into
    a positive plan. Fresh provider-account checks and permission are still
    required by the existing capture implementation, outside this planner.
    """
    if any(t.tzinfo is None or t.utcoffset() is None for t in (cutoff, window_end)):
        raise ValueError("timezone-aware planning clocks required")
    if not cutoff < window_end:
        raise ValueError("future observation window required")
    if type(cycle_index) is not int or cycle_index < 0:
        raise ValueError("nonnegative rotation index required")
    if not isinstance(population_reference, str) or not population_reference.strip():
        raise ValueError("frozen input reference required")
    if remaining_attempts is not None and (
        type(remaining_attempts) is not int or remaining_attempts < 0
    ):
        raise ValueError("invalid remaining attempt estimate")
    books = list(bookmaker_codes)
    if any(not isinstance(b, str) or not b or b.strip() != b for b in books):
        raise ValueError("explicit bookmaker codes required")
    if len(books) != len(set(books)):
        raise ValueError("duplicate bookmaker")
    books.sort()
    groups = {tour: {} for tour in SUPPORTED_TOURS}
    excluded = []
    seen = set()
    provider_tours = {}
    for row in fixtures:
        mid = row["match_id"]
        if type(mid) is not int or mid <= 0 or mid in seen:
            raise ValueError("invalid or duplicate canonical match ID")
        seen.add(mid)
        tour = row.get("tour")
        start = row.get("scheduled_start_at")
        if not isinstance(start, datetime) or start.tzinfo is None or start.utcoffset() is None:
            reason = "START_UNKNOWN"
        elif not cutoff < start < window_end:
            reason = "OUTSIDE_WINDOW"
        elif tour not in SUPPORTED_TOURS:
            reason = "OUTSIDE_TOUR_SCOPE"
        elif row.get("tournament_crosswalk_verified") is not True:
            reason = "TOURNAMENT_CROSSWALK_UNVERIFIED"
        else:
            provider_id = row.get("provider_tournament_id")
            if type(provider_id) is not int or provider_id <= 0:
                reason = "PROVIDER_TOURNAMENT_ID_UNRESOLVED"
            else:
                prior_tour = provider_tours.setdefault(provider_id, tour)
                if prior_tour != tour:
                    raise ValueError("conflicting verified tournament tour")
                groups[tour].setdefault(provider_id, []).append(mid)
                continue
        excluded.append({"match_id":mid,"reason":reason})
    # Interleave tours rather than allowing a larger tour to consume every slot.
    chunks = {}
    for tour in SUPPORTED_TOURS:
        ids = sorted(groups[tour])
        chunks[tour] = [ids[i:i+MAX_TOURNAMENTS_PER_GROUP]
                        for i in range(0,len(ids),MAX_TOURNAMENTS_PER_GROUP)]
    rotation = []
    for i in range(max(map(len,chunks.values()))):
        for tour in SUPPORTED_TOURS:
            if i < len(chunks[tour]):
                rotation.append((tour,chunks[tour][i]))
    result = {
        "status":"PLAN_ONLY",
        "execution_authorized":False,
        "provider_calls":0,
        "population_reference":population_reference,
        "population_count":len(seen),
        "cutoff":cutoff.isoformat(),
        "window_end":window_end.isoformat(),
        "cycle_index":cycle_index,
        "eligible_groups":len(rotation),
        "excluded":sorted(excluded,key=lambda x:x["match_id"]),
        "selected_match_ids":[],
        "deferred_match_ids":sorted(mid for tour in groups.values()
                                    for mids in tour.values() for mid in mids),
        "planned_attempts":[],
        "planned_attempt_count":0,
        "independent_population_verified":False,
        "account_allowance_verified":False,
    }
    if remaining_attempts is None or remaining_attempts < 2 or not books or not rotation:
        result["status"]="BLOCKED_NO_PLANNING_ALLOWANCE_OR_INPUT"
        return result
    tour, ids = rotation[cycle_index % len(rotation)]
    selected = sorted(mid for tid in ids for mid in groups[tour][tid])
    # Rotate the bookmaker order on successive visits to the selected group.
    offset = (cycle_index // len(rotation)) % len(books)
    rotated = books[offset:] + books[:offset]
    budget = min(MAX_ENGINEERING_ATTEMPTS,remaining_attempts)
    attempts = [{"purpose":"DISCOVERY","provider_tournament_ids":ids}]
    attempts.extend({"purpose":"BOARD","provider_tournament_ids":ids,"bookmaker":b}
                    for b in rotated[:budget-1])
    result.update({
        "selected_tour":tour,
        "selected_match_ids":selected,
        "deferred_match_ids":sorted(set(result["deferred_match_ids"])-set(selected)),
        "planned_attempts":attempts,
        "planned_attempt_count":len(attempts),
    })
    return result
