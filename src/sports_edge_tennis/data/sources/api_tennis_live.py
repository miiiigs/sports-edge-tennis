from __future__ import annotations

import json
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo

import psycopg

from ..cross_provider_reconciliation import MAX_START_DELTA_MINUTES, CrossProviderIdentityAmbiguous
from ..hashing import source_hash
from ..normalize import collapse_whitespace, matches_set_count, mentions_australian_open
from ..repository import HistoricalRepository, MatchLocator
from .api_tennis_round import canonical_tournament_round, explicit_qualifying_round_code

SOURCE_SYSTEM = "API_TENNIS"
SOURCE_DATASET = "api_tennis_scheduled_fixtures"
ADAPTER_VERSION = "API_TENNIS_SOURCE_A_V1"

_SUPPORTED_COMPETITION_TIERS = {
    "GRAND_SLAM",
    "MASTERS_1000",
    "ATP_TOUR",
    "ATP_500",
    "ATP_250",
    "CHALLENGER",
}
_SURFACE_MAP = {
    "hard": "HARD",
    "indoor hard": "HARD",
    "hard (indoor)": "HARD",
    "clay": "CLAY",
    "grass": "GRASS",
    "carpet": "CARPET",
}
_STATUS_MAP = {
    "not started": "SCHEDULED",
    "notstarted": "SCHEDULED",
    "scheduled": "SCHEDULED",
    "upcoming": "SCHEDULED",
    "postponed": "POSTPONED",
    "cancelled": "CANCELLED",
    "canceled": "CANCELLED",
    "walkover": "WALKOVER",
    "walk over": "WALKOVER",
    "retired": "RETIRED",
    "awarded": "DEFAULTED",
    "finished": "COMPLETED",
    "completed": "COMPLETED",
}
_ATP_MAIN_TYPE_TOKENS = {
    "atp singles",
    "atp main singles",
    "atp men singles",
    "atp mens singles",
    "atp men's singles",
}
_CHALLENGER_TYPE_TOKENS = {
    "atp challenger singles",
    "atp challenger men singles",
    "atp challenger mens singles",
    "atp challenger men's singles",
    "challenger singles",
    "challenger men singles",
    "challenger mens singles",
    "challenger men's singles",
}
_AO_CANONICAL_NAME = "Australian Open"
_AO_REVIEWED_ALIASES = {
    "australian open": _AO_CANONICAL_NAME,
    # The 2026 ingestion split the same provider tournament (source id 1236)
    # across two editions solely because of this provider name variant. The
    # reviewed future mapping keeps one canonical edition identity.
    "atp australian open": _AO_CANONICAL_NAME,
}
_MAIN_DRAW_ROUNDS = {"R128", "R64", "R32", "R16", "QF", "SF", "F"}
_QUALIFYING_ROUNDS = {"Q1", "Q2", "Q3"}


class ApiTennisSourceAError(ValueError):
    """Raised when an API-Tennis scheduled fixture cannot be safely normalized."""


@dataclass(frozen=True)
class ApiTennisFixtureRecord:
    source_match_id: str
    tournament_source_id: str
    first_player_source_id: str
    second_player_source_id: str
    first_player_name: str
    second_player_name: str
    tournament_name: str
    event_type_type: str
    match_start_at: datetime
    match_status: str
    tour_scope: str
    competition_tier: str
    season_year: int
    edition_name: str
    tournament_start_date: date
    source_observed_at: datetime
    as_of: datetime
    source_record_hash: str
    source_version_hash: str
    source_record_locator: str
    source_row_number: int
    raw_fields: dict[str, Any]
    surface: str | None = None
    round_code: str | None = None
    best_of_sets: int = 3
    qualifying_flag: bool = False


@dataclass(frozen=True)
class ApiTennisIngestedMatch:
    source_match_id: str
    match_id: int
    match_version_id: int
    player_1_id: int
    player_2_id: int
    match_status: str
    #: Scheduled start of the version that was just persisted. Kept on the
    #: outcome so the live runner can refuse to target a retrospective backfill.
    match_start_at: datetime | None = None


@dataclass(frozen=True)
class ApiTennisIngestOutcome:
    rows_seen: int
    rows_ingested: int
    rows_rejected: int
    status: str
    matches: tuple[ApiTennisIngestedMatch, ...] = ()
    rejected_rows: tuple[dict[str, object], ...] = ()


# These top-level presentation annotations are unused by fixture, result,
# scoring, odds and point ingestion. Unknown fields stay in the comparison.
_INCIDENTAL_FIXTURE_FIELDS = frozenset({
    "event_test_note", "event_first_player_logo", "event_second_player_logo",
    "first_player_logo", "second_player_logo", "tournament_logo",
})


def _fixture_receipt_fingerprint(row: Mapping[str, Any], *, alias: bool = False) -> str:
    relevant = {
        key: value for key, value in row.items()
        if not (key in _INCIDENTAL_FIXTURE_FIELDS and (value is None or isinstance(value, str)))
        and not (alias and key == "event_key")
    }
    return json.dumps(relevant, sort_keys=True, allow_nan=False)


def _inconsistent_aliases(conn, records: list[ApiTennisFixtureRecord]) -> set[str]:
    """Keep conflicting versions for a potential single match out of one receipt.

    Compatible aliases keep their exact source IDs. Two established, different
    canonical IDs are independent fixtures. A new alias with several plausible
    canonical IDs needs the same conservative treatment as the reuse resolver.
    """
    if len(records) < 2:
        return set()
    known = dict(conn.execute(
        "SELECT source_match_id, match_id FROM match_source_ids "
        "WHERE source_system = %s AND source_match_id = ANY(%s)",
        (SOURCE_SYSTEM, [r.source_match_id for r in records]),
    ).fetchall())
    by_match: dict[int, list[ApiTennisFixtureRecord]] = {}
    by_pair: dict[tuple, list[ApiTennisFixtureRecord]] = {}
    for r in records:
        if r.source_match_id in known:
            by_match.setdefault(known[r.source_match_id], []).append(r)
        key = (r.tournament_source_id, r.season_year, r.tour_scope, r.competition_tier,
               tuple(sorted((r.first_player_source_id, r.second_player_source_id))))
        by_pair.setdefault(key, []).append(r)
    ambiguous: set[str] = set()

    def compare_group(group: list[ApiTennisFixtureRecord]) -> None:
        if len(group) < 2:
            return
        mapped_ids = {known[r.source_match_id] for r in group if r.source_match_id in known}
        if len(mapped_ids) > 1:
            ambiguous.update(r.source_match_id for r in group if r.source_match_id not in known)
            return
        try:
            versions = {_fixture_receipt_fingerprint(r.raw_fields, alias=True) for r in group}
        except (TypeError, ValueError):
            ambiguous.update(r.source_match_id for r in group)
            return
        if len(versions) > 1:
            ambiguous.update(r.source_match_id for r in group)

    for group in by_match.values():
        compare_group(group)
    tolerance = timedelta(minutes=MAX_START_DELTA_MINUTES)
    for participants in by_pair.values():
        current: list[ApiTennisFixtureRecord] = []
        for r in sorted(participants, key=lambda x: x.match_start_at):
            if current and r.match_start_at - current[-1].match_start_at > tolerance:
                compare_group(current)
                current = []
            current.append(r)
        compare_group(current)
    return ambiguous


def _conflicting_batch_ids(rows: list[Mapping[str, Any]]) -> set[str]:
    """Retain uncertainty for one event with differing rows in one receipt.

    Compare JSON after the configured ingestion normalization. No supplier
    sequence is available to order different rows in the same response.
    """
    first_rows: dict[str, Mapping[str, Any]] = {}
    first_json: dict[str, str] = {}
    conflicting: set[str] = set()
    for row in rows:
        event_id = _safe_str(row.get("event_key"))
        if event_id is None or event_id in conflicting:
            continue
        if event_id not in first_rows:
            first_rows[event_id] = row
            continue
        try:
            if event_id not in first_json:
                first_json[event_id] = _fixture_receipt_fingerprint(first_rows[event_id])
            if _fixture_receipt_fingerprint(row) != first_json[event_id]:
                conflicting.add(event_id)
        except (TypeError, ValueError):
            # Non-JSON duplicates cannot be demonstrated identical.
            conflicting.add(event_id)
    return conflicting


def parse_api_tennis_fixtures(
    fixtures: Iterable[Mapping[str, Any]],
    *,
    received_at: datetime,
) -> tuple[list[ApiTennisFixtureRecord], list[dict[str, object]]]:
    records: list[ApiTennisFixtureRecord] = []
    rejected_rows: list[dict[str, object]] = []
    observed_received_at = _aware_utc(received_at, field_name="received_at")
    fixture_rows = list(fixtures)
    conflicts = _conflicting_batch_ids(fixture_rows)
    accepted_ids: set[str] = set()
    for row_number, fixture in enumerate(fixture_rows, start=1):
        try:
            record = _parse_fixture(fixture, row_number=row_number, received_at=observed_received_at)
            if record.source_match_id in conflicts:
                raise ApiTennisSourceAError("conflicting_fixture_in_receipt")
            if record.source_match_id in accepted_ids:
                raise ApiTennisSourceAError("duplicate_fixture_in_receipt")
            accepted_ids.add(record.source_match_id)
            records.append(record)
        except ApiTennisSourceAError as exc:
            rejected = {
                "row_number": row_number,
                "event_key": _safe_str(fixture.get("event_key")),
                "reason": str(exc),
            }
            if str(exc) == "unsupported_event_status":
                # Keep the provider's unmapped token so an intermittent status can be
                # diagnosed from ingest_runs.error_summary. It is never mapped here.
                rejected["raw_event_status"] = _bounded_token(fixture.get("event_status"))
            rejected_rows.append(rejected)
    return records, rejected_rows


def ingest_api_tennis_source_a_fixtures(
    conn: psycopg.Connection,
    fixtures: Iterable[Mapping[str, Any]],
    *,
    received_at: datetime,
    dry_run: bool = False,
) -> ApiTennisIngestOutcome:
    fixture_list = list(fixtures)
    if not fixture_list:
        return ApiTennisIngestOutcome(
            rows_seen=0,
            rows_ingested=0,
            rows_rejected=0,
            status="COMPLETED",
        )
    records, rejected_rows = parse_api_tennis_fixtures(fixture_list, received_at=received_at)
    if dry_run:
        status = _ingest_status(success_count=len(records), rejected_count=len(rejected_rows))
        return ApiTennisIngestOutcome(
            rows_seen=len(fixture_list),
            rows_ingested=0,
            rows_rejected=len(rejected_rows),
            status=status,
            rejected_rows=tuple(rejected_rows),
        )

    ambiguous = _inconsistent_aliases(conn, records)
    if ambiguous:
        rejected_rows.extend({"row_number": r.source_row_number, "event_key": r.source_match_id,
                              "reason": "conflicting_event_aliases_in_receipt"}
                             for r in records if r.source_match_id in ambiguous)
        records = [r for r in records if r.source_match_id not in ambiguous]

    ingest_run_id = _start_ingest_run(conn, received_at=_aware_utc(received_at, field_name="received_at"))
    repository = HistoricalRepository(conn, ingest_run_id)
    ingested: list[ApiTennisIngestedMatch] = []
    try:
        for record in records:
            # Serialize identity resolution for this provider event across workers.
            # The source-id unique index stays authoritative; this only prevents two
            # workers from both deciding to create a canonical match for one event.
            lock_key = _event_identity_lock_key(record.source_match_id)
            conn.execute("SELECT pg_advisory_lock(%s)", (lock_key,))
            try:
                _ensure_existing_event_identity(conn, record)
                locator = _persist_fixture(repository, record)
            except (ApiTennisSourceAError, CrossProviderIdentityAmbiguous) as exc:
                rejected_rows.append(
                    {
                        "event_key": record.source_match_id,
                        "reason": str(exc),
                    }
                )
                continue
            finally:
                conn.execute("SELECT pg_advisory_unlock(%s)", (lock_key,))
            ingested.append(
                ApiTennisIngestedMatch(
                    source_match_id=record.source_match_id,
                    match_id=locator.match_id,
                    match_version_id=locator.match_version_id,
                    player_1_id=locator.player_1_id,
                    player_2_id=locator.player_2_id,
                    match_status=record.match_status,
                    match_start_at=record.match_start_at,
                )
            )
        status = _ingest_status(success_count=len(ingested), rejected_count=len(rejected_rows))
        _finish_ingest_run(
            conn,
            ingest_run_id=ingest_run_id,
            status=status,
            rows_seen=len(fixture_list),
            rows_inserted=len(ingested),
            rows_rejected=len(rejected_rows),
            error_summary=rejected_rows,
        )
    except Exception:
        _finish_ingest_run(
            conn,
            ingest_run_id=ingest_run_id,
            status="FAILED",
            rows_seen=len(fixture_list),
            rows_inserted=len(ingested),
            rows_rejected=len(rejected_rows),
            error_summary=rejected_rows,
        )
        raise

    return ApiTennisIngestOutcome(
        rows_seen=len(fixture_list),
        rows_ingested=len(ingested),
        rows_rejected=len(rejected_rows),
        status=status,
        matches=tuple(ingested),
        rejected_rows=tuple(rejected_rows),
    )


def _ingest_status(*, success_count: int, rejected_count: int) -> str:
    if rejected_count == 0:
        return "COMPLETED"
    if success_count == 0:
        return "FAILED"
    return "PARTIAL"


def _event_identity_lock_key(source_match_id: str) -> int:
    """Signed 64-bit advisory-lock key for one provider event identity."""
    digest = zlib.crc32(f"{SOURCE_SYSTEM}:{source_match_id}".encode()) & 0xFFFFFFFF
    return digest - 0x100000000 if digest >= 0x80000000 else digest


def _parse_fixture(
    fixture: Mapping[str, Any],
    *,
    row_number: int,
    received_at: datetime,
) -> ApiTennisFixtureRecord:
    source_match_id = _required_text(fixture, "event_key")
    tournament_source_id = _required_text(fixture, "tournament_key")
    first_player_source_id = _required_text(fixture, "first_player_key")
    second_player_source_id = _required_text(fixture, "second_player_key")
    if first_player_source_id == second_player_source_id:
        raise ApiTennisSourceAError("duplicate_player_source_id")

    first_player_name = _required_text_any(fixture, ("event_first_player", "first_player", "first_player_name"))
    second_player_name = _required_text_any(
        fixture, ("event_second_player", "second_player", "second_player_name")
    )
    tournament_name = _required_text_any(fixture, ("tournament_name", "event_tournament_name"))
    event_type_type = _required_text(fixture, "event_type_type")
    tour_scope, competition_tier = _classify_event_type(event_type_type, fixture)
    match_status = _match_status(_required_text(fixture, "event_status"))
    match_start_at = _match_start_at(
        event_date=_required_text(fixture, "event_date"),
        event_time=_required_text(fixture, "event_time"),
    )
    source_observed_at = _source_observed_at(fixture, received_at)
    surface = _surface(_optional_text_any(fixture, ("surface", "event_surface")))
    round_code = _optional_text_any(fixture, ("round", "event_round", "round_code"))
    titles = [
        _normalize_token(name)
        for field in ("tournament_name", "event_tournament_name")
        if (name := _optional_text(fixture, field)) is not None
    ]
    # A provider round may itself name the competition. Use that signal only
    # to detect a conflict; canonical event identity must come from the titles.
    round_label = _optional_text(fixture, "tournament_round") or ""
    ao_mentioned = any(mentions_australian_open(name) for name in [*titles, round_label])
    ao_local_day = match_start_at.astimezone(ZoneInfo("Australia/Melbourne")).date() if ao_mentioned else None
    if ao_local_day is not None and ao_local_day.year >= 2028:
        # The 2027 rules are edition-specific. A later AO edition needs its own
        # reviewed contract; never fall back to a silent BO3 default.
        raise ApiTennisSourceAError("ao_future_edition_unverified")
    if ao_local_day is not None and ao_local_day.year == 2027:
        named_round_header, separator, _ = round_label.rpartition(" - ")
        if separator:
            titles.append(_normalize_token(named_round_header))
        if any(title not in _AO_REVIEWED_ALIASES for title in titles):
            raise ApiTennisSourceAError("ao_2027_unverified_tournament_alias")
        # A reviewed future-edition contract, not a generic guess from a name
        # or a missing provider field. Unrecognised rounds and contradictions
        # must remain visible as rejected rows, never silently become BO3.
        tournament_name = _AO_CANONICAL_NAME
        if tour_scope != "ATP_MAIN" or competition_tier not in {"ATP_TOUR", "GRAND_SLAM"}:
            raise ApiTennisSourceAError("ao_2027_competition_conflict")
        if surface is None:
            # The AO is a hard-court event in every stored edition. This is a
            # reviewed identity fact, not a guess about an arbitrary surface.
            surface = "HARD"
        supplied_surfaces = (_optional_text(fixture, key) for key in ("surface", "event_surface"))
        if any(_surface(value) != "HARD" for value in supplied_surfaces if value is not None):
            raise ApiTennisSourceAError("ao_2027_surface_conflict")
        normalized_round = (round_code or "").strip().upper()
        for field in ("round", "event_round", "round_code"):
            supplied_round = fixture.get(field)
            if supplied_round not in (None, "") and str(supplied_round).strip().upper() != normalized_round:
                raise ApiTennisSourceAError("ao_2027_round_conflict")
        if normalized_round in _QUALIFYING_ROUNDS:
            qualifying_flag = True
            best_of_sets = 3
        elif normalized_round in _MAIN_DRAW_ROUNDS:
            qualifying_flag = False
            best_of_sets = 5
        else:
            # A qualifying round with the Q prefix stripped (QF/SF/F) cannot be
            # safely distinguished from a main-draw round. Reject it rather
            # than repeat the 115-row 2026 mislabelling.
            raise ApiTennisSourceAError("ao_2027_unverified_round")
        for field in ("qualifying_flag", "event_qualification"):
            supplied_flag = fixture.get(field)
            if supplied_flag not in (None, "") and _qualifying_flag({"qualifying_flag": str(supplied_flag)}) != qualifying_flag:
                raise ApiTennisSourceAError("ao_2027_qualifying_conflict")
        for field in ("competition_tier", "event_competition_tier"):
            supplied_tier = fixture.get(field)
            if supplied_tier not in (None, "") and str(supplied_tier).strip().upper().replace(" ", "_") not in {"ATP_TOUR", "GRAND_SLAM"}:
                raise ApiTennisSourceAError("ao_2027_competition_conflict")
        # A provider qualifying-final can be labelled simply Final. Its number
        # depends on the draw depth. Only compare explicit qualifying stages or
        # main-draw suffixes on a main draw; preserve the compatibility mapping.
        provider_round = fixture.get("tournament_round")
        explicit_stage = explicit_qualifying_round_code(provider_round)
        if explicit_stage is not None:
            if not qualifying_flag or (explicit_stage != "QUAL" and explicit_stage != normalized_round):
                raise ApiTennisSourceAError("ao_2027_round_conflict")
        elif not qualifying_flag:
            main_stage = canonical_tournament_round(provider_round)
            if main_stage is not None and main_stage != normalized_round:
                raise ApiTennisSourceAError("ao_2027_round_conflict")
        round_code = normalized_round
        for field in ("best_of_sets", "event_best_of_sets"):
            supplied = fixture.get(field)
            if supplied not in (None, "") and not matches_set_count(supplied, best_of_sets):
                raise ApiTennisSourceAError("ao_2027_match_format_conflict")
        # Published Melbourne-local windows are provisional. A schedule change
        # outside them needs a new reviewed edition rule before forecasting.
        first_day, last_day = (11, 16) if qualifying_flag else (17, 31)
        if not date(2027, 1, first_day) <= ao_local_day <= date(2027, 1, last_day):
            raise ApiTennisSourceAError("ao_2027_outside_announced_draw_window")
        competition_tier = "GRAND_SLAM"
    else:
        best_of_sets = _best_of_sets(fixture.get("best_of_sets") or fixture.get("event_best_of_sets"))
        qualifying_flag = _qualifying_flag(fixture)
        if qualifying_flag and (round_code or "").strip().upper() in _MAIN_DRAW_ROUNDS:
            # A qualifying draw whose provider round lost the Q prefix cannot
            # be given a truthful main-draw round. This is the generic form of
            # the 115-row AO 2026 mislabelling; reject it fail-closed.
            raise ApiTennisSourceAError("qualifying_round_unverified")
    raw_fields = dict(fixture)
    hash_fields = {
        "event_key": source_match_id,
        "tournament_key": tournament_source_id,
        "first_player_key": first_player_source_id,
        "second_player_key": second_player_source_id,
        "first_player_name": first_player_name,
        "second_player_name": second_player_name,
        "tournament_name": tournament_name,
        "event_type_type": event_type_type,
        "match_start_at": match_start_at,
        "match_status": match_status,
        "surface": surface,
        "round_code": round_code,
        "best_of_sets": best_of_sets,
        "qualifying_flag": qualifying_flag,
    }
    record_hash = source_hash(SOURCE_SYSTEM, hash_fields)
    return ApiTennisFixtureRecord(
        source_match_id=source_match_id,
        tournament_source_id=tournament_source_id,
        first_player_source_id=first_player_source_id,
        second_player_source_id=second_player_source_id,
        first_player_name=first_player_name,
        second_player_name=second_player_name,
        tournament_name=tournament_name,
        event_type_type=event_type_type,
        match_start_at=match_start_at,
        match_status=match_status,
        tour_scope=tour_scope,
        competition_tier=competition_tier,
        season_year=match_start_at.year,
        edition_name=f"{tournament_name} {match_start_at.year}",
        tournament_start_date=match_start_at.date(),
        source_observed_at=source_observed_at,
        as_of=source_observed_at,
        source_record_hash=record_hash,
        source_version_hash=record_hash,
        source_record_locator=f"api_tennis:event_key:{source_match_id}:row:{row_number}",
        source_row_number=row_number,
        raw_fields=raw_fields,
        surface=surface,
        round_code=round_code,
        best_of_sets=best_of_sets,
        qualifying_flag=qualifying_flag,
    )


def _persist_fixture(
    repository: HistoricalRepository,
    record: ApiTennisFixtureRecord,
) -> MatchLocator:
    player_1_id = repository.create_player_with_source_id(
        source_system=SOURCE_SYSTEM,
        source_player_id=record.first_player_source_id,
        canonical_name=record.first_player_name,
        observed_at=record.source_observed_at,
    )
    player_2_id = repository.create_player_with_source_id(
        source_system=SOURCE_SYSTEM,
        source_player_id=record.second_player_source_id,
        canonical_name=record.second_player_name,
        observed_at=record.source_observed_at,
    )
    tournament_id = repository.get_or_create_tournament(
        source_system=SOURCE_SYSTEM,
        source_tournament_id=record.tournament_source_id,
        canonical_name=record.tournament_name,
        tour_scope=record.tour_scope,
        competition_tier=record.competition_tier,
    )
    edition_id = repository.get_or_create_tournament_edition(
        tournament_id=tournament_id,
        season_year=record.season_year,
        edition_name=record.edition_name,
        surface=record.surface,
        start_date=record.tournament_start_date,
        end_date=_edition_end_date(record),
    )
    locator = repository.upsert_match_version(
        tournament_edition_id=edition_id,
        source_system=SOURCE_SYSTEM,
        source_match_id=record.source_match_id,
        source_record_hash=record.source_record_hash,
        source_record_locator=record.source_record_locator,
        source_file_name=SOURCE_DATASET,
        source_version_hash=record.source_version_hash,
        player_1_id=player_1_id,
        player_2_id=player_2_id,
        match_start_at=record.match_start_at,
        tour_scope=record.tour_scope,
        competition_tier=record.competition_tier,
        surface=record.surface,
        round_code=record.round_code,
        best_of_sets=record.best_of_sets,
        qualifying_flag=record.qualifying_flag,
        match_status=record.match_status,
        source_observed_at=record.source_observed_at,
        as_of=record.as_of,
    )
    metadata = _provider_metadata_fields(record)
    if repository.record_provider_fixture_metadata(**metadata):
        print(
            "PROVIDER_FIXTURE_PROVENANCE_NEW "
            f"source_system={SOURCE_SYSTEM} event_key={record.source_match_id} "
            f"tournament_key={record.tournament_source_id} "
            f"event_type_type=\"{_safe_str(metadata['raw_event_type_type'])}\" "
            f"qualification={_safe_str(metadata['raw_event_qualification'])}",
            flush=True,
        )
    return locator


def _edition_end_date(record: ApiTennisFixtureRecord) -> date | None:
    """Return an evidence-based edition end date for future AO finals only.

    A final's scheduled date is the edition's last known match date. Nothing is
    inferred for rounds before the final, and historical editions are not
    rewritten by a later re-ingestion.
    """
    if (
        record.tournament_name == _AO_CANONICAL_NAME
        and record.season_year >= 2027
        and record.round_code == "F"
        and not record.qualifying_flag
    ):
        return record.match_start_at.date()
    return None


def _first_text(fields: Mapping[str, Any], names: tuple[str, ...]) -> str | None:
    for name in names:
        value = fields.get(name)
        if value is not None and str(value).strip() != "":
            return str(value)
    return None


def _provider_metadata_fields(record: ApiTennisFixtureRecord) -> dict[str, Any]:
    """Compact provider-truth subset used both for the provenance hash and row."""
    raw = record.raw_fields
    provider_fields = {
        "event_key": _first_text(raw, ("event_key",)) or record.source_match_id,
        "tournament_key": _first_text(raw, ("tournament_key",))
        or record.tournament_source_id,
        "tournament_name": _first_text(raw, ("tournament_name", "event_tournament_name")),
        "event_type_type": _first_text(raw, ("event_type_type",)),
        "tournament_round": _first_text(raw, ("tournament_round",)),
        "event_qualification": _first_text(raw, ("event_qualification",)),
        "event_date": _first_text(raw, ("event_date",)),
        "event_time": _first_text(raw, ("event_time",)),
        "event_status": _first_text(raw, ("event_status",)),
        "first_player_key": _first_text(raw, ("first_player_key",)),
        "second_player_key": _first_text(raw, ("second_player_key",)),
        "event_surface": _first_text(raw, ("event_surface",)),
    }
    return {
        "source_system": SOURCE_SYSTEM,
        "source_match_id": record.source_match_id,
        "source_tournament_id": record.tournament_source_id,
        "source_tournament_season": record.season_year,
        "raw_tournament_name": provider_fields["tournament_name"],
        "raw_event_type_key": _first_text(raw, ("event_type_key",)),
        "raw_event_type_type": provider_fields["event_type_type"],
        "raw_tournament_round": provider_fields["tournament_round"],
        "raw_event_qualification": provider_fields["event_qualification"],
        "raw_surface": provider_fields["event_surface"],
        "raw_country": _first_text(raw, ("tournament_country", "country")),
        "raw_location": _first_text(raw, ("tournament_city", "city", "location")),
        "raw_stage": _first_text(raw, ("stage", "tournament_stage")),
        "payload_hash": source_hash(SOURCE_SYSTEM, provider_fields),
        "observed_at": record.source_observed_at,
    }


def _ensure_existing_event_identity(
    conn: psycopg.Connection,
    record: ApiTennisFixtureRecord,
) -> None:
    if record.season_year == 2027:
        # The repository prefers reviewed corrections, then stored source IDs.
        # Reject a contradictory name before persistence creates unrelated rows.
        bound = conn.execute(
            """SELECT canonical_name FROM tournaments WHERE tournament_id = COALESCE(
                (SELECT canonical_tournament_id FROM tournament_identity_corrections
                 WHERE source_system = %s AND source_tournament_id = %s),
                (SELECT tournament_id FROM tournament_source_ids
                 WHERE source_system = %s AND source_tournament_id = %s))""",
            (SOURCE_SYSTEM, record.tournament_source_id, SOURCE_SYSTEM, record.tournament_source_id),
        ).fetchone()
        if bound is not None:
            incoming_is_ao = record.tournament_name == _AO_CANONICAL_NAME
            bound_is_ao = mentions_australian_open(bound[0])
            canonical_agrees = _normalize_token(bound[0]) == _normalize_token(_AO_CANONICAL_NAME)
            if incoming_is_ao != bound_is_ao or (incoming_is_ao and not canonical_agrees):
                raise ApiTennisSourceAError("ao_2027_tournament_binding_conflict")
    existing = conn.execute(
        """
        SELECT
            msi.match_id,
            latest.player_1_id,
            latest.player_2_id,
            te.tournament_id
        FROM match_source_ids msi
        JOIN matches m ON m.match_id = msi.match_id
        JOIN tournament_editions te ON te.tournament_edition_id = m.tournament_edition_id
        JOIN LATERAL (
            SELECT player_1_id, player_2_id
            FROM match_versions mv
            WHERE mv.match_id = msi.match_id
            ORDER BY mv.as_of DESC, mv.source_observed_at DESC, mv.match_version_id DESC
            LIMIT 1
        ) latest ON TRUE
        WHERE msi.source_system = %s
          AND msi.source_match_id = %s
        ORDER BY msi.match_source_id DESC
        LIMIT 1
        """,
        (SOURCE_SYSTEM, record.source_match_id),
    ).fetchone()
    if existing is None:
        return

    _match_id, existing_player_1_id, existing_player_2_id, existing_tournament_id = existing
    player_1_id = _existing_api_tennis_player_id(conn, record.first_player_source_id)
    player_2_id = _existing_api_tennis_player_id(conn, record.second_player_source_id)
    tournament_ids = _accepted_api_tennis_tournament_ids(conn, record.tournament_source_id)

    if player_1_id != existing_player_1_id:
        raise ApiTennisSourceAError("event_identity_conflict:player_1")
    if player_2_id != existing_player_2_id:
        raise ApiTennisSourceAError("event_identity_conflict:player_2")
    if existing_tournament_id not in tournament_ids:
        raise ApiTennisSourceAError("event_identity_conflict:tournament")


def _existing_api_tennis_player_id(conn: psycopg.Connection, source_player_id: str) -> int | None:
    row = conn.execute(
        """
        SELECT player_id
        FROM player_source_ids
        WHERE source_system = %s AND source_player_id = %s
        """,
        (SOURCE_SYSTEM, source_player_id),
    ).fetchone()
    return None if row is None else row[0]


def _existing_api_tennis_tournament_id(conn: psycopg.Connection, source_tournament_id: str) -> int | None:
    row = conn.execute(
        """
        SELECT tournament_id
        FROM tournament_source_ids
        WHERE source_system = %s AND source_tournament_id = %s
        """,
        (SOURCE_SYSTEM, source_tournament_id),
    ).fetchone()
    return None if row is None else row[0]


def _accepted_api_tennis_tournament_ids(
    conn: psycopg.Connection, source_tournament_id: str
) -> frozenset[int | None]:
    """Canonical tournaments an existing event of this provider tournament may carry.

    Canonical resolution consults the reviewed ``tournament_identity_corrections``
    layer first, so a match created after a correction lives under the corrected
    tournament while earlier matches keep the historical provider mapping. Both
    are legitimate lineage for the same provider tournament; anything else is a
    genuine identity conflict.
    """
    accepted: set[int | None] = {
        _existing_api_tennis_tournament_id(conn, source_tournament_id)
    }
    row = conn.execute(
        """
        SELECT canonical_tournament_id
        FROM tournament_identity_corrections
        WHERE source_system = %s AND source_tournament_id = %s
        """,
        (SOURCE_SYSTEM, source_tournament_id),
    ).fetchone()
    if row is not None:
        accepted.add(row[0])
    return frozenset(accepted)


def _classify_event_type(event_type_type: str, fixture: Mapping[str, Any]) -> tuple[str, str]:
    normalized = _normalize_token(event_type_type)
    if _contains_out_of_scope_token(normalized):
        raise ApiTennisSourceAError("out_of_scope_event_type")
    explicit_tier = _optional_text_any(fixture, ("competition_tier", "event_competition_tier"))
    if normalized in _CHALLENGER_TYPE_TOKENS:
        return "CHALLENGER", "CHALLENGER"
    if normalized in _ATP_MAIN_TYPE_TOKENS:
        if explicit_tier:
            tier = explicit_tier.strip().upper().replace(" ", "_")
            if tier not in _SUPPORTED_COMPETITION_TIERS or tier == "CHALLENGER":
                raise ApiTennisSourceAError("unsupported_competition_tier")
            return "ATP_MAIN", tier
        return "ATP_MAIN", "ATP_TOUR"
    raise ApiTennisSourceAError("unsupported_event_type")


def _contains_out_of_scope_token(value: str) -> bool:
    return any(
        token in value
        for token in (
            "wta",
            "women",
            "doubles",
            "mixed",
            "itf",
            "junior",
            "exhibition",
        )
    )


def _match_status(value: str) -> str:
    normalized = _normalize_token(value)
    status = _STATUS_MAP.get(normalized)
    if status is None:
        raise ApiTennisSourceAError("unsupported_event_status")
    return status


def _match_start_at(*, event_date: str, event_time: str) -> datetime:
    try:
        parsed_date = date.fromisoformat(event_date)
    except ValueError as exc:
        raise ApiTennisSourceAError("invalid_event_date") from exc
    normalized_time = event_time.strip()
    if len(normalized_time.split(":")) == 2:
        normalized_time = f"{normalized_time}:00"
    try:
        parsed_time = time.fromisoformat(normalized_time)
    except ValueError as exc:
        raise ApiTennisSourceAError("invalid_event_time") from exc
    if parsed_time.tzinfo is not None:
        raise ApiTennisSourceAError("event_time_must_be_utc_without_offset")
    return datetime.combine(parsed_date, parsed_time, tzinfo=UTC)


def _source_observed_at(_fixture: Mapping[str, Any], received_at: datetime) -> datetime:
    return received_at


def _aware_utc(value: datetime, *, field_name: str) -> datetime:
    if value.tzinfo is None:
        raise ApiTennisSourceAError(f"{field_name}_must_be_timezone_aware")
    return value.astimezone(UTC)


def _surface(value: str | None) -> str | None:
    if value is None:
        return None
    surface = _SURFACE_MAP.get(_normalize_token(value))
    if surface is None:
        raise ApiTennisSourceAError("unsupported_surface")
    return surface


def _best_of_sets(value: Any) -> int:
    if value in (None, ""):
        return 3
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ApiTennisSourceAError("invalid_best_of_sets") from exc
    if parsed not in {3, 5}:
        raise ApiTennisSourceAError("unsupported_best_of_sets")
    return parsed


def _qualifying_flag(fixture: Mapping[str, Any]) -> bool:
    value = fixture.get("qualifying_flag")
    if isinstance(value, bool):
        return value
    if value in (None, ""):
        round_code = _optional_text_any(fixture, ("round", "event_round", "round_code"))
        return bool(round_code and round_code.strip().upper().startswith("Q"))
    if isinstance(value, str):
        normalized = _normalize_token(value)
        if normalized in {"true", "t", "yes", "y", "1"}:
            return True
        if normalized in {"false", "f", "no", "n", "0"}:
            return False
    raise ApiTennisSourceAError("invalid_qualifying_flag")


def _start_ingest_run(conn: psycopg.Connection, *, received_at: datetime) -> int:
    return conn.execute(
        """
        INSERT INTO ingest_runs (
            source_system,
            source_dataset,
            started_at,
            status,
            source_version
        )
        VALUES (%s, %s, %s, 'RUNNING', %s)
        RETURNING ingest_run_id
        """,
        (SOURCE_SYSTEM, SOURCE_DATASET, received_at, ADAPTER_VERSION),
    ).fetchone()[0]


def _finish_ingest_run(
    conn: psycopg.Connection,
    *,
    ingest_run_id: int,
    status: str,
    rows_seen: int,
    rows_inserted: int,
    rows_rejected: int,
    error_summary: list[dict[str, object]],
) -> None:
    conn.execute(
        """
        UPDATE ingest_runs
        SET finished_at = %s,
            status = %s,
            rows_seen = %s,
            rows_inserted = %s,
            rows_rejected = %s,
            error_summary = %s::jsonb
        WHERE ingest_run_id = %s
        """,
        (
            datetime.now(UTC),
            status,
            rows_seen,
            rows_inserted,
            rows_rejected,
            json.dumps(error_summary),
            ingest_run_id,
        ),
    )


def _required_text(fixture: Mapping[str, Any], field_name: str) -> str:
    value = _optional_text(fixture, field_name)
    if value is None:
        raise ApiTennisSourceAError(f"missing_required_field:{field_name}")
    return value


def _required_text_any(fixture: Mapping[str, Any], field_names: tuple[str, ...]) -> str:
    value = _optional_text_any(fixture, field_names)
    if value is None:
        raise ApiTennisSourceAError(f"missing_required_field:{field_names[0]}")
    return value


def _optional_text_any(fixture: Mapping[str, Any], field_names: tuple[str, ...]) -> str | None:
    for field_name in field_names:
        value = _optional_text(fixture, field_name)
        if value is not None:
            return value
    return None


def _optional_text(fixture: Mapping[str, Any], field_name: str) -> str | None:
    value = fixture.get(field_name)
    if value is None:
        return None
    text = collapse_whitespace(str(value))
    return text or None


def _safe_str(value: Any) -> str | None:
    if value is None:
        return None
    text = collapse_whitespace(str(value))
    return text or None


_MAX_DIAGNOSTIC_TOKEN_CHARS = 40


def _bounded_token(value: Any) -> str | None:
    text = _safe_str(value)
    if text is None:
        return None
    return text[:_MAX_DIAGNOSTIC_TOKEN_CHARS]


def _normalize_token(value: str) -> str:
    return collapse_whitespace(value).casefold()
