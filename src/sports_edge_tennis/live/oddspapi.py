from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping, Sequence

import requests

from sports_edge_tennis.live.transport import DEFAULT_TIMEOUT, TransportError


ODDSPAPI_BASE_URL = "https://api.oddspapi.io/v4"
ODDSPAPI_TENNIS_SPORT_ID = 12
# Renewed Tennis Normal plan (Nov 2026): only these three licensed books.
# Do not query unlicensed bookmakers; the monthly ledger remains capped at 5,000.
ODDSPAPI_PLAN_BOOKMAKERS = ("pinnacle+30", "1xbet", "bet365")
ODDSPAPI_SHARP_BOOKMAKER = "pinnacle+30"
# /v4/odds-by-tournaments accepts exactly one `bookmaker` and at most five
# `tournamentIds` per request.
MAX_ODDSPAPI_TOURNAMENTS_PER_REQUEST = 5


@dataclass(frozen=True)
class OddspapiTennisFixtureEnvelope:
    fixture_id: str
    tournament_id: int
    participant_1_id: str
    participant_1_name: str
    participant_2_id: str
    participant_2_name: str
    match_start_at: datetime
    betradar_id: str | None
    raw_payload: dict[str, Any]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def fetch_oddspapi_tennis_fixtures(
    api_key: str,
    *,
    from_at: datetime,
    to_at: datetime,
    bookmakers: Sequence[str] | None = (ODDSPAPI_SHARP_BOOKMAKER,),
    require_odds: bool = True,
    timeout: float = DEFAULT_TIMEOUT,
    max_attempts: int = 3,
    base_url: str = ODDSPAPI_BASE_URL,
    clock: callable | None = None,
    ledger: Any | None = None,
) -> tuple[datetime, list[dict[str, Any]]]:
    if from_at.tzinfo is None or to_at.tzinfo is None:
        raise ValueError("OddsPapi fixture window must be timezone-aware")
    if to_at <= from_at:
        raise ValueError("OddsPapi fixture window must have to_at > from_at")
    if to_at - from_at >= timedelta(days=10):
        raise ValueError("OddsPapi sport fixture window must be under 10 days")
    key = str(api_key or "").strip()
    if not key:
        raise ValueError("OddsPapi API key must be non-empty")
    clock = clock or _utc_now
    params = {
        "apiKey": key,
        "sportId": ODDSPAPI_TENNIS_SPORT_ID,
        "from": _iso_z(from_at),
        "to": _iso_z(to_at),
        "statusId": 0,
        "language": "en",
    }
    # Identity discovery must not require an existing quote or a particular
    # bookmaker: either ``bookmakers=None`` or ``require_odds=False`` selects the
    # unpriced fixture-discovery path, which omits both filters (different from
    # hasOdds=false, which would return only unpriced fixtures). Any other caller
    # keeps the legacy filtered transport.
    if require_odds and bookmakers is not None:
        params["hasOdds"] = "true"
        params["bookmakers"] = ",".join(_clean_bookmakers(bookmakers))
    receipts = []
    payload = _get_json(
        f"{base_url.rstrip('/')}/fixtures",
        params=params,
        timeout=timeout,
        label="oddspapi fixtures",
        ledger=ledger,
        max_attempts=max_attempts,
        receipt_clock=clock,
        receipt_sink=receipts.append,
    )
    return receipts[-1], _fixture_list(payload)


def fetch_oddspapi_tennis_odds_by_tournaments(
    api_key: str,
    *,
    tournament_ids: Sequence[int],
    bookmaker: str = ODDSPAPI_SHARP_BOOKMAKER,
    timeout: float = DEFAULT_TIMEOUT,
    max_attempts: int = 3,
    base_url: str = ODDSPAPI_BASE_URL,
    clock: callable | None = None,
    ledger: Any | None = None,
) -> tuple[datetime, list[dict[str, Any]]]:
    ids = tuple(dict.fromkeys(int(value) for value in tournament_ids))
    if not ids:
        raise ValueError("OddsPapi tournament_ids must be non-empty")
    if len(ids) > MAX_ODDSPAPI_TOURNAMENTS_PER_REQUEST:
        raise ValueError(
            "OddsPapi odds-by-tournaments accepts at most "
            f"{MAX_ODDSPAPI_TOURNAMENTS_PER_REQUEST} tournament ids per request"
        )
    key = str(api_key or "").strip()
    if not key:
        raise ValueError("OddsPapi API key must be non-empty")
    book = str(bookmaker or "").strip()
    if not book:
        raise ValueError("OddsPapi bookmaker must be non-empty")
    clock = clock or _utc_now
    params = {
        "apiKey": key,
        "tournamentIds": ",".join(str(value) for value in ids),
        "bookmaker": book,
        "language": "en",
        "verbosity": 3,
        "oddsFormat": "decimal",
    }
    receipts = []
    payload = _get_json(
        f"{base_url.rstrip('/')}/odds-by-tournaments",
        params=params,
        timeout=timeout,
        label="oddspapi tournament odds",
        ledger=ledger,
        bookmaker=book,
        chunk_size=len(ids),
        max_attempts=max_attempts,
        receipt_clock=clock,
        receipt_sink=receipts.append,
    )
    return receipts[-1], _fixture_list(payload)


_FALLBACK_STAT_KEYS = (
    "batch_requests",
    "batch_404",
    "fallback_requests",
    "fallback_ok",
    "fallback_404",
    "fallback_budget_exhausted",
)


def fetch_oddspapi_tennis_odds_for_books(
    api_key: str,
    *,
    tournament_ids: Sequence[int],
    bookmakers: Sequence[str] = ODDSPAPI_PLAN_BOOKMAKERS,
    chunk_size: int = MAX_ODDSPAPI_TOURNAMENTS_PER_REQUEST,
    timeout: float = DEFAULT_TIMEOUT,
    base_url: str = ODDSPAPI_BASE_URL,
    clock: callable | None = None,
    ledger: Any | None = None,
    fallback_budget: int = 0,
    fallback_stats: dict[str, int] | None = None,
    metadata_out: dict[str, Any] | None = None,
) -> tuple[datetime, list[dict[str, Any]], int]:
    """Fetch odds-by-tournaments for several bookmakers within the endpoint limits.

    Returns ``(received_at, rows, requests_used)``. The caller is responsible for
    pacing between calls; this helper only enforces the per-request limits.

    ``odds-by-tournaments`` batches up to five tournament ids per request and
    returns HTTP 404 when any id in the batch is unknown/stale, which would
    otherwise discard the valid ids too. When a multi-id batch returns 404 the
    chunk is retried one tournament id at a time, bounded by ``fallback_budget``
    extra requests (counted against the OddsPapi per-cycle cap), preserving
    pacing. Individual 404s are classified unavailable and skipped; valid rows
    are retained. Non-404 failures still propagate. Every request (batch or
    fallback) is recorded through the request ledger.
    """
    ids = tuple(dict.fromkeys(int(value) for value in tournament_ids))
    if not ids:
        raise ValueError("OddsPapi tournament_ids must be non-empty")
    cleaned_books = _clean_bookmakers(bookmakers)
    size = min(max(1, int(chunk_size)), MAX_ODDSPAPI_TOURNAMENTS_PER_REQUEST)
    stats = fallback_stats if fallback_stats is not None else {}
    for key in _FALLBACK_STAT_KEYS:
        stats.setdefault(key, 0)
    budget = max(0, int(fallback_budget))
    fallback_used = 0
    rows: list[dict[str, Any]] = []
    requests_used = 0
    received_at: datetime | None = None
    first = True
    # Local request-scope evidence. A successful HTTP 200 response for one
    # bookmaker covers exactly the requested tournament ids in that chunk. If
    # the response omits a discovered fixture, that is negative evidence for
    # that requested book, never permission to reuse an older cached quote.
    successful_requests: list[dict[str, Any]] = []

    def _record_receipt(chunk_rows, book, receipt, requested_ids):
        # Local transport evidence, never a supplier generation or change time.
        # Overwrite the reserved field even if a provider response contains it.
        if receipt.tzinfo is None or receipt.utcoffset() is None:
            raise ValueError("board receipt must be timezone-aware")
        successful_requests.append({
            "bookmaker": book,
            "tournament_ids": [int(value) for value in requested_ids],
            "received_at": receipt.isoformat(),
            "row_count": len(chunk_rows),
        })
        for row in chunk_rows:
            rows.append({**row, "_brazzy365_request_receipts": {book: receipt.isoformat()}})

    def _pace() -> None:
        nonlocal first
        if not first:
            # OddsPapi enforces a short endpoint cooldown; pace explicitly.
            time.sleep(1.0)
        first = False

    for book in _clean_bookmakers(bookmakers):
        for offset in range(0, len(ids), size):
            _pace()
            chunk = ids[offset : offset + size]
            try:
                received_at, chunk_rows = fetch_oddspapi_tennis_odds_by_tournaments(
                    api_key,
                    tournament_ids=chunk,
                    bookmaker=book,
                    timeout=timeout,
                    base_url=base_url,
                    clock=clock,
                    ledger=ledger,
                )
                requests_used += 1
                stats["batch_requests"] += 1
                _record_receipt(chunk_rows, book, received_at, chunk)
                continue
            except TransportError as exc:
                requests_used += 1
                stats["batch_requests"] += 1
                if exc.kind != "HTTP_404":
                    raise
                if len(chunk) <= 1:
                    # A single stale id is unavailable, not fatal.
                    continue
                stats["batch_404"] += 1

            for tournament_id in chunk:
                if fallback_used >= budget:
                    stats["fallback_budget_exhausted"] += 1
                    continue
                _pace()
                fallback_used += 1
                requests_used += 1
                stats["fallback_requests"] += 1
                try:
                    received_at, chunk_rows = fetch_oddspapi_tennis_odds_by_tournaments(
                        api_key,
                        tournament_ids=(tournament_id,),
                        bookmaker=book,
                        timeout=timeout,
                        base_url=base_url,
                        clock=clock,
                        ledger=ledger,
                    )
                    stats["fallback_ok"] += 1
                    _record_receipt(chunk_rows, book, received_at, (tournament_id,))
                except TransportError as inner:
                    if inner.kind == "HTTP_404":
                        stats["fallback_404"] += 1
                        continue
                    raise
    scopes = [
        {"bookmaker": item["bookmaker"],
         "tournament_ids": list(item["tournament_ids"]),
         "received_at": item["received_at"],
         "row_count": item["row_count"]}
        for item in successful_requests
    ]
    if metadata_out is not None:
        metadata_out.clear()
        metadata_out["requested_bookmakers"] = list(cleaned_books)
        metadata_out["successful_requests"] = scopes
    if rows and scopes:
        for row in rows:
            row.setdefault("_brazzy365_requested_bookmakers", list(cleaned_books))
            row.setdefault("_brazzy365_successful_requests", scopes)
    return received_at or (clock or _utc_now)(), rows, requests_used


def _board_binding_conflicts(anchor: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    # Sparse repeated identity is allowed by the existing discovery/cache
    # contract; a contradictory explicit identity is never silently erased.
    for key in ("sportId", "tournamentId", "participant1Id", "participant2Id"):
        a, b = anchor.get(key), row.get(key)
        if a is not None and b is not None and str(a).strip() != str(b).strip():
            return True
    if anchor.get("startTime") is not None and row.get("startTime") is not None:
        try:
            if _parse_timestamp(anchor["startTime"], "bad anchor") != _parse_timestamp(row["startTime"], "bad board"):
                return True
        except ValueError:
            return True
    return False


def _hold_book(reason: str, payloads: Sequence[Any]) -> dict[str, Any]:
    # Local provenance, not a fabricated supplier suspension flag. Preserve
    # conflicting inputs for the existing raw observation persistence route.
    return {"_brazzy365_market_hold": reason,
            "_brazzy365_conflicting_book_payloads": list(payloads)}


def merge_oddspapi_odds_books(
    fixture_rows: Sequence[Mapping[str, Any]],
    odds_rows: Sequence[Mapping[str, Any]],
    *,
    trusted_fixture_ids: Sequence[str] | None = None,
    requested_bookmakers: Sequence[str] | None = None,
    successful_requests: Sequence[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Combine per-book odds rows onto fixture-discovery identity.

    ``odds-by-tournaments`` returns one row per (bookmaker, tournament) batch, so
    the same fixture appears multiple times with different ``bookmakerOdds``.
    Identity stays governed by discovery; book payloads are merged.

    When discovery is skipped because the identity cache is warm, the qualified
    board rows still have to remain usable: any board row whose ``fixtureId`` is
    a caller-supplied trusted (cached) identity is merged onto its own identity
    fields. Downstream reconciliation validates that identity against the
    persisted canonical mapping, so a board row is never the sole authority.
    Rows without a trusted identity are dropped (fail closed).
    """
    discovery: dict[str, dict[str, Any]] = {}
    discovery_states: dict[str, list[Any]] = {}
    disputed = set()
    for row in fixture_rows:
        fixture_id = str(row.get("fixtureId") or "").strip()
        if not fixture_id:
            continue
        if "statusId" in row:
            discovery_states.setdefault(fixture_id, []).append(row["statusId"])
        if fixture_id in discovery:
            if _board_binding_conflicts(discovery[fixture_id], row):
                disputed.add(fixture_id)
        else:
            discovery[fixture_id] = dict(row)

    trusted = {str(value).strip() for value in (trusted_fixture_ids or ())
               if str(value).strip()}
    identity_keys = {
        "fixtureId", "sportId", "tournamentId",
        "participant1Id", "participant1Name", "participant2Id",
        "participant2Name", "startTime", "externalProviders",
    }
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for row in odds_rows:
        fixture_id = str(row.get("fixtureId") or "").strip()
        if fixture_id and (fixture_id in discovery or fixture_id in trusted):
            grouped.setdefault(fixture_id, []).append(row)
    requested: list[str] = []
    for value in requested_bookmakers or ():
        slug = str(value).strip()
        if slug and slug not in requested:
            requested.append(slug)
    for row in odds_rows:
        metadata_requested = row.get("_brazzy365_requested_bookmakers")
        if isinstance(metadata_requested, (list, tuple)):
            for value in metadata_requested:
                slug = str(value).strip()
                if slug and slug not in requested:
                    requested.append(slug)
    scopes_input: list[Mapping[str, Any]] = []
    for row in odds_rows:
        scope_values = row.get("_brazzy365_successful_requests")
        if isinstance(scope_values, (list, tuple)):
            scopes_input.extend(item for item in scope_values if isinstance(item, Mapping))
    if successful_requests:
        scopes_input.extend(item for item in successful_requests if isinstance(item, Mapping))
    successful_scopes: list[dict[str, Any]] = []
    for scope in scopes_input:
        slug = str(scope.get("bookmaker") or "").strip()
        ids_raw = scope.get("tournament_ids")
        receipt_raw = scope.get("received_at")
        if not slug or not isinstance(ids_raw, (list, tuple)) or not receipt_raw:
            continue
        try:
            ids = [int(value) for value in ids_raw]
            receipt = _parse_timestamp(receipt_raw, "invalid request receipt").isoformat()
            row_count_raw = scope.get("row_count", 1)
            if type(row_count_raw) is not int or row_count_raw < 0:
                continue
            row_count = row_count_raw
        except (TypeError, ValueError):
            continue
        entry = {"bookmaker": slug, "tournament_ids": ids,
                 "received_at": receipt, "row_count": row_count}
        if entry not in successful_scopes:
            successful_scopes.append(entry)
    if requested:
        # A successful per-book response that omits a discovered fixture is
        # negative evidence for that book. Preserve the discovered identity and
        # let ingestion persist an explicit request-scope hold, instead of
        # silently falling back to an older cached price.
        covered_tournaments = {
            int(value)
            for scope in successful_scopes
            if scope["row_count"] > 0
            for value in scope["tournament_ids"]
        }
        for fixture_id, row in discovery.items():
            if fixture_id in grouped:
                continue
            try:
                tournament_id = int(row.get("tournamentId"))
            except (TypeError, ValueError):
                continue
            if successful_scopes and tournament_id not in covered_tournaments:
                continue
            grouped[fixture_id] = []
    merged = []
    for fixture_id, rows in grouped.items():
        base = discovery.get(fixture_id)
        if base is None:
            if not rows:
                continue
            base = rows[0]
        target = dict(base)
        # Compare BEFORE overwriting identity. Warm-cache conflicts hold all
        # represented books rather than selecting one version by arrival order.
        binding_bad = fixture_id in disputed or any(
            _board_binding_conflicts(base, row) for row in rows
        )
        # Also compare board pairs in case discovery is sparse.
        binding_bad = binding_bad or any(
            _board_binding_conflicts(left, right)
            for i, left in enumerate(rows) for right in rows[i+1:]
        )
        # Explicit state disagreement is not resolved by arrival order. A
        # sparse board can omit status, but conflicting/invalid supplied
        # values cannot be silently replaced by another bookmaker's state.
        states = discovery_states.get(fixture_id, []) + [
            row["statusId"] for row in rows if "statusId" in row
        ]
        state_bad = bool(states) and (
            any(type(value) is not int for value in states)
            or any(value != states[0] for value in states[1:])
        )
        by_book: dict[str, list[Any]] = {}
        receipts_by_book: dict[str, list[datetime | None]] = {}
        tagged = any("_brazzy365_request_receipts" in row for row in rows)
        for row in rows:
            for key, value in row.items():
                if key not in ("bookmakerOdds", "_brazzy365_request_receipts",
                               "_brazzy365_book_receipts",
                               "_brazzy365_requested_bookmakers",
                               "_brazzy365_successful_requests") and key not in identity_keys:
                    target[key] = value
            books = row.get("bookmakerOdds")
            if isinstance(books, Mapping):
                for slug, payload in books.items():
                    slug = str(slug)
                    by_book.setdefault(slug, []).append(payload)
                    if tagged:
                        clocks = row.get("_brazzy365_request_receipts")
                        receipt = None
                        if isinstance(clocks, Mapping) and isinstance(clocks.get(slug), str):
                            try:
                                receipt = _parse_timestamp(clocks[slug], "invalid local receipt")
                            except (TypeError, ValueError):
                                pass
                        receipts_by_book.setdefault(slug, []).append(receipt)
            elif "bookmakerOdds" in row:
                # A malformed bookmaker container must stay attached to the
                # book request scope that returned it, not be dropped during
                # merge. Without scope metadata there is no book to attribute.
                clocks = row.get("_brazzy365_request_receipts")
                if isinstance(clocks, Mapping):
                    malformed_slugs = [str(value).strip() for value in clocks]
                else:
                    malformed_slugs = list(requested)
                for slug in malformed_slugs:
                    if not slug:
                        continue
                    by_book.setdefault(slug, []).append(books)
                    if tagged:
                        receipt = None
                        if isinstance(clocks, Mapping) and isinstance(clocks.get(slug), str):
                            try:
                                receipt = _parse_timestamp(clocks[slug], "invalid local receipt")
                            except (TypeError, ValueError):
                                pass
                        receipts_by_book.setdefault(slug, []).append(receipt)
        result_books = {}
        merged_receipts = {}
        # Preserve existing discovery books only when actually repeated in
        # board rows: do not relabel discovery-only odds as a fresh board.
        for slug, payloads in by_book.items():
            clocks = receipts_by_book.get(slug, [])
            receipt_bad = tagged and (not clocks or any(c is None for c in clocks))
            if tagged and not receipt_bad:
                merged_receipts[slug] = min(clocks).isoformat()
            if receipt_bad:
                result_books[slug] = _hold_book("REQUEST_RECEIPT_UNPROVEN", payloads)
            elif binding_bad:
                result_books[slug] = _hold_book("IDENTITY_CONFLICT", payloads)
            elif state_bad:
                result_books[slug] = _hold_book("FIXTURE_STATE_CONFLICT", payloads)
            elif any(not isinstance(payload, Mapping) for payload in payloads):
                result_books[slug] = _hold_book("MALFORMED_BOOKMAKER_PAYLOAD", payloads)
            elif any(p != payloads[0] for p in payloads[1:]):
                result_books[slug] = _hold_book("UNORDERED_BOOK_CONFLICT", payloads)
            else:
                result_books[slug] = payloads[0]
        if binding_bad:
            target["_brazzy365_conflicting_board_bindings"] = [
                {k: row[k] for k in sorted(identity_keys) if k in row}
                for row in rows
            ]
        if state_bad:
            target["_brazzy365_conflicting_fixture_states"] = states
            target.pop("statusId", None)
        target.pop("_brazzy365_request_receipts", None)
        target.pop("_brazzy365_book_receipts", None)
        if tagged:
            target["_brazzy365_book_receipts"] = merged_receipts
        target["bookmakerOdds"] = result_books
        if requested:
            target["_brazzy365_requested_bookmakers"] = list(requested)
            target["_brazzy365_successful_requests"] = [
                {"bookmaker": scope["bookmaker"],
                 "tournament_ids": list(scope["tournament_ids"]),
                 "received_at": scope["received_at"],
                 "row_count": scope["row_count"]}
                for scope in successful_scopes
            ]
        merged.append(target)
    return merged


def merge_oddspapi_fixture_odds(
    fixture_rows: Sequence[Mapping[str, Any]],
    odds_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Join odds-board rows to fixture-discovery identity by fixtureId.

    Odds-by-tournaments is optimized for price payloads and must not be relied on
    to repeat every identity field exposed by /v4/fixtures. Discovery remains
    authoritative for participants, start time, tournament, sport, and external
    provider links; the odds row overlays price/status fields.
    """
    return merge_oddspapi_odds_books(fixture_rows, odds_rows)


def parse_oddspapi_tennis_fixture(
    payload: Mapping[str, Any],
) -> OddspapiTennisFixtureEnvelope:
    fixture_id = _required_text(payload.get("fixtureId"), "missing_fixture_id")
    sport_id = _required_int(payload.get("sportId"), "missing_sport_id")
    if sport_id != ODDSPAPI_TENNIS_SPORT_ID:
        raise ValueError("non_tennis_fixture")
    tournament_id = _required_int(payload.get("tournamentId"), "missing_tournament_id")
    participant_1_id = _required_text(payload.get("participant1Id"), "missing_participant_1_id")
    participant_2_id = _required_text(payload.get("participant2Id"), "missing_participant_2_id")
    if participant_1_id == participant_2_id:
        raise ValueError("duplicate_participant_id")
    participant_1_name = _required_text(payload.get("participant1Name"), "missing_participant_1_name")
    participant_2_name = _required_text(payload.get("participant2Name"), "missing_participant_2_name")
    if participant_1_name.casefold() == participant_2_name.casefold():
        raise ValueError("duplicate_participant_name")
    match_start_at = _parse_timestamp(payload.get("startTime"), "invalid_start_time")
    external = payload.get("externalProviders")
    betradar_id = None
    if isinstance(external, Mapping) and external.get("betradarId") not in (None, ""):
        betradar_id = str(external.get("betradarId")).strip() or None
    return OddspapiTennisFixtureEnvelope(
        fixture_id=fixture_id,
        tournament_id=tournament_id,
        participant_1_id=participant_1_id,
        participant_1_name=participant_1_name,
        participant_2_id=participant_2_id,
        participant_2_name=participant_2_name,
        match_start_at=match_start_at,
        betradar_id=betradar_id,
        raw_payload=dict(payload),
    )


_RATE_LIMIT_WAIT_RE = re.compile(r"wait\s+([0-9]*\.?[0-9]+)\s*second", re.IGNORECASE)
_MAX_RATE_LIMIT_WAIT_SECONDS = 5.0
_RATE_LIMITED = "RATE_LIMITED"
_REQUEST_LIMIT_EXCEEDED = "REQUEST_LIMIT_EXCEEDED"


def _rate_limit_body(response: requests.Response) -> tuple[str | None, int | None, str]:
    """Return allowlisted 429 code, retryMs delay and wait text.

    Provider payload text is parsed only to recognize the documented quota and
    cooldown controls; it is never logged or placed in an exception.
    """
    try:
        payload = response.json()
    except (ValueError, TypeError, AttributeError):
        payload = None
    code: str | None = None
    retry_ms: int | None = None
    details = ""
    if isinstance(payload, Mapping):
        error = payload.get("error")
        if isinstance(error, Mapping):
            raw_code = error.get("code")
            if isinstance(raw_code, str):
                candidate = raw_code.strip().upper()
                if candidate in (_RATE_LIMITED, _REQUEST_LIMIT_EXCEEDED):
                    code = candidate
            raw_retry = error.get("retryMs", error.get("retry_ms"))
            if raw_retry is None:
                raw_retry = payload.get("retryMs")
            # v4 defines retryMs as an integer, not a coerced string,
            # boolean, fractional or non-finite value. Invalid values retain
            # the existing readable/header/default fallback below.
            if type(raw_retry) is int and raw_retry >= 0:
                retry_ms = raw_retry
            details = str(error.get("details") or error.get("message") or "")
        else:
            details = str(error or "")
        message = details.lower()
        if code is None:
            if "request limit exceeded" in message:
                code = _REQUEST_LIMIT_EXCEEDED
            elif "rate limited" in message or "rate limit" in message:
                code = _RATE_LIMITED
    return code, retry_ms, details


def _rate_limit_response_code(response: requests.Response) -> str | None:
    return _rate_limit_body(response)[0]


def _rate_limit_wait(response: requests.Response) -> float | None:
    headers = getattr(response, "headers", None)
    retry_after = headers.get("Retry-After") if hasattr(headers, "get") else None
    _code, retry_ms, details = _rate_limit_body(response)
    if _code == _RATE_LIMITED and retry_ms is not None:
        # Preserve the bounded synchronous wait without retrying before a
        # recognized provider cooldown has elapsed. A longer cooldown ends
        # this request; a later independently eligible attempt may retry.
        if retry_ms > _MAX_RATE_LIMIT_WAIT_SECONDS * 1000:
            return None
        return max(0.0, min(_MAX_RATE_LIMIT_WAIT_SECONDS, retry_ms / 1000.0))
    if retry_after:
        try:
            return max(0.0, min(_MAX_RATE_LIMIT_WAIT_SECONDS, float(retry_after)))
        except ValueError:
            pass
    match = _RATE_LIMIT_WAIT_RE.search(details)
    if match:
        try:
            return max(0.0, min(_MAX_RATE_LIMIT_WAIT_SECONDS,
                                float(match.group(1)) + 0.1))
        except ValueError:
            pass
    return 1.1



def _restricted_access_category(response: requests.Response) -> str:
    """Classify OddsPapi 403 from a fixed allowlist, without provider text."""
    try:
        payload = response.json()
    except (ValueError, TypeError):
        return "UNKNOWN_403"
    if not isinstance(payload, Mapping):
        return "UNKNOWN_403"
    error = payload.get("error")
    if not isinstance(error, Mapping) or error.get("code") != "RESTRICTED_ACCESS":
        return "UNKNOWN_403"
    # Response body may echo secrets. Only emit the fixed allowlisted category.
    message = str(error.get("message") or "").lower()[:300]
    if "subscription inactive" in message:
        return "SUBSCRIPTION_INACTIVE"
    if "restricted sport" in message:
        return "SPORT_NOT_INCLUDED"
    if "restricted tournament" in message:
        return "TOURNAMENT_NOT_INCLUDED"
    if "restricted bookmaker" in message or "no bookmakers available" in message:
        return "BOOKMAKER_NOT_INCLUDED"
    if "no bookmakers with live access" in message:
        return "LIVE_BOOKMAKER_NOT_INCLUDED"
    if "blocked" in message or "ip address" in message:
        return "IP_BLOCKED"
    return "SUBSCRIPTION_RESTRICTED"



def _get_json(
    url: str,
    *,
    params: Mapping[str, Any],
    timeout: float,
    label: str,
    ledger: Any | None = None,
    bookmaker: str | None = None,
    chunk_size: int | None = None,
    max_attempts: int = 3,
    receipt_clock: Any = None,
    receipt_sink: Any = None,
) -> Any:
    if type(max_attempts) is not int or not 1 <= max_attempts <= 3:
        raise ValueError("max_attempts must be between 1 and 3")
    # Only explicit request scope metadata; never the URL, API key, headers,
    # response payload, player names, prices, or exception messages.
    scope = {k:params[k] for k in ("sportId","from","to","statusId","hasOdds",
                                  "bookmakers","tournamentIds","bookmaker") if k in params}
    def trace(stage, **fields):
        callback = getattr(ledger, "trace_attempt", None)
        if callable(callback):
            callback(stage=stage, ledger_id=ledger_id, endpoint=label,
                     retry_sequence=attempt-1, **fields)
    for attempt in range(1, max_attempts + 1):
        ledger_id: int | None = None
        if ledger is not None:
            ledger_id = ledger.reserve(
                endpoint=label,
                bookmaker=bookmaker,
                chunk_size=chunk_size,
                retry_sequence=attempt - 1,
            )
        trace("REQUEST_START", at=_utc_now().isoformat(), scope=scope)
        try:
            response = requests.get(url, params=dict(params), timeout=timeout)
        except requests.exceptions.Timeout as exc:
            if ledger_id is not None:
                ledger.record(ledger_id, success=False, error_kind="TIMEOUT", retry_sequence=attempt - 1)
            raise TransportError("TIMEOUT", f"{label} request timed out") from exc
        except requests.exceptions.RequestException as exc:
            if ledger_id is not None:
                ledger.record(ledger_id, success=False, error_kind="NETWORK", retry_sequence=attempt - 1)
            raise TransportError("NETWORK", f"{label} request failed") from exc
        receipt = (receipt_clock or _utc_now)()
        if receipt.tzinfo is None or receipt.utcoffset() is None:
            raise ValueError("aware response receipt required")
        trace("HTTP_RECEIPT", at=receipt.isoformat(), http_status=response.status_code)
        if response.status_code == 200:
            try:
                payload = response.json()
                # Validate the envelope before the ledger can claim successful
                # parsing. A malformed mixed list cannot silently lose rows.
                rows = _fixture_list(payload)
            except (ValueError, TransportError) as exc:
                if ledger_id is not None:
                    ledger.record(ledger_id, success=False, http_status=200,
                                  error_kind="PARSE", retry_sequence=attempt - 1)
                trace("PARSE_REJECTED", at=_utc_now().isoformat())
                raise TransportError("PARSE", f"{label} response was not valid fixture JSON") from exc
            if ledger_id is not None:
                ledger.record(ledger_id, success=True, http_status=200, retry_sequence=attempt - 1)
            trace("PARSE_ACCEPTED", at=_utc_now().isoformat(), row_count=len(rows))
            if receipt_sink is not None:
                receipt_sink(receipt)
            return payload
        if response.status_code == 429:
            rate_code = _rate_limit_response_code(response)
            if rate_code == _REQUEST_LIMIT_EXCEEDED:
                # A request/monthly quota ceiling is deterministic until the
                # account allowance renews. Never retry it as if it were a
                # short endpoint cooldown.
                if ledger_id is not None:
                    ledger.record(
                        ledger_id, success=False, http_status=429,
                        error_kind=_REQUEST_LIMIT_EXCEEDED,
                        retry_sequence=attempt - 1,
                    )
                raise TransportError(
                    _REQUEST_LIMIT_EXCEEDED,
                    f"{label} request limit exceeded",
                    category=_REQUEST_LIMIT_EXCEEDED,
                )
            wait_seconds = _rate_limit_wait(response) if attempt < max_attempts else None
            if wait_seconds is not None:
                # Honor a supported cooldown in full. An over-cap recognized
                # cooldown falls through to the existing terminal HTTP_429
                # outcome without another reservation or physical request.
                if ledger_id is not None:
                    ledger.record(
                        ledger_id, success=False, http_status=429,
                        error_kind="HTTP_429", retry_sequence=attempt - 1,
                    )
                time.sleep(wait_seconds)
                continue
        elif attempt < max_attempts and 500 <= response.status_code < 600:
            if ledger_id is not None:
                ledger.record(
                    ledger_id, success=False, http_status=response.status_code,
                    error_kind=f"HTTP_{response.status_code}",
                    retry_sequence=attempt - 1,
                )
            time.sleep(1.0)
            continue
        if ledger_id is not None:
            ledger.record(
                ledger_id,
                success=False,
                http_status=response.status_code,
                error_kind=f"HTTP_{response.status_code}",
                retry_sequence=attempt - 1,
            )
        raise TransportError(
            f"HTTP_{response.status_code}",
            f"{label} returned a non-200 response",
            category=(_restricted_access_category(response) if response.status_code == 403
                      else rate_code if response.status_code == 429 else None),
        )
    raise TransportError("HTTP_RETRY_EXHAUSTED", f"{label} retries exhausted")


def _fixture_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, Mapping):
        if payload.get("fixtureId") is not None:
            return [dict(payload)]
        payload = payload.get("fixtures")
    if isinstance(payload, list):
        if any(not isinstance(row, Mapping) for row in payload):
            raise TransportError("PARSE", "oddspapi response contained malformed fixture rows")
        return [dict(row) for row in payload]
    raise TransportError("PARSE", "oddspapi response did not contain fixture rows")


def _clean_bookmakers(values: Sequence[str]) -> tuple[str, ...]:
    cleaned = tuple(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))
    if not cleaned:
        raise ValueError("OddsPapi bookmakers must be non-empty")
    return cleaned


def _iso_z(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _required_text(value: Any, reason: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(reason)
    return text


def _required_int(value: Any, reason: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(reason) from exc


def _parse_timestamp(value: Any, reason: str) -> datetime:
    raw = str(value or "").strip()
    if not raw:
        raise ValueError(reason)
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(reason) from exc
    if parsed.tzinfo is None:
        raise ValueError(reason)
    return parsed.astimezone(UTC)


__all__ = [
    "ODDSPAPI_BASE_URL",
    "ODDSPAPI_PLAN_BOOKMAKERS",
    "ODDSPAPI_SHARP_BOOKMAKER",
    "ODDSPAPI_TENNIS_SPORT_ID",
    "OddspapiTennisFixtureEnvelope",
    "fetch_oddspapi_tennis_fixtures",
    "fetch_oddspapi_tennis_odds_by_tournaments",
    "merge_oddspapi_fixture_odds",
    "parse_oddspapi_tennis_fixture",
]
