"""Selection-independent daily completeness export.

This is the missing daily companion to
:mod:`sports_edge_tennis.validation.independent_acquisition_census`. It walks
UTC scheduled days, counts persisted internal evidence for every eligible
main-draw ATP/Challenger singles fixture, and writes a deterministic JSON
envelope. It is "independent" in the sense that it never filters on model
selection, Manager consensus, publication or a dashboard pick.

It does **not** invent an official denominator. Without an independently
licensed, provably complete source census every official field stays ``null``
and the day remains ``INTERNAL_EVIDENCE_ONLY``. Missing evidence is reported as
missing, never as zero coverage.

Read-only: callers must supply a connection already restricted to reads; the
module never writes, calls a provider or consumes quota.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Mapping

from sports_edge_tennis.validation.independent_acquisition_census import (
    FIELDS,
    census,
    summarize,
)

VERSION = "INDEPENDENT_DAILY_COMPLETENESS_EXPORT_V1"
TOURS = ("ATP_MAIN", "CHALLENGER")


def _utc(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} requires an explicit timezone")
    return value.astimezone(UTC)


def _day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, UTC)
    return start, start + timedelta(days=1)


def _canonical(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def digest(payload: Mapping[str, Any]) -> str:
    """SHA256 over the canonical JSON form of *payload*."""
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _tour_block(fixtures: list[Mapping[str, Any]], tour: str) -> dict[str, Any]:
    rows = [row for row in fixtures if row["tour"] == tour]
    summary = summarize(rows)
    return {
        "tour": tour,
        "eligible": summary["internal_eligible"],
        "counts": summary["counts"],
        "rates": summary["internal_rates"],
        "missing_match_ids": summary["missing_match_ids"],
        "unissued_match_ids": summary["unissued_internal"],
        "status": summary["status"],
    }


def export_day(
    conn,
    *,
    day: date,
    cutoff: datetime,
    generated_at: datetime,
) -> dict[str, Any]:
    """Export one UTC scheduled day at a retrospective cutoff."""
    if isinstance(day, datetime):
        raise ValueError("day must be a date, not a datetime")
    cutoff = _utc(cutoff, "cutoff")
    generated_at = _utc(generated_at, "generated_at")
    start, end = _day_bounds(day)
    if cutoff < end:
        raise ValueError("retrospective daily export requires cutoff >= end of day")
    if generated_at < cutoff:
        raise ValueError("generated_at cannot precede cutoff")
    result = census(
        conn, cutoff=cutoff, start=start, end=end, require_future=False
    )
    fixtures = result["fixtures"]
    return {
        "version": VERSION,
        "day_utc": day.isoformat(),
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "cutoff": cutoff.isoformat(),
        "generated_at": generated_at.isoformat(),
        "denominator": result["denominator"],
        "official_eligible": None,
        "official_coverage": None,
        "independent_tournament_verification": None,
        "verified_orientation": None,
        "original_time_qualified": None,
        "provider_attempt_coverage": None,
        "eligible": result["internal_eligible"],
        "counts": result["counts"],
        "rates": result["internal_rates"],
        "missing_match_ids": result["missing_match_ids"],
        "unissued_match_ids": result["unissued_internal"],
        "tours": {tour: _tour_block(fixtures, tour) for tour in TOURS},
        "fixtures": fixtures,
        "status": result["status"],
        "operational_acceptance": False,
        "provider_calls": 0,
        "database_writes": 0,
        "limitations": list(result["limitations"]),
    }


def export_window(
    conn,
    *,
    start_day: date,
    end_day: date,
    cutoff: datetime,
    generated_at: datetime,
) -> dict[str, Any]:
    """Export an inclusive range of UTC scheduled days.

    ``end_day`` is the last exported day, not an exclusive boundary.
    """
    if end_day < start_day:
        raise ValueError("end_day cannot precede start_day")
    cutoff = _utc(cutoff, "cutoff")
    generated_at = _utc(generated_at, "generated_at")
    days = []
    day = start_day
    while day <= end_day:
        days.append(export_day(conn, day=day, cutoff=cutoff, generated_at=generated_at))
        day += timedelta(days=1)
    totals = {field: sum(entry["counts"][field] for entry in days) for field in FIELDS}
    eligible = sum(entry["eligible"] for entry in days)
    payload = {
        "version": VERSION,
        "kind": "WINDOW",
        "start_day": start_day.isoformat(),
        "end_day": end_day.isoformat(),
        "cutoff": cutoff.isoformat(),
        "generated_at": generated_at.isoformat(),
        "days": days,
        "totals": {
            "eligible": eligible,
            "counts": totals,
            "rates": {
                field: (count / eligible if eligible else None)
                for field, count in totals.items()
            },
        },
        "official_eligible": None,
        "official_coverage": None,
        "independent_verification": None,
        "status": "INTERNAL_EVIDENCE_ONLY",
        "operational_acceptance": False,
        "provider_calls": 0,
        "database_writes": 0,
    }
    payload["sha256"] = digest(payload)
    return payload


__all__ = ["VERSION", "TOURS", "digest", "export_day", "export_window"]
