"""API-Tennis completed-match statistics bridge for Agent 2 history.

API-Tennis returns per-player match statistics inline with ``get_fixtures``. This
module converts only reproducible match-period serve-point rows into the canonical
append-only ``match_stat_observations`` ledger. It never backdates visibility: both
``source_observed_at`` and ``as_of`` are the local receive timestamp.

The parser fails closed for Agent 2's core point history. A player pair is persisted
only when both players expose first-serve and second-serve point totals, allowing
service points played and return points won to be derived without inventing values.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg

from sports_edge_tennis.data.contracts import MatchStatLine
from sports_edge_tennis.data.source_revision_authority import (
    AdmissionClassification,
    OrderBasis,
    StatBundle,
    admit_completed_stat_bundle,
    ensure_source_integrity_tables,
)
from sports_edge_tennis.data.sources.api_tennis_live import (
    SOURCE_SYSTEM,
    ApiTennisIngestedMatch,
)

STAT_DATASET = "api_tennis_completed_match_stats"
STAT_ADAPTER_VERSION = "API_TENNIS_MATCH_STATS_V1"

# The material identity fields of one API-Tennis receipt. A receipt that differs
# only in an incidental top-level presentation string is a duplicate; a receipt
# that differs in any field here is a competing claim for the same event.
_EVENT_FIELDS = (
    "first_player_key",
    "second_player_key",
    "event_first_player",
    "event_second_player",
    "tournament_key",
    "event_type_type",
    "event_round",
    "event_surface",
    "event_date",
    "event_time",
    "event_status",
    "event_winner",
    "event_final_result",
)


@dataclass(frozen=True)
class ParsedPlayerPointStats:
    player_key: str
    first_serve_points_won: int
    first_serve_points_total: int
    second_serve_points_won: int
    second_serve_points_total: int
    aces: int | None = None
    double_faults: int | None = None
    break_points_saved: int | None = None
    break_points_faced: int | None = None

    @property
    def service_points_played(self) -> int:
        return self.first_serve_points_total + self.second_serve_points_total

    @property
    def service_points_won(self) -> int:
        return self.first_serve_points_won + self.second_serve_points_won


@dataclass(frozen=True)
class ParsedMatchPointStats:
    first: ParsedPlayerPointStats
    second: ParsedPlayerPointStats


@dataclass(frozen=True)
class StatsPersistOutcome:
    eligible_matches: int
    inserted_rows: int
    existing_rows: int
    skipped_matches: int
    skip_reason_counts: tuple[tuple[str, int], ...] = ()

    @property
    def skip_reason_summary(self) -> str:
        if not self.skip_reason_counts:
            return "-"
        return ",".join(f"{reason}:{count}" for reason, count in self.skip_reason_counts)


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text if text and text != "-" else None


def _name(value: Any) -> str:
    return " ".join(str(value or "").strip().casefold().replace("_", " ").split())


def _int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _stat_rows(fixture: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    raw = fixture.get("statistics")
    if not isinstance(raw, list):
        return []
    return [
        row
        for row in raw
        if isinstance(row, Mapping) and _name(row.get("stat_period")) == "match"
    ]


def _parse_player(
    rows: Iterable[Mapping[str, Any]], player_key: str
) -> ParsedPlayerPointStats | None:
    first_won = first_total = second_won = second_total = None
    aces = double_faults = break_points_saved = break_points_faced = None

    for row in rows:
        if _text(row.get("player_key")) != player_key:
            continue
        stat_name = _name(row.get("stat_name"))
        if stat_name == "1st serve points won":
            first_won = _int(row.get("stat_won"))
            first_total = _int(row.get("stat_total"))
        elif stat_name == "2nd serve points won":
            second_won = _int(row.get("stat_won"))
            second_total = _int(row.get("stat_total"))
        elif stat_name == "aces":
            aces = _int(row.get("stat_value"))
        elif stat_name == "double faults":
            double_faults = _int(row.get("stat_value"))
        elif stat_name in {"break points saved", "break point saved"}:
            break_points_saved = _int(row.get("stat_won"))
            break_points_faced = _int(row.get("stat_total"))

    required = (first_won, first_total, second_won, second_total)
    if any(value is None for value in required):
        return None
    assert first_won is not None and first_total is not None
    assert second_won is not None and second_total is not None
    if first_won > first_total or second_won > second_total:
        return None
    if first_total + second_total <= 0:
        return None

    return ParsedPlayerPointStats(
        player_key=player_key,
        first_serve_points_won=first_won,
        first_serve_points_total=first_total,
        second_serve_points_won=second_won,
        second_serve_points_total=second_total,
        aces=aces,
        double_faults=double_faults,
        break_points_saved=break_points_saved,
        break_points_faced=break_points_faced,
    )


def _parse_api_tennis_match_point_stats_with_reason(
    fixture: Mapping[str, Any],
    *,
    completed_only: bool = True,
) -> tuple[ParsedMatchPointStats | None, str | None]:
    """Classify a receipt before admitting it to the completed-match point bridge."""
    if completed_only and _name(fixture.get("event_status")) not in {"finished", "completed"}:
        return None, "POINT_RECEIPT_NOT_COMPLETED"

    first_key = _text(fixture.get("first_player_key"))
    second_key = _text(fixture.get("second_player_key"))
    if first_key is None or second_key is None or first_key == second_key:
        return None, "MISSING_PLAYER_KEYS"

    rows = _stat_rows(fixture)
    if not rows:
        return None, "NO_MATCH_PERIOD_STATS"

    # Repeated identical recognized stats are harmless. Two different values for
    # the same player, match period and statistic have no ordering in this feed.
    checked: dict[tuple[str, str], tuple[int | None, ...]] = {}
    for row in rows:
        key = _text(row.get("player_key"))
        if key not in (first_key, second_key):
            continue
        stat = _name(row.get("stat_name"))
        if stat == "break point saved":
            stat = "break points saved"
        if stat in (
            "1st serve points won",
            "2nd serve points won",
            "break points saved",
        ):
            value: tuple[int | None, ...] = (
                _int(row.get("stat_won")),
                _int(row.get("stat_total")),
            )
        elif stat in ("aces", "double faults"):
            value = (_int(row.get("stat_value")),)
        else:
            continue
        signature = (key, stat)
        if signature in checked and checked[signature] != value:
            return None, "CONFLICTING_PLAYER_STATS"
        checked[signature] = value

    first = _parse_player(rows, first_key)
    second = _parse_player(rows, second_key)
    if first is None and second is None:
        return None, "BOTH_PLAYERS_INCOMPLETE"
    if first is None:
        return None, "FIRST_PLAYER_INCOMPLETE"
    if second is None:
        return None, "SECOND_PLAYER_INCOMPLETE"
    return ParsedMatchPointStats(first=first, second=second), None


def parse_api_tennis_match_point_stats(
    fixture: Mapping[str, Any],
) -> ParsedMatchPointStats | None:
    parsed, _reason = _parse_api_tennis_match_point_stats_with_reason(fixture, completed_only=False)
    return parsed


def _line(player: ParsedPlayerPointStats, opponent: ParsedPlayerPointStats) -> MatchStatLine:
    return_points_won = opponent.service_points_played - opponent.service_points_won
    if return_points_won < 0:
        raise ValueError("derived return points won cannot be negative")
    return MatchStatLine(
        first_serve_points_won=player.first_serve_points_won,
        second_serve_points_won=player.second_serve_points_won,
        service_points_played=player.service_points_played,
        return_points_won=return_points_won,
        aces=player.aces,
        double_faults=player.double_faults,
        break_points_saved=player.break_points_saved,
        break_points_faced=player.break_points_faced,
    )


def _fixture_map(
    fixtures: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, tuple[Mapping[str, Any], tuple[Any, ...]]], set[str]]:
    """Index receipts by event key and detect competing claims per event.

    Two receipts for one event are ambiguous when they differ in any material
    field (identity, status, players, result) or in the parsed statistics. An
    ambiguous event is withheld as a whole in either submission order; it never
    contributes partial statistics from the first row seen.
    """
    by_event: dict[str, tuple[Mapping[str, Any], tuple[Any, ...]]] = {}
    ambiguous: set[str] = set()
    for fixture in fixtures:
        event_key = _text(fixture.get("event_key"))
        if event_key is None:
            continue
        parsed, reason = _parse_api_tennis_match_point_stats_with_reason(fixture)
        value = (tuple(fixture.get(k) for k in _EVENT_FIELDS), parsed, reason)
        if event_key in by_event and by_event[event_key][1] != value:
            ambiguous.add(event_key)
        else:
            by_event.setdefault(event_key, (fixture, value))
    return by_event, ambiguous


def prepare_stat_receipts(
    conn: psycopg.Connection,
    fixtures: Iterable[Mapping[str, Any]],
    ingested_matches: tuple[ApiTennisIngestedMatch, ...],
) -> tuple[
    list[tuple[ApiTennisIngestedMatch, ParsedMatchPointStats, Mapping[str, Any]]],
    dict[str, int],
]:
    """Withhold ambiguous events and unbound ordered identities before admission.

    A same-event conflict is refused in either order, so a batch cannot leak the
    first-seen row when the provider sent two competing claims. The ordered player
    identities must also agree with the persisted source-player mapping.
    """
    by_event, ambiguous = _fixture_map(fixtures)
    eligible: list[tuple[ApiTennisIngestedMatch, ParsedMatchPointStats, Mapping[str, Any]]] = []
    reasons: dict[str, int] = {}
    seen: set[tuple[str, int, int, int]] = set()
    for accepted in ingested_matches:
        event = accepted.source_match_id
        key = (event, accepted.match_id, accepted.player_1_id, accepted.player_2_id)
        if key in seen:
            continue
        seen.add(key)
        found = by_event.get(event)
        if event in ambiguous:
            reason = "CONFLICTING_STAT_RECEIPTS"
        elif found is None:
            reason = "MISSING_INGESTED_FIXTURE"
        else:
            fixture, (_, parsed, reason) = found
            if parsed is not None:
                eligible.append((accepted, parsed, fixture))
                continue
        _increment_reason(reasons, reason or "UNKNOWN_PARSE_GAP")
    if not eligible:
        return [], reasons

    keys = sorted(
        {
            player.player_key
            for _, stats, _ in eligible
            for player in (stats.first, stats.second)
        }
    )
    mappings = dict(
        conn.execute(
            """
            SELECT source_player_id, player_id FROM player_source_ids
            WHERE source_system = %s AND source_player_id = ANY(%s)
            """,
            (SOURCE_SYSTEM, keys),
        ).fetchall()
    )
    bound: list[tuple[ApiTennisIngestedMatch, ParsedMatchPointStats, Mapping[str, Any]]] = []
    for match, stats, fixture in eligible:
        player_ids = (
            mappings.get(stats.first.player_key),
            mappings.get(stats.second.player_key),
        )
        if (
            player_ids == (match.player_1_id, match.player_2_id)
            and player_ids[0] != player_ids[1]
        ):
            bound.append((match, stats, fixture))
        else:
            _increment_reason(reasons, "STAT_SOURCE_ID_MISMATCH")
    return bound, reasons


def _canonical_orientation(
    conn: psycopg.Connection,
    ingested: ApiTennisIngestedMatch,
    parsed: ParsedMatchPointStats,
    at: datetime,
) -> tuple[int, int, ParsedPlayerPointStats, ParsedPlayerPointStats]:
    """Return the pair in canonical match order, swapping a mirrored provider order.

    The authority rejects a swapped identity rather than guessing. A provider that
    sends the same fixture with its participants reversed is still the same match;
    the adapter is the layer that knows this and normalises it. Unrelated identities
    are left untouched and remain rejected downstream.
    """
    row = conn.execute(
        """
        SELECT player_1_id, player_2_id
        FROM match_versions
        WHERE match_id = %s AND as_of <= %s AND source_observed_at <= %s
        ORDER BY as_of DESC, match_version_id DESC
        LIMIT 1
        """,
        (ingested.match_id, at, at),
    ).fetchone()
    if row is not None and (int(row[0]), int(row[1])) == (
        ingested.player_2_id,
        ingested.player_1_id,
    ):
        return ingested.player_2_id, ingested.player_1_id, parsed.second, parsed.first
    return ingested.player_1_id, ingested.player_2_id, parsed.first, parsed.second


def _start_ingest_run(conn: psycopg.Connection, received_at: datetime) -> int:
    return int(
        conn.execute(
            """
            INSERT INTO ingest_runs (
                source_system, source_dataset, started_at, status, source_version
            ) VALUES (%s, %s, %s, 'RUNNING', %s)
            RETURNING ingest_run_id
            """,
            (SOURCE_SYSTEM, STAT_DATASET, received_at, STAT_ADAPTER_VERSION),
        ).fetchone()[0]
    )


def _increment_reason(counts: dict[str, int], reason: str) -> None:
    counts[reason] = counts.get(reason, 0) + 1


def _reason_counts(counts: Mapping[str, int]) -> tuple[tuple[str, int], ...]:
    return tuple(sorted((reason, int(count)) for reason, count in counts.items() if count > 0))


def _emit_stats_telemetry(outcome: StatsPersistOutcome) -> None:
    print(
        "API_TENNIS_MATCH_STATS_DETAIL "
        f"eligible_matches={outcome.eligible_matches} "
        f"inserted_rows={outcome.inserted_rows} "
        f"existing_rows={outcome.existing_rows} "
        f"skipped_matches={outcome.skipped_matches} "
        f"skip_reasons={outcome.skip_reason_summary}",
        flush=True,
    )


def persist_api_tennis_match_stats(
    conn: psycopg.Connection,
    *,
    fixtures: Iterable[Mapping[str, Any]],
    ingested_matches: tuple[ApiTennisIngestedMatch, ...],
    received_at: datetime,
    order_basis: OrderBasis = OrderBasis.LOCAL_RECEIPT,
) -> StatsPersistOutcome:
    prepared, skip_reasons = prepare_stat_receipts(conn, fixtures, ingested_matches)
    eligible: list[tuple[ApiTennisIngestedMatch, ParsedMatchPointStats]] = [
        (ingested, parsed) for ingested, parsed, _fixture in prepared
    ]
    skipped = sum(skip_reasons.values())
    frozen_reasons = _reason_counts(skip_reasons)
    if not eligible:
        outcome = StatsPersistOutcome(0, 0, 0, skipped, frozen_reasons)
        _emit_stats_telemetry(outcome)
        return outcome

    ensure_source_integrity_tables(conn)
    ingest_run_id = _start_ingest_run(conn, received_at)
    inserted = 0
    existing = 0
    for ingested, parsed in eligible:
        p1_id, p2_id, first, second = _canonical_orientation(
            conn, ingested, parsed, received_at
        )
        line_1 = _line(first, second)
        line_2 = _line(second, first)
        bundle = StatBundle(
            match_id=ingested.match_id,
            player_1_id=p1_id,
            player_2_id=p2_id,
            player_1=line_1,
            player_2=line_2,
            source_system=SOURCE_SYSTEM,
            source_record_id=f"{ingested.source_match_id}:match_stats",
            source_observed_at=received_at,
            as_of=received_at,
            # The legacy backfill has no source revision. When it explicitly opts
            # into the effective-clock basis, a strictly later receipt is an
            # ordered correction and an equal clock stays ambiguous. The daily
            # history refresh keeps the strict LOCAL_RECEIPT default, which
            # contests any differing later local receipt.
            order_basis=order_basis,
            ingest_run_id=ingest_run_id,
            observation_record_ids=(
                f"{ingested.source_match_id}:{first.player_key}:match_stats",
                f"{ingested.source_match_id}:{second.player_key}:match_stats",
            ),
        )
        admission = admit_completed_stat_bundle(conn, bundle)
        if admission.accepted:
            inserted += admission.inserted_rows
        elif admission.classification in {
            AdmissionClassification.REDUNDANT_RECEIPT,
            AdmissionClassification.IDENTICAL_DUPLICATE,
            AdmissionClassification.DELAYED_DUPLICATE,
        }:
            existing += 2
        else:
            skipped += 1
            _increment_reason(skip_reasons, admission.classification.value)

    frozen_reasons = _reason_counts(skip_reasons)
    conn.execute(
        """
        UPDATE ingest_runs
        SET finished_at = %s,
            status = 'COMPLETED',
            rows_seen = %s,
            rows_inserted = %s,
            rows_rejected = 0,
            error_summary = '[]'::jsonb
        WHERE ingest_run_id = %s
        """,
        (received_at, len(eligible) * 2, inserted, ingest_run_id),
    )
    outcome = StatsPersistOutcome(len(eligible), inserted, existing, skipped, frozen_reasons)
    _emit_stats_telemetry(outcome)
    return outcome


__all__ = [
    "ParsedMatchPointStats",
    "ParsedPlayerPointStats",
    "StatsPersistOutcome",
    "parse_api_tennis_match_point_stats",
    "persist_api_tennis_match_stats",
]
