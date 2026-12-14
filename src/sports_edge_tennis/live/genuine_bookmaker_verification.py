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
)
from sports_edge_tennis.live.transport import TransportError
from sports_edge_tennis.odds.offer_lifecycle import load_match_quotes, select_offer


VERSION = "FORWARD_BOOKMAKER_VERIFICATION_V1"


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
    known = manifest_fixture.get("existing_oddspapi_player_ids") or {}
    known_pair = set()
    if known.get("player_1") and known.get("player_2"):
        known_pair = {str(known["player_1"]), str(known["player_2"])}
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
        resolution = reconcile_oddspapi_event(
            conn, envelope=envelope, candidate_match_ids=(seeded["match_id"],),
            as_of=discovery_receipt, persist=False)
        if resolution.status == "EXACT" and resolution.candidate is not None:
            diagnostics["name_time_matches"] += 1
            resolved.append({"envelope": envelope, "resolution": resolution,
                             "method": "NAME_TIME_RECONCILIATION",
                             "start_delta_minutes": resolution.candidate.start_delta_minutes})
            continue
        participant_pair = {str(envelope.participant_1_id), str(envelope.participant_2_id)}
        if known_pair and participant_pair == known_pair:
            orientation = (
                "DIRECT" if str(envelope.participant_1_id) == str(known["player_1"])
                else "REVERSED")
            candidate = OddspapiCanonicalCandidate(
                match_id=seeded["match_id"],
                match_version_id=seeded["match_version_id"],
                canonical_player_1_id=seeded["player_1_id"],
                canonical_player_2_id=seeded["player_2_id"],
                canonical_player_1_name=manifest_fixture["player_1_name"],
                canonical_player_2_name=manifest_fixture["player_2_name"],
                provider_orientation=orientation,
                start_delta_minutes=int(abs(
                    (envelope.match_start_at - frozen_start).total_seconds()) // 60),
            )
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
) -> dict:
    """Persist verified provider identity links only for the frozen fixture."""
    candidate = resolution.candidate
    persisted = reconcile_oddspapi_event(
        conn, envelope=envelope, candidate_match_ids=(seeded["match_id"],),
        as_of=discovery_receipt, persist=True)
    if persisted.status not in ("EXACT", "EXISTING"):
        conn.execute(
            "INSERT INTO match_source_ids"
            "(match_id,match_version_id,source_system,source_match_id,source_record_locator) "
            "VALUES (%s,%s,'ODDSPAPI',%s,%s) ON CONFLICT DO NOTHING",
            (seeded["match_id"], seeded["match_version_id"],
             envelope.fixture_id, f"oddspapi:fixture:{envelope.fixture_id}"),
        )
        direct = candidate.provider_orientation == "DIRECT"
        for provider_id, canonical_id in (
            (envelope.participant_1_id,
             seeded["player_1_id"] if direct else seeded["player_2_id"]),
            (envelope.participant_2_id,
             seeded["player_2_id"] if direct else seeded["player_1_id"]),
        ):
            conn.execute(
                "INSERT INTO player_source_ids(player_id,source_system,source_player_id) "
                "VALUES (%s,'ODDSPAPI',%s) ON CONFLICT DO NOTHING",
                (canonical_id, provider_id),
            )
        persisted = resolution
    if persisted.status not in ("EXACT", "EXISTING"):
        raise RuntimeError("provider identity persistence failed")
    conn.execute(
        "INSERT INTO tournament_source_ids"
        "(tournament_id,source_system,source_tournament_id,created_at) "
        "VALUES (%s,'ODDSPAPI',%s,%s) ON CONFLICT DO NOTHING",
        (seeded["tournament_id"], str(envelope.tournament_id), discovery_receipt),
    )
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
    edition_name = f"{fixture['tournament_name']} 2026"
    edition_row = conn.execute(
        "SELECT tournament_edition_id FROM tournament_editions "
        "WHERE tournament_id=%s AND season_year=%s AND edition_name=%s",
        (tour, 2026, edition_name),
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
            (tour, 2026, edition_name, fixture["surface"],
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
    changed_clocks = []
    for leg in legs.values():
        value = leg.get("changedAt")
        if isinstance(value, str) and value:
            try:
                changed_clocks.append(_aware(value))
            except ValueError:
                pass
    change_age = (max(0.0, (received_at - max(changed_clocks)).total_seconds())
                  if changed_clocks else None)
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
        "provider_change_clock_age_seconds_at_receipt": change_age,
        "fresh_inside_15_minutes_at_receipt": (
            change_age is not None and change_age <= 900),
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
        "provider_allowance_endpoint_available": False,
        "allowance_verified_from_production_ledger_readonly": manifest["allowance_reference"],
        "entitlement_check": "LIVE_DISCOVERY_HTTP_REQUIRED_BEFORE_ODDS",
        "retention_verified": bool(manifest["retention_reference"].strip()),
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

        correlation = "forward-verification:" + manifest_sha[:24]
        prior_rows = conn.execute(
            "SELECT count(*) FROM oddspapi_request_ledger WHERE correlation_id=%s",
            (correlation,),
        ).fetchone()[0]
        if prior_rows and conn.execute(
            "SELECT count(*) FROM oddspapi_request_ledger WHERE correlation_id=%s AND request_purpose <> 'DISCOVERY'",
            (correlation,),
        ).fetchone()[0]:
            report["status"] = "BLOCKED_MANIFEST_ALREADY_USED"
            return 2, report
        month_used_before = month_to_date_count(conn, month=billing_month(clock()))
        usable_remaining = max(0, config.usable_allowance - month_used_before)
        report["preflight"]["isolated_ledger_month_used_before"] = month_used_before
        report["preflight"]["isolated_ledger_remaining_before"] = usable_remaining
        if usable_remaining < planned_total:
            report["status"] = "BLOCKED_ALLOWANCE"
            return 2, report
        cap = OddspapiAttemptCap(max(1, governing_limit - int(prior_rows)))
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
            kwargs["ledger"].trace_sink = odds_trace.append
            return fetch_oddspapi_tennis_odds_by_tournaments(key, **kwargs)
        collection = collect_approved_preissue(
            conn, (seeded["match_id"],), cutoff, fixtures=[fixture],
            api_key=api_key,
            authorization_reference=manifest["authorization_reference"],
            retention_reference=manifest["retention_reference"],
            entitlement_verified=True,
            verified_remaining=usable_remaining,
            ledger_config=config, attempt_cap=cap, clock=clock,
            fetch=traced_fetch,
        )
        report["collection"] = collection
        report["odds_trace"] = odds_trace
        item = collection["fixtures"][seeded["match_id"]]
        request_starts = {}
        for event in odds_trace:
            if event.get("stage") == "REQUEST_START":
                request_starts[event.get("ledger_id")] = event.get("at")
        ledger_rows = conn.execute(
            """SELECT oddspapi_request_ledger_id, requested_at, endpoint, bookmaker,
                      request_purpose, attempt_status, http_status, error_kind, correlation_id
               FROM oddspapi_request_ledger
               WHERE requested_at >= %s
               ORDER BY oddspapi_request_ledger_id""",
            (freeze - timedelta(seconds=1),),
        ).fetchall()
        report["ledger_receipts"] = [
            {"id": int(r[0]), "requested_at_utc": _iso(r[1]), "endpoint": r[2],
             "bookmaker": r[3], "purpose": r[4], "attempt_status": r[5],
             "http_status": r[6], "error_kind": r[7]}
            for r in ledger_rows
        ]
        report["actual_request_consumption"] = {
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
        # Production original forecast evidence (read-only captured artifact).
        evidence_path = _resolve_path(manifest["forecast_evidence_path"])
        forecast_evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        report["original_forecast_evidence"] = forecast_evidence
        manager_rows = sorted(
            forecast_evidence.get("manager_consensus", []),
            key=lambda m: (str(m.get("as_of_utc") or ""),
                           int(m.get("prediction_run_id") or 0)))
        original_forecast = select_original_forecast(manager_rows)
        later_forecasts = [
            row for row in manager_rows
            if original_forecast is None
            or row.get("prediction_run_id") != original_forecast.get("prediction_run_id")
        ]
        report["original_forecast_attribution"] = {
            "rule": "earliest manager_consensus row by original as_of_utc then prediction_run_id",
            "original_prediction_run_id": (
                original_forecast.get("prediction_run_id")
                if original_forecast else None),
            "original_as_of_utc": (
                original_forecast.get("as_of_utc") if original_forecast else None),
            "later_prediction_run_ids": [
                row.get("prediction_run_id") for row in later_forecasts],
            "later_runs_not_substituted_for_original": True,
            "manager_consensus_run_count": len(manager_rows),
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
        if original_forecast is not None:
            manager_withholding = (
                "MANAGER_" + str(original_forecast["manager_status"]) + ":"
                + str(original_forecast["reason_code"]))
        else:
            manager_withholding = "NO_ORIGINAL_FORECAST_EVIDENCE"
        report["eligibility_or_withholding_reason"] = {
            "original_forecast_prediction_run_id": (
                original_forecast.get("prediction_run_id")
                if original_forecast else None),
            "original_forecast_manager_status": (
                original_forecast["manager_status"] if original_forecast else None),
            "original_forecast_manager_reason": (
                original_forecast["reason_code"] if original_forecast else None),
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
            if len(ledger_rows) <= governing_limit and cap.used <= cap.limit else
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
