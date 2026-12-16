"""Isolated genuine one-fixture OddsPapi bookmaker verification command.

Runs ONLY against the explicitly named non-production isolated database (for
example hosted Railway service ``Postgres`` database ``tennis_db``). It refuses
the canonical production database, never calls publication/customer delivery,
never requests another fixture when identity resolution fails, and bounds every
billable attempt with the existing durable request ledger and shared attempt cap.

The frozen fixture comes from the manifest; the manifest records the deterministic
selection rule and the pre-existing production original forecast evidence path.
The command makes at most one unpriced discovery request plus one odds request per
licensed bookmaker (four requests), below the lower of the configured cycle limit
(5) and the authorised ceiling (6).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg

from sports_edge_tennis.live.acquisition_pending import pending_for_match
from sports_edge_tennis.live.genuine_forecast_evidence import inspect_forecast_evidence
from sports_edge_tennis.live.approved_preissue_collection import (
    ApprovedFixture, _ready, collect_approved_preissue,
)
from sports_edge_tennis.live.oddspapi import (
    fetch_oddspapi_tennis_fixtures,
    fetch_oddspapi_tennis_odds_by_tournaments,
    parse_oddspapi_tennis_fixture,
)
from sports_edge_tennis.live.oddspapi_bootstrap import ensure_oddspapi_bookmaker_mappings
from sports_edge_tennis.live.oddspapi_identity_cache import (
    OddspapiCachedIdentity, upsert_cached_identity,
)
from sports_edge_tennis.live.oddspapi_ledger import (
    OddspapiAttemptCap, OddspapiLedgerBinding, OddspapiLedgerConfig,
    billing_month, month_to_date_count,
)
from sports_edge_tennis.live.oddspapi_reconciliation import (
    OddspapiCanonicalCandidate, OddspapiEventResolution, reconcile_oddspapi_event,
    _apply_identity_bridge, _betradar_matches, _existing_mapping,
    _match_mapped_to_other_fixture, _persist_event_mapping,
)
from sports_edge_tennis.live.transport import TransportError
from sports_edge_tennis.odds.offer_lifecycle import load_match_quotes, select_offer


VERSION = "FORWARD_BOOKMAKER_VERIFICATION_V2"


def _aware(value: str) -> datetime:
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("timezone-aware timestamp required")
    return stamp.astimezone(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def select_original_forecast(manager_rows: list[dict]) -> dict | None:
    """Select the first original production forecast run, never a later rerun.

    Later hourly runs may reproduce the same Manager outcome; they cannot be
    substituted for the original first-issued forecast attribution.
    """
    if not manager_rows:
        return None
    def order(row: dict) -> tuple[datetime, int]:
        try:
            stamp = _aware(row.get("as_of_utc"))
        except (TypeError, ValueError):
            stamp = datetime.max.replace(tzinfo=UTC)
        try:
            run_id = int(row.get("prediction_run_id") or 0)
        except (TypeError, ValueError):
            run_id = 0
        return stamp, run_id
    return min(manager_rows, key=order)


def load_manifest(path: Path, *, now: datetime) -> tuple[dict, str]:
    raw = path.read_bytes()
    if len(raw) > 65536:
        raise ValueError("oversized manifest")
    data = json.loads(raw)
    if data.get("version") != "FORWARD_BOOKMAKER_VERIFICATION_MANIFEST_V1":
        raise ValueError("invalid verification manifest version")
    required = {
        "version", "authorization_reference", "retention_reference",
        "allowance_reference", "allowance_observed_at", "expires_at",
        "authorized_ceiling", "configured_cycle_limit", "max_attempts",
        "planned_requests", "selection_rule", "frozen_at_utc", "fixture",
        "bookmakers", "expected_isolated_database", "forecast_evidence_path",
    }
    if set(data) != required:
        raise ValueError("invalid verification manifest schema")
    for key in ("authorization_reference", "retention_reference",
                "allowance_reference", "selection_rule"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError(f"{key} is required")
    observed, expiry = _aware(data["allowance_observed_at"]), _aware(data["expires_at"])
    if not observed <= now < expiry:
        raise ValueError("verification manifest expired or not yet valid")
    if now - observed > timedelta(hours=1) or expiry - observed > timedelta(hours=1):
        raise ValueError("allowance observation window exceeds one hour")
    if type(data["max_attempts"]) is not int or not 1 <= data["max_attempts"] <= 5:
        raise ValueError("max_attempts must be 1..5")
    if data["max_attempts"] > data["authorized_ceiling"]:
        raise ValueError("manifest attempts exceed authorised ceiling")
    planned = data["planned_requests"]
    if not isinstance(planned, dict) or planned != {
        "discovery": 1, "odds_by_bookmaker": len(data["bookmakers"]), "total": 4
    }:
        raise ValueError("planned request shape must be 1 discovery + 3 books = 4")
    frozen = _aware(data["frozen_at_utc"])
    fixture = data["fixture"]
    start = _aware(fixture["scheduled_start_utc"])
    if start < frozen + timedelta(minutes=90):
        raise ValueError("frozen fixture violates 90-minute selection rule")
    if fixture["tour_scope"] not in ("ATP_MAIN", "CHALLENGER"):
        raise ValueError("fixture outside approved tour scope")
    if type(fixture.get("canonical_match_id")) is not int or fixture["canonical_match_id"] <= 0:
        raise ValueError("positive canonical_match_id required")
    if fixture.get("tournament_name", "").lower().find("qualification") >= 0:
        raise ValueError("qualification fixture is outside main-draw scope")
    if data["bookmakers"] != ["pinnacle+30", "1xbet", "bet365"]:
        raise ValueError("unapproved bookmaker set")
    return data, hashlib.sha256(raw).hexdigest()


def _resolve_path(value: str) -> Path:
    path = Path(value)
    if path.is_file():
        return path
    for root in (Path.cwd(), Path(__file__).resolve().parents[3]):
        candidate = root / value
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(value)


def _provider_event_links_agree(conn, *, envelope, match_id: int) -> bool:
    """Existing links must agree for name, existing-link and ID fallback paths."""
    existing = _existing_mapping(conn, envelope.fixture_id)
    if existing is not None and existing != match_id:
        return False
    if _match_mapped_to_other_fixture(
        conn, match_id=match_id, fixture_id=envelope.fixture_id
    ):
        return False
    betradar_matches = _betradar_matches(conn, envelope.betradar_id)
    return len(betradar_matches) <= 1 and (
        not betradar_matches or betradar_matches[0] == match_id)


def _known_player_id_candidate(
    conn, *, envelope, seeded: dict, manifest_fixture: dict,
) -> OddspapiCanonicalCandidate | None:
    """Use the reviewed player crosswalk only while existing links agree.

    Names can legitimately differ from the frozen canonical labels. That does
    not permit an event, player or other-provider match link to be reassigned.
    The same checks are repeated inside the persistence transaction.
    """
    known = manifest_fixture.get("existing_oddspapi_player_ids") or {}
    if not known.get("player_1") or not known.get("player_2"):
        return None
    known_pair = {str(known["player_1"]), str(known["player_2"])}
    if len(known_pair) != 2 or known_pair != {
        str(envelope.participant_1_id), str(envelope.participant_2_id)
    }:
        return None
    frozen_start = _aware(manifest_fixture["scheduled_start_utc"])
    delta_seconds = abs((envelope.match_start_at - frozen_start).total_seconds())
    if delta_seconds > 7200:
        return None
    if not _provider_event_links_agree(
        conn, envelope=envelope, match_id=seeded["match_id"]
    ):
        return None
    direct = str(envelope.participant_1_id) == str(known["player_1"])
    for provider_id, canonical_id in (
        (envelope.participant_1_id,
         seeded["player_1_id"] if direct else seeded["player_2_id"]),
        (envelope.participant_2_id,
         seeded["player_2_id"] if direct else seeded["player_1_id"]),
    ):
        row = conn.execute(
            "SELECT player_id FROM player_source_ids "
            "WHERE source_system='ODDSPAPI' AND source_player_id=%s",
            (provider_id,),
        ).fetchone()
        if row is not None and int(row[0]) != canonical_id:
            return None
    return OddspapiCanonicalCandidate(
        match_id=seeded["match_id"],
        match_version_id=seeded["match_version_id"],
        canonical_player_1_id=seeded["player_1_id"],
        canonical_player_2_id=seeded["player_2_id"],
        canonical_player_1_name=manifest_fixture["player_1_name"],
        canonical_player_2_name=manifest_fixture["player_2_name"],
        provider_orientation="DIRECT" if direct else "REVERSED",
        start_delta_minutes=int(delta_seconds // 60),
    )


def resolve_fixture_provider_identity(
    conn, rows, *, manifest_fixture: dict, seeded: dict,
    discovery_receipt: datetime,
) -> tuple[dict | None, dict]:
    """Resolve one provider fixture for the frozen canonical match.

    Name/time reconciliation is attempted first using the existing
    ``reconcile_oddspapi_event`` contract. When provider participant names are
    abbreviated differently, an exact match of BOTH known ODDSPAPI player source
    IDs (from the existing reviewed crosswalk) is an explicit fallback. Time
    delta is bounded to 120 minutes. Multiple matching provider rows fail closed;
    no price/market fields participate in identity resolution.
    """
    frozen_start = _aware(manifest_fixture["scheduled_start_utc"])
    diagnostics = {
        "provider_rows": len(rows), "parseable_rows": 0,
        "within_time_window_rows": 0, "name_time_matches": 0,
        "player_id_fallback_matches": 0, "resolved": 0,
    }
    resolved: list[dict] = []
    for row in rows:
        try:
            envelope = parse_oddspapi_tennis_fixture(row)
        except ValueError:
            continue
        diagnostics["parseable_rows"] += 1
        if abs((envelope.match_start_at - frozen_start).total_seconds()) > 7200:
            continue
        diagnostics["within_time_window_rows"] += 1
        if not _provider_event_links_agree(
            conn, envelope=envelope, match_id=seeded["match_id"]
        ):
            continue
        resolution = reconcile_oddspapi_event(
            conn, envelope=envelope, candidate_match_ids=(seeded["match_id"],),
            as_of=discovery_receipt, persist=False)
        if resolution.status in ("EXACT", "EXISTING") and resolution.candidate is not None:
            diagnostics["name_time_matches"] += 1
            resolved.append({"envelope": envelope, "resolution": resolution,
                             "method": "NAME_TIME_RECONCILIATION",
                             "start_delta_minutes": resolution.candidate.start_delta_minutes})
            continue
        if resolution.status == "AMBIGUOUS":
            continue
        candidate = _known_player_id_candidate(
            conn, envelope=envelope, seeded=seeded,
            manifest_fixture=manifest_fixture)
        if candidate is not None:
            diagnostics["player_id_fallback_matches"] += 1
            resolved.append({
                "envelope": envelope,
                "resolution": OddspapiEventResolution(
                    "EXACT", seeded["match_id"], candidate, 1,
                    "EXISTING_ODDSPAPI_PLAYER_ID_MAPPING"),
                "method": "EXISTING_ODDSPAPI_PLAYER_ID_MAPPING",
                "start_delta_minutes": candidate.start_delta_minutes,
            })
    diagnostics["resolved"] = len(resolved)
    if len(resolved) != 1:
        return None, diagnostics
    return resolved[0], diagnostics


def persist_resolved_provider_identity(
    conn, *, envelope, resolution, seeded: dict, manifest_fixture: dict,
    discovery_receipt: datetime,
) -> OddspapiEventResolution:
    """Persist one consistent identity atomically, retaining existing links."""
    with conn.transaction():
        if not _provider_event_links_agree(
            conn, envelope=envelope, match_id=seeded["match_id"]
        ):
            raise RuntimeError("provider event links conflict before persistence")
        persisted = reconcile_oddspapi_event(
            conn, envelope=envelope, candidate_match_ids=(seeded["match_id"],),
            as_of=discovery_receipt, persist=False)
        candidate = persisted.candidate
        if persisted.status not in ("EXACT", "EXISTING"):
            if persisted.status == "AMBIGUOUS":
                raise RuntimeError("provider identity is ambiguous")
            candidate = _known_player_id_candidate(
                conn, envelope=envelope, seeded=seeded,
                manifest_fixture=manifest_fixture)
            if candidate is None:
                raise RuntimeError("provider identity conflicts with existing links")
            persisted = OddspapiEventResolution(
                "EXACT", seeded["match_id"], candidate, 1,
                "EXISTING_ODDSPAPI_PLAYER_ID_MAPPING")
        if candidate is None or resolution.candidate is None:
            raise RuntimeError("provider identity candidate is missing")
        binding = lambda c: (
            c.match_id, c.match_version_id, c.canonical_player_1_id,
            c.canonical_player_2_id, c.provider_orientation)
        if binding(candidate) != binding(resolution.candidate) or (
            candidate.match_id != seeded["match_id"]
            or candidate.match_version_id != seeded["match_version_id"]
            or candidate.canonical_player_1_id != seeded["player_1_id"]
            or candidate.canonical_player_2_id != seeded["player_2_id"]
        ):
            raise RuntimeError("provider identity changed before persistence")
        if _match_mapped_to_other_fixture(
            conn, match_id=seeded["match_id"], fixture_id=envelope.fixture_id
        ):
            raise RuntimeError("canonical match already has another provider event")
        _persist_event_mapping(conn, envelope=envelope, candidate=candidate)
        _apply_identity_bridge(conn, envelope=envelope, candidate=candidate)
        conn.execute(
            "INSERT INTO tournament_source_ids"
            "(tournament_id,source_system,source_tournament_id,created_at) "
            "VALUES (%s,'ODDSPAPI',%s,%s) ON CONFLICT DO NOTHING",
            (seeded["tournament_id"], str(envelope.tournament_id), discovery_receipt),
        )
        tournament = conn.execute(
            "SELECT tournament_id FROM tournament_source_ids "
            "WHERE source_system='ODDSPAPI' AND source_tournament_id=%s",
            (str(envelope.tournament_id),),
        ).fetchone()
        if tournament is None or int(tournament[0]) != seeded["tournament_id"]:
            raise RuntimeError("provider tournament identity conflicts with existing link")
        upsert_cached_identity(conn, OddspapiCachedIdentity(
            canonical_match_id=seeded["match_id"], sportradar_event_id=None,
            oddspapi_event_id=envelope.fixture_id, betradar_id=envelope.betradar_id,
            oddspapi_tournament_id=envelope.tournament_id,
            player_orientation=candidate.provider_orientation,
            resolution_status="EXACT", scheduled_start=envelope.match_start_at,
            resolved_at=discovery_receipt, last_verified_at=discovery_receipt,
        ))
    return persisted


def _get_or_create_player(conn, name: str, api_tennis_id: str,
                          seed_time: datetime) -> int:
    row = conn.execute(
        "SELECT p.player_id FROM player_source_ids s JOIN players p "
        "ON p.player_id=s.player_id WHERE s.source_system='API_TENNIS' "
        "AND s.source_player_id=%s", (str(api_tennis_id),),
    ).fetchone()
    if row is not None:
        return int(row[0])
    player_id = int(conn.execute(
        "INSERT INTO players(canonical_name) VALUES (%s) RETURNING player_id",
        (name,),
    ).fetchone()[0])
    conn.execute(
        "INSERT INTO player_source_ids"
        "(player_id,source_system,source_player_id,created_at) "
        "VALUES (%s,'API_TENNIS',%s,%s)",
        (player_id, str(api_tennis_id), seed_time),
    )
    return player_id


def _seed_fixture(conn, manifest: dict, *, seed_time: datetime) -> dict:
    fixture = manifest["fixture"]
    existing = conn.execute(
        """SELECT m.match_id, mv.match_version_id, mv.player_1_id, mv.player_2_id,
                  te.tournament_id, te.tournament_edition_id
           FROM match_source_ids s JOIN matches m ON m.match_id=s.match_id
           JOIN tournament_editions te ON te.tournament_edition_id=m.tournament_edition_id
           JOIN match_versions mv ON mv.match_id=m.match_id
           WHERE s.source_system='API_TENNIS' AND s.source_match_id=%s
           ORDER BY mv.as_of DESC, mv.match_version_id DESC LIMIT 1""",
        (str(fixture["api_tennis_match_id"]),),
    ).fetchone()
    if existing is not None:
        return {"match_id": int(existing[0]), "match_version_id": int(existing[1]),
                "player_1_id": int(existing[2]), "player_2_id": int(existing[3]),
                "tournament_id": int(existing[4]), "edition_id": int(existing[5])}
    p1 = _get_or_create_player(
        conn, fixture["player_1_name"], fixture["api_tennis_player_1_id"], seed_time)
    p2 = _get_or_create_player(
        conn, fixture["player_2_name"], fixture["api_tennis_player_2_id"], seed_time)
    tour_row = conn.execute(
        "SELECT tournament_id FROM tournaments WHERE canonical_name=%s "
        "AND tour_scope=%s AND competition_tier=%s ORDER BY tournament_id LIMIT 1",
        (fixture["tournament_name"], fixture["tour_scope"],
         fixture["competition_tier"]),
    ).fetchone()
    if tour_row is not None:
        tour = int(tour_row[0])
    else:
        tour = int(conn.execute(
            "INSERT INTO tournaments"
            "(canonical_name,tour_scope,competition_tier,created_at,updated_at) "
            "VALUES (%s,%s,%s,%s,%s) RETURNING tournament_id",
            (fixture["tournament_name"], fixture["tour_scope"],
             fixture["competition_tier"], seed_time, seed_time),
        ).fetchone()[0])
    start_date = _aware(fixture["scheduled_start_utc"]).date()
    season_year = start_date.year
    edition_name = f"{fixture['tournament_name']} {season_year}"
    edition_row = conn.execute(
        "SELECT tournament_edition_id FROM tournament_editions "
        "WHERE tournament_id=%s AND season_year=%s AND edition_name=%s",
        (tour, season_year, edition_name),
    ).fetchone()
    if edition_row is not None:
        edition = int(edition_row[0])
    else:
        edition = int(conn.execute(
            """INSERT INTO tournament_editions
                   (tournament_id,season_year,edition_name,surface,start_date,end_date,
                    created_at,updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               RETURNING tournament_edition_id""",
            (tour, season_year, edition_name, fixture["surface"],
             start_date, start_date, seed_time, seed_time),
        ).fetchone()[0])
    conn.execute(
        "INSERT INTO tournament_source_ids"
        "(tournament_id,source_system,source_tournament_id,created_at) "
        "VALUES (%s,'API_TENNIS',%s,%s) ON CONFLICT DO NOTHING",
        (tour, str(fixture["api_tennis_tournament_id"]), seed_time),
    )
    match = int(conn.execute(
        "INSERT INTO matches(tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition,),
    ).fetchone()[0])
    start = _aware(fixture["scheduled_start_utc"])
    version = int(conn.execute(
        """INSERT INTO match_versions
               (match_id,player_1_id,player_2_id,match_start_at,tour_scope,
                competition_tier,surface,round_code,best_of_sets,qualifying_flag,
                match_status,source_observed_at,as_of,ingested_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,FALSE,'SCHEDULED',%s,%s,%s)
           RETURNING match_version_id""",
        (match, p1, p2, start, fixture["tour_scope"], fixture["competition_tier"],
         fixture["surface"], fixture["round_code"], fixture["best_of_sets"],
         seed_time, seed_time, seed_time),
    ).fetchone()[0])
    conn.execute(
        "INSERT INTO match_source_ids"
        "(match_id,match_version_id,source_system,source_match_id,created_at) "
        "VALUES (%s,%s,'API_TENNIS',%s,%s)",
        (match, version, str(fixture["api_tennis_match_id"]), seed_time),
    )
    return {"match_id": match, "match_version_id": version,
            "player_1_id": p1, "player_2_id": p2, "tournament_id": tour,
            "edition_id": edition}


def _scalar_price(value):
    try:
        price = Decimal(str(value))
        return price if price.is_finite() and price > 1 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _price_change_timing(legs: dict, received_at: datetime) -> dict:
    """Describe price-change clocks; never use them as observation freshness.

    A stable price can have an old change clock and still be freshly observed.
    Signed clock differences are retained so missing clocks and clock skew are
    visible. Receipt-time normalisation and the existing offer gate are unchanged.
    """
    per_side = {}
    parsed_ages = []
    for side in ("PLAYER_1", "PLAYER_2"):
        leg = legs.get(side) or {}
        clocks = {}
        statuses = {}
        for field in ("changedAt", "bookmakerChangedAt"):
            value = leg.get(field)
            if value is None or value == "":
                clocks[field], statuses[field] = None, "MISSING"
                continue
            try:
                stamp = _aware(value)
            except (TypeError, ValueError, OverflowError):
                clocks[field], statuses[field] = None, "INVALID"
                continue
            clocks[field] = stamp
            statuses[field] = ("AHEAD_OF_RECEIPT" if stamp > received_at else "PARSED")
        changed, bookmaker_changed = clocks["changedAt"], clocks["bookmakerChangedAt"]
        age = (received_at - changed).total_seconds() if changed is not None else None
        delay = ((changed - bookmaker_changed).total_seconds()
                 if changed is not None and bookmaker_changed is not None else None)
        if age is not None:
            parsed_ages.append(age)
        per_side[side] = {
            "provider_change_clock_status": statuses["changedAt"],
            "provider_change_age_seconds_at_receipt": age,
            "bookmaker_change_clock_status": statuses["bookmakerChangedAt"],
            "provider_recording_delay_seconds": delay,
            "recording_delay_clock_order": (
                None if delay is None else
                ("NONNEGATIVE" if delay >= 0 else "NEGATIVE_CLOCK_DIFFERENCE")),
            "price_changed_within_15_minutes_of_receipt": (
                None if age is None else 0 <= age <= 900),
        }
    complete = len(parsed_ages) == 2
    return {
        "clock_semantics": "LAST_PRICE_CHANGE_NOT_LAST_OBSERVATION",
        "reference_time_utc": _iso(received_at),
        "per_side": per_side,
        "both_provider_change_clocks_parsed": complete,
        "oldest_change_age_seconds_at_receipt": max(parsed_ages) if complete else None,
        "newest_change_age_seconds_at_receipt": min(parsed_ages) if complete else None,
        "both_prices_changed_within_15_minutes_of_receipt": (
            all(0 <= age <= 900 for age in parsed_ages) if complete else None),
        "freshness_basis": "RECEIPT_TIME_AND_EXISTING_OFFER_GATE",
        "establishes_offer_admissibility": False,
    }


def _book_evidence(conn, *, fixture_slug: str, raw_ids: list[int],
                   received_at: datetime, request_started_at: datetime | None,
                   collection_book: dict) -> dict:
    raw_payload = None
    if raw_ids:
        row = conn.execute(
            "SELECT raw_odds_observation_id, payload_json, received_at, payload_hash, "
            "provider_observation_key, provider_response_id "
            "FROM raw_odds_observations WHERE raw_odds_observation_id=%s",
            (raw_ids[0],),
        ).fetchone()
        if row:
            raw_payload = row[1]
    selected_board = ((raw_payload or {}).get("bookmakerOdds") or {}).get(fixture_slug) or {}
    market = (selected_board.get("markets") or {}).get("121") or {}
    outcomes = market.get("outcomes") or {}
    legs = {}
    for outcome_id, side in (("121", "PLAYER_1"), ("122", "PLAYER_2")):
        player_zero = (((outcomes.get(outcome_id) or {}).get("players") or {}).get("0") or {})
        legs[side] = {
            "active": player_zero.get("active"),
            "price": player_zero.get("price"),
            "changedAt": player_zero.get("changedAt"),
            "bookmakerChangedAt": player_zero.get("bookmakerChangedAt"),
        }
    prices = [_scalar_price(legs["PLAYER_1"]["price"]), _scalar_price(legs["PLAYER_2"]["price"])]
    both_prices_available = all(p is not None for p in prices)
    booksum = (str(Decimal("1") / prices[0] + Decimal("1") / prices[1])
               if both_prices_available else None)
    normalized = conn.execute(
        """SELECT source_system, bookmaker_code, market_type::text, selection_type::text,
                  decimal_price::text, market_status::text, source_snapshot_id,
                  source_observed_at, as_of
           FROM odds_snapshots WHERE raw_odds_observation_id=ANY(%s)
           ORDER BY odds_snapshot_id""",
        (raw_ids,),
    ).fetchall() if raw_ids else []
    return {
        "provider_bookmaker_key": fixture_slug,
        "raw_ids": raw_ids,
        "status": collection_book.get("status"),
        "normalized_rows": collection_book.get("normalized"),
        "received_at_utc": _iso(received_at),
        "request_started_at_utc": _iso(request_started_at) if request_started_at else None,
        "acquisition_latency_seconds": (
            round((received_at - request_started_at).total_seconds(), 3)
            if request_started_at else None),
        "bookmaker_is_active": selected_board.get("bookmakerIsActive"),
        "bookmaker_suspended": selected_board.get("suspended"),
        "market_id": "121" if market else None,
        "market_active": market.get("marketActive"),
        "market_status_from_normalized": (
            str(normalized[0][5]) if normalized else None),
        "both_price_legs": both_prices_available,
        "player_1": legs["PLAYER_1"],
        "player_2": legs["PLAYER_2"],
        "booksum": booksum,
        "price_change_timing": _price_change_timing(legs, received_at),
        "normalized_snapshots": [
            {"source_system": r[0], "bookmaker_code": r[1], "market_type": r[2],
             "selection_type": r[3], "decimal_price": r[4], "market_status": r[5],
             "source_snapshot_id": r[6], "source_observed_at_utc": _iso(r[7]),
             "as_of_utc": _iso(r[8])}
            for r in normalized
        ],
        "two_sided_price_evidence": collection_book.get("two_sided_price_evidence"),
        "two_sided_price_evidence_absent_reason": collection_book.get(
            "two_sided_price_evidence_absent_reason"),
    }


def _manifest_lock_key(manifest_sha: str) -> int:
    digest = hashlib.sha256(
        ("forward-verification-manifest:" + manifest_sha).encode("ascii")).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def run(manifest_path: Path, report_dir: Path | None) -> tuple[int, dict]:
    clock = lambda: datetime.now(UTC)
    report: dict = {"version": VERSION, "generated_at_utc": _iso(clock())}
    api_key = os.environ.get("ODDSPAPI_API_KEY")
    dsn = os.environ.get("TENNIS_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not api_key or not dsn:
        report["status"] = "BLOCKED_MISSING_SECURE_RUNTIME"
        return 2, report
    try:
        manifest, manifest_sha = load_manifest(manifest_path, now=clock())
    except Exception as exc:
        report["status"] = "BLOCKED_MANIFEST"
        report["reason"] = type(exc).__name__
        return 2, report
    report["manifest_sha256"] = manifest_sha
    report["scope"] = "ISOLATED_HOSTED_DATABASE_ONLY_NO_CUSTOMER_PUBLICATION"
    report["selection_rule"] = manifest["selection_rule"]
    report["frozen_at_utc"] = manifest["frozen_at_utc"]
    report["authorization_reference"] = manifest["authorization_reference"]
    report["retention_reference"] = manifest["retention_reference"]
    report["allowance_reference"] = manifest["allowance_reference"]

    config = OddspapiLedgerConfig(
        monthly_limit=int(os.environ.get("ODDSPAPI_MONTHLY_LIMIT") or "5000"),
        reserve=int(os.environ.get("ODDSPAPI_MONTHLY_RESERVE") or "500"))
    configured_cycle_limit = int(os.environ.get("ODDSPAPI_PER_CYCLE_LIMIT") or "5")
    governing_limit = min(configured_cycle_limit, 6,
                          int(manifest["authorized_ceiling"]),
                          int(manifest["max_attempts"]))
    planned_total = int(manifest["planned_requests"]["total"])
    report["preflight"] = {
        "configured_cycle_limit": configured_cycle_limit,
        "authorized_ceiling": int(manifest["authorized_ceiling"]),
        "governing_request_ceiling": governing_limit,
        "planned_requests": manifest["planned_requests"],
        "planned_within_ceiling": planned_total <= governing_limit,
        "monthly_limit": config.monthly_limit,
        "monthly_reserve": config.reserve,
        "provider_allowance_endpoint_documented": True,
        "provider_allowance_checked_in_this_run": False,
        "allowance_evidence_reference": manifest["allowance_reference"],
        "allowance_evidence_validation": "EXTERNAL_REFERENCE_NOT_AUTHENTICATED_BY_THIS_COMMAND",
        "entitlement_check": "LIVE_DISCOVERY_HTTP_REQUIRED_BEFORE_ODDS",
        "retention_reference_present": bool(manifest["retention_reference"].strip()),
    }
    if not report["preflight"]["planned_within_ceiling"]:
        report["status"] = "BLOCKED_REQUEST_CEILING"
        return 2, report
    if governing_limit < planned_total:
        report["status"] = "BLOCKED_REQUEST_CEILING"
        return 2, report

    with psycopg.connect(dsn, autocommit=True) as conn:
        identity = conn.execute(
            "SELECT current_database(), current_user, current_setting('server_version')"
        ).fetchone()
        database, user, server_version = identity
        if database == "railway" or "sdqz" in database.lower() or database != manifest["expected_isolated_database"]:
            report["status"] = "BLOCKED_WRONG_DATABASE"
            report["database"] = database
            return 2, report
        report["isolated_database"] = {
            "current_database": database, "current_user": user,
            "server_version": server_version,
        }
        # Session ownership spans autocommit statements and is released when
        # this dedicated connection closes, including returns and exceptions.
        if not conn.execute(
                "SELECT pg_try_advisory_lock(%s::bigint)",
                (_manifest_lock_key(manifest_sha),)).fetchone()[0]:
            report["status"] = "BLOCKED_MANIFEST_ALREADY_RUNNING"
            return 2, report
        # Preserve HALT and prove zero customer publication before any work.
        control_before = conn.execute(
            "SELECT action::text, count(*) FROM publication_control_events GROUP BY 1"
        ).fetchall()
        published_before = conn.execute(
            "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL"
        ).fetchone()[0]
        deliveries_before = conn.execute(
            "SELECT count(*) FROM forward_delivery_events"
        ).fetchone()[0]
        report["publication_control_before"] = {
            "events": {str(a): int(c) for a, c in control_before},
            "published_decisions": int(published_before),
            "delivery_events": int(deliveries_before),
        }
        if report["publication_control_before"]["events"].get("HALT", 0) < 1:
            report["status"] = "BLOCKED_HALT_NOT_PRESENT"
            return 2, report

        freeze = _aware(manifest["frozen_at_utc"])
        seed_time = freeze - timedelta(minutes=2)
        try:
            seeded = _seed_fixture(conn, manifest, seed_time=seed_time)
        except FileExistsError:
            report["status"] = "BLOCKED_FIXTURE_ALREADY_SEEDED"
            return 2, report
        report["isolated_fixture"] = seeded
        ensure_oddspapi_bookmaker_mappings(conn)

        legacy_correlation = "forward-verification:" + manifest_sha[:24]
        correlation = "forward-verification:v2:" + manifest_sha[:24]
        legacy_rows = int(conn.execute(
            "SELECT count(*) FROM oddspapi_request_ledger WHERE correlation_id=%s",
            (legacy_correlation,),
        ).fetchone()[0])
        prior_rows, prior_odds_rows = conn.execute(
            "SELECT count(*), count(*) FILTER (WHERE request_purpose <> 'DISCOVERY') "
            "FROM oddspapi_request_ledger WHERE correlation_id=%s",
            (correlation,),
        ).fetchone()
        prior_rows, prior_odds_rows = int(prior_rows), int(prior_odds_rows)
        remaining_manifest_attempts = governing_limit - prior_rows
        report["manifest_usage_before"] = {
            "correlation_version": "V2_ALL_COMMAND_ATTEMPTS",
            "legacy_correlated_rows": legacy_rows,
            "prior_v2_manifest_attempts": prior_rows,
            "prior_v2_non_discovery_attempts": prior_odds_rows,
            "remaining_v2_manifest_attempts": max(0, remaining_manifest_attempts),
            "legacy_usage_attribution": (
                "UNRESOLVED_PRIOR_V1_BOOK_REQUESTS" if legacy_rows else "NO_LEGACY_ROWS_FOUND"),
        }
        if legacy_rows:
            # V1 correlated discovery but not its bookmaker requests. The
            # visible legacy row count cannot certify unused manifest allowance.
            report["status"] = "BLOCKED_LEGACY_MANIFEST_USAGE_UNATTRIBUTED"
            return 2, report
        if prior_odds_rows:
            report["status"] = "BLOCKED_MANIFEST_ALREADY_USED"
            return 2, report
        if remaining_manifest_attempts < planned_total:
            report["status"] = "BLOCKED_REQUEST_CEILING"
            report["reason"] = "INSUFFICIENT_REMAINING_MANIFEST_ALLOWANCE_FOR_PLANNED_INVOCATION"
            return 2, report
        month_used_before = month_to_date_count(conn, month=billing_month(clock()))
        usable_remaining = max(0, config.usable_allowance - month_used_before)
        report["preflight"]["isolated_ledger_month_used_before"] = month_used_before
        report["preflight"]["isolated_ledger_remaining_before"] = usable_remaining
        if usable_remaining < planned_total:
            report["status"] = "BLOCKED_ALLOWANCE"
            return 2, report
        cap = OddspapiAttemptCap(remaining_manifest_attempts)
        discovery_trace: list[dict] = []
        discovery_receipt = None
        try:
            discovery_binding = OddspapiLedgerBinding(
                conn=conn, config=config, request_purpose="DISCOVERY",
                classification="SHADOW", correlation_id=correlation,
                attempt_cap=cap, trace_sink=discovery_trace.append)
            discovery_receipt, rows = fetch_oddspapi_tennis_fixtures(
                api_key, from_at=clock() - timedelta(hours=1),
                to_at=clock() + timedelta(days=2), require_odds=False,
                timeout=10, max_attempts=1, ledger=discovery_binding, clock=clock)
            report["discovery"] = {
                "status": "RECEIVED", "received_at_utc": _iso(discovery_receipt),
                "row_count": len(rows), "trace": discovery_trace,
            }
        except TransportError as exc:
            report["discovery"] = {
                "status": "TRANSPORT_FAILED", "kind": getattr(exc, "kind", type(exc).__name__),
                "category": getattr(exc, "category", None), "trace": discovery_trace,
            }
            report["status"] = "STOPPED_ENTITLEMENT_OR_DISCOVERY_FAILURE"
            return 2, report
        if discovery_receipt is None or discovery_receipt.utcoffset() is None:
            report["status"] = "BLOCKED_INVALID_DISCOVERY_RECEIPT"
            return 2, report
        resolved_identity, identity_diagnostics = resolve_fixture_provider_identity(
            conn, rows, manifest_fixture=manifest["fixture"], seeded=seeded,
            discovery_receipt=discovery_receipt)
        if resolved_identity is None:
            report["status"] = "IDENTITY_UNAVAILABLE"
            report["identity_resolution"] = {
                **identity_diagnostics, "substitution_allowed": False,
            }
            return 2, report
        envelope = resolved_identity["envelope"]
        resolution = resolved_identity["resolution"]
        resolution_method = resolved_identity["method"]
        candidate = resolution.candidate
        try:
            persisted = persist_resolved_provider_identity(
                conn, envelope=envelope, resolution=resolution, seeded=seeded,
                manifest_fixture=manifest["fixture"],
                discovery_receipt=discovery_receipt)
        except RuntimeError:
            report["status"] = "IDENTITY_PERSISTENCE_FAILED"
            return 2, report
        discovery_start = next(
            (event for event in discovery_trace
             if event.get("stage") == "REQUEST_START" and event.get("at")),
            None,
        )
        discovery_http = next(
            (event for event in discovery_trace
             if event.get("stage") == "HTTP_RECEIPT"), None,
        )
        raw_row = envelope.raw_payload
        # The discovery endpoint returns one batch payload with a single HTTP
        # receipt for all rows. Persist the selected row and its hash, but do
        # not invent a per-fixture discovery receipt that did not exist.
        discovery_row = {
            "fixture_id": envelope.fixture_id,
            "provider_row_sha256": hashlib.sha256(
                json.dumps(raw_row, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "provider_row": raw_row,
            "batch_request_started_at_utc": (
                discovery_start.get("at") if discovery_start else None),
            "batch_request_ledger_id": (
                discovery_start.get("ledger_id") if discovery_start else None),
            "batch_http_receipt_at_utc": (
                discovery_http.get("at") if discovery_http else None),
            "batch_received_at_utc": _iso(discovery_receipt),
            "individual_fixture_receipt_available": False,
            "batch_receipt_available": True,
            "receipt_scope": (
                "batch discovery response receipt shared by all discovery rows; "
                "no individual per-fixture discovery receipt exists"
            ),
        }
        report["discovery"]["individual_fixture_receipt"] = discovery_row
        report["identity_resolution"] = {
            **identity_diagnostics,
            "fixture_id": envelope.fixture_id,
            "tournament_id": envelope.tournament_id,
            "participant_1_id": envelope.participant_1_id,
            "participant_1_name": envelope.participant_1_name,
            "participant_2_id": envelope.participant_2_id,
            "participant_2_name": envelope.participant_2_name,
            "start_time_utc": _iso(envelope.match_start_at),
            "orientation": candidate.provider_orientation,
            "resolution_status": persisted.status,
            "resolution_reason": resolution.reason,
            "resolution_method": resolution_method,
            "discovery_row_sha256": discovery_row["provider_row_sha256"],
            "batch_discovery_received_at_utc": _iso(discovery_receipt),
        }
        fixture = ApprovedFixture(
            match_id=seeded["match_id"], match_version_id=seeded["match_version_id"],
            api_tennis_id=manifest["fixture"]["api_tennis_match_id"],
            oddspapi_id=envelope.fixture_id,
            tournament_id=envelope.tournament_id,
            provider_player_1=envelope.participant_1_id,
            provider_player_2=envelope.participant_2_id,
            orientation=candidate.provider_orientation,
            scheduled_start=envelope.match_start_at,
            approval_reference=manifest["authorization_reference"],
        )
        cutoff = clock()
        if not _ready(conn, fixture, cutoff):
            report["status"] = "BLOCKED_FIXTURE_NOT_ELIGIBLE_AT_CUTOFF"
            return 2, report
        odds_trace: list[dict] = []
        def traced_fetch(key, **kwargs):
            # Bind every attempt to the same exact manifest, including retries.
            kwargs["ledger"].correlation_id = correlation
            kwargs["ledger"].trace_sink = odds_trace.append
            return fetch_oddspapi_tennis_odds_by_tournaments(key, **kwargs)
        # The collector subtracts the configured reserve itself. Supply the
        # remaining ledger allowance BEFORE that reserve, after discovery.
        collection_month_used = month_to_date_count(conn, month=billing_month(clock()))
        collection_remaining_before_reserve = max(0, config.monthly_limit - collection_month_used)
        report["preflight"]["isolated_ledger_month_used_at_collection"] = collection_month_used
        report["preflight"]["collector_remaining_before_reserve"] = collection_remaining_before_reserve
        report["preflight"]["collector_usable_after_reserve"] = max(
            0, collection_remaining_before_reserve - config.reserve)
        report["preflight"]["collector_allowance_scope"] = "ISOLATED_LEDGER_ESTIMATE_NOT_PROVIDER_ACCOUNT_PROOF"
        collection = collect_approved_preissue(
            conn, (seeded["match_id"],), cutoff, fixtures=[fixture],
            api_key=api_key,
            authorization_reference=manifest["authorization_reference"],
            retention_reference=manifest["retention_reference"],
            entitlement_verified=True,
            verified_remaining=collection_remaining_before_reserve,
            ledger_config=config, attempt_cap=cap, clock=clock,
            fetch=traced_fetch,
        )
        report["collection"] = collection
        report["odds_trace"] = odds_trace
        item = collection["fixtures"][seeded["match_id"]]
        # Attribute this invocation by the native transport trace's ledger IDs.
        # Other requests in the same time window still consume monthly allowance,
        # but are not this invocation's attempts or its completion evidence.
        traced_ledger_ids = sorted({
            event["ledger_id"] for event in [*discovery_trace, *odds_trace]
            if type(event.get("ledger_id")) is int and event["ledger_id"] > 0
        })
        ledger_rows = conn.execute(
            """SELECT oddspapi_request_ledger_id, requested_at, endpoint, bookmaker,
                      request_purpose, attempt_status, http_status, error_kind, correlation_id
               FROM oddspapi_request_ledger
               WHERE oddspapi_request_ledger_id = ANY(%s)
               ORDER BY oddspapi_request_ledger_id""",
            (traced_ledger_ids,),
        ).fetchall()
        attribution_complete = len(ledger_rows) == len(traced_ledger_ids) == cap.used
        report["ledger_receipts"] = [
            {"id": int(r[0]), "requested_at_utc": _iso(r[1]), "endpoint": r[2],
             "bookmaker": r[3], "purpose": r[4], "attempt_status": r[5],
             "http_status": r[6], "error_kind": r[7]}
            for r in ledger_rows
        ]
        report["actual_request_consumption"] = {
            "scope": "CURRENT_INVOCATION_TRACE_LEDGER_IDS",
            "trace_ledger_ids": traced_ledger_ids,
            "ledger_attribution_complete": attribution_complete,
            "ledger_reserved_count": len(ledger_rows),
            "ledger_http_200_success_count": sum(
                1 for r in ledger_rows
                if r[5] == "SUCCESS" and r[6] == 200),
            "attempt_cap_used": cap.used,
            "attempt_cap_limit": cap.limit,
            "discovery_requests": sum(1 for r in ledger_rows if r[4] == "DISCOVERY"),
            "odds_requests": sum(1 for r in ledger_rows if r[4] == "QUALIFICATION"),
        }
        # Per-book evidence from genuine raw/normalized rows.
        book_evidence = {}
        for slug, book in item["books"].items():
            if not isinstance(book, dict) or not book.get("raw_ids"):
                book_evidence[slug] = {"provider_bookmaker_key": slug,
                                       "status": book.get("status") if isinstance(book, dict) else None}
                continue
            received = _aware(book["received_at"])
            starts = [e for e in odds_trace
                      if e.get("stage") == "REQUEST_START"
                      and e.get("scope", {}).get("bookmaker") == slug]
            started_at = _aware(starts[-1]["at"]) if starts and starts[-1].get("at") else None
            book_evidence[slug] = _book_evidence(
                conn, fixture_slug=slug, raw_ids=book["raw_ids"],
                received_at=received, request_started_at=started_at,
                collection_book=book)
        report["book_evidence"] = book_evidence
        pending = pending_for_match(conn, seeded["match_id"])
        report["pending_capture_state"] = None if pending is None else {
            "state": pending.state, "attempt_count": pending.attempt_count,
            "last_reason": pending.last_reason,
            "evidence_sha256": pending.evidence_sha256,
            "deadline_utc": _iso(pending.deadline),
            "last_attempt_at_utc": _iso(pending.last_attempt_at),
        }
        # Offer admissibility at the verification clock, without publication.
        quotes = load_match_quotes(conn, seeded["match_id"])
        offer = select_offer(quotes, match_id=seeded["match_id"], selected_side=1,
                             decision_as_of=clock(), max_staleness_minutes=15)
        report["offer_admissibility"] = {
            "selected_side_probe": 1,
            "status": offer.status, "reason": offer.reason,
            "bookmaker_code": offer.pair.bookmaker_code if offer.pair else None,
            "player_1_price": (str(offer.pair.player_1.decimal_price)
                               if offer.pair else None),
            "player_2_price": (str(offer.pair.player_2.decimal_price)
                               if offer.pair else None),
            "booksum": str(offer.pair.booksum) if offer.pair else None,
            "offered_at_utc": _iso(offer.pair.offered_at) if offer.pair else None,
            "durable_at_utc": _iso(offer.pair.durable_at) if offer.pair else None,
            "evaluated_at_utc": _iso(offer.evaluated_at) if offer.evaluated_at else None,
        }
        # A copied artifact is retained, but is not an authenticated original.
        evidence_path = _resolve_path(manifest["forecast_evidence_path"])
        forecast_raw = evidence_path.read_bytes()
        report["imported_forecast_evidence"] = json.loads(forecast_raw)
        forecast_binding = inspect_forecast_evidence(
            forecast_raw, frozen_fixture=manifest["fixture"])
        report["forecast_evidence_binding"] = forecast_binding
        bound_forecast = forecast_binding["selected_manager"]
        # Keep upstream earliest-row ordering as an imported-row diagnostic.
        # Ordering supplied rows cannot authenticate their first issue or custody,
        # and this diagnostic must never become the selected bound Manager.
        imported = report["imported_forecast_evidence"]
        supplied_rows = imported.get("manager_consensus", []) if isinstance(imported, dict) else []
        if not isinstance(supplied_rows, list) or not all(isinstance(row, dict) for row in supplied_rows):
            supplied_rows = []
        earliest_supplied = select_original_forecast(supplied_rows)
        report["imported_forecast_row_order_diagnostic"] = {
            "scope": "SUPPLIED_ARTIFACT_ROWS_ONLY_NOT_AUTHENTICATED_ORIGINAL",
            "rule": "earliest supplied as_of_utc then prediction_run_id",
            "earliest_supplied_prediction_run_id": (
                earliest_supplied.get("prediction_run_id") if earliest_supplied else None),
            "earliest_supplied_as_of_utc": (
                earliest_supplied.get("as_of_utc") if earliest_supplied else None),
            "other_supplied_prediction_run_ids": [
                row.get("prediction_run_id") for row in supplied_rows
                if row is not earliest_supplied],
            "supplied_manager_row_count": len(supplied_rows),
            "first_issue_verified": False,
            "used_for_referenced_manager_selection": False,
        }
        control_after = conn.execute(
            "SELECT action::text, count(*) FROM publication_control_events GROUP BY 1"
        ).fetchall()
        published_after = conn.execute(
            "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL"
        ).fetchone()[0]
        deliveries_after = conn.execute(
            "SELECT count(*) FROM forward_delivery_events"
        ).fetchone()[0]
        report["publication_control_after"] = {
            "events": {str(a): int(c) for a, c in control_after},
            "published_decisions": int(published_after),
            "delivery_events": int(deliveries_after),
        }
        if bound_forecast is not None:
            manager_withholding = (
                "REFERENCED_MANAGER_" + str(bound_forecast["manager_status"]) + ":"
                + str(bound_forecast["reason_code"]))
        else:
            manager_withholding = "ORIGINAL_FORECAST_NOT_VERIFIED_FROM_IMPORTED_ARTIFACT"
        report["eligibility_or_withholding_reason"] = {
            "referenced_forecast_manager_status": (
                bound_forecast["manager_status"] if bound_forecast else None),
            "referenced_forecast_manager_reason": (
                bound_forecast["reason_code"] if bound_forecast else None),
            "forecast_binding_status": forecast_binding["status"],
            "original_first_issue_verified": False,
            "offer_status": offer.status,
            "publication_control": "HALT",
            "withholding": (
                manager_withholding + "; PUBLICATION_HALT_HAS_NOT_BEEN_RELEASED"),
            "customer_visible_published_count": int(published_after),
            "customer_delivery_messages": int(deliveries_after),
        }
        report["zero_customer_publication"] = bool(
            published_after == published_before
            and deliveries_after == deliveries_before == 0)
        report["halt_preserved"] = bool(
            report["publication_control_after"]["events"]
            == report["publication_control_before"]["events"])
        captured_complete = [
            slug for slug, book in book_evidence.items()
            if isinstance(book.get("two_sided_price_evidence"), dict)]
        report["status"] = (
            "COMPLETED_GENUINE_SUPPLIER_VERIFICATION_CAPTURED_OR_WITHHELD"
            if attribution_complete and len(ledger_rows) <= governing_limit and cap.used <= cap.limit else
            "COMPLETED_WITH_REQUEST_INCOMPLETENESS")
        report["genuine_supplier_evidence"] = True
        report["simulated_acquisition"] = False
        report["complete_two_sided_books"] = captured_complete
    if report_dir is not None:
        report_dir.mkdir(parents=True, exist_ok=True)
        out = report_dir / f"forward-verification-{manifest_sha[:12]}.json"
        out.write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n",
                       encoding="utf-8", newline="\n")
        report["report_path"] = str(out)
    return 0, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--report-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        code, report = run(args.manifest, args.report_dir)
    except Exception as exc:
        print("FORWARD_BOOKMAKER_VERIFICATION_STOP " + type(exc).__name__, flush=True)
        return 2
    print("FORWARD_BOOKMAKER_VERIFICATION_REPORT "
          + json.dumps(report, sort_keys=True, default=str), flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
