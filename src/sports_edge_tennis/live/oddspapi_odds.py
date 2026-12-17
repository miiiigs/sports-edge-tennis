from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Mapping, Sequence

import psycopg

from sports_edge_tennis.live.oddspapi import (
    ODDSPAPI_PLAN_BOOKMAKERS,
    parse_oddspapi_tennis_fixture,
)
from sports_edge_tennis.live.oddspapi_identity_cache import OddspapiCachedIdentity
from sports_edge_tennis.odds.contracts import ProviderObservation
from sports_edge_tennis.odds.persistence import resolve_provider_event
from sports_edge_tennis.live.oddspapi_reconciliation import (
    OddspapiReconciliationError,
    reconcile_oddspapi_event,
)
from sports_edge_tennis.odds.providers.oddspapi_tennis import (
    ODDSPAPI_ADAPTER_VERSION,
    ODDSPAPI_PROVIDER_CODE,
    build_oddspapi_tennis_observation,
    new_oddspapi_response_id,
)
from sports_edge_tennis.odds.service import ingest_provider_observation


@dataclass(frozen=True)
class OddspapiOddsIngestOutcome:
    candidate_matches: int
    provider_events_seen: int
    exact_events: int
    existing_events: int
    unmatched_events: int
    ambiguous_events: int
    conflict_events: int
    normalized_quotes: int
    unknown_bookmaker_groups: int
    unknown_participant_groups: int
    warm_omission_holds: int = 0


@dataclass(frozen=True)
class _RequestScope:
    bookmaker: str
    tournament_ids: frozenset[int]
    received_at: datetime
    row_count: int


def _request_context(
    payload: Mapping[str, Any], received_at: datetime,
) -> tuple[frozenset[str] | None, tuple[_RequestScope, ...], int | None]:
    requested_raw = payload.get("_brazzy365_requested_bookmakers")
    requested_set = (
        frozenset(str(value).strip() for value in requested_raw if str(value).strip())
        if isinstance(requested_raw, (list, tuple, set)) else None
    )
    scopes: list[_RequestScope] = []
    raw_scopes = payload.get("_brazzy365_successful_requests")
    if isinstance(raw_scopes, (list, tuple)):
        for scope in raw_scopes:
            if not isinstance(scope, Mapping):
                continue
            try:
                scope_book = str(scope.get("bookmaker") or "").strip()
                scope_ids = frozenset(
                    int(value) for value in scope.get("tournament_ids") or ())
                scope_receipt = datetime.fromisoformat(str(scope.get("received_at")))
                if (not scope_book or not scope_ids or scope_receipt.tzinfo is None
                        or scope_receipt.utcoffset() is None
                        or scope_receipt > received_at):
                    continue
                row_count_raw = scope.get("row_count", 1)
                if type(row_count_raw) is not int or row_count_raw < 0:
                    continue
            except (TypeError, ValueError):
                continue
            entry = _RequestScope(scope_book, scope_ids, scope_receipt, row_count_raw)
            if entry not in scopes:
                scopes.append(entry)
    try:
        payload_tournament_id = int(payload.get("tournamentId"))
    except (TypeError, ValueError):
        payload_tournament_id = None
    return requested_set, tuple(scopes), payload_tournament_id


def _matching_scopes(
    payload: Mapping[str, Any],
    bookmaker: str,
    request_scopes: Sequence[_RequestScope],
    payload_tournament_id: int | None,
) -> list[_RequestScope]:
    del payload
    return [
        scope for scope in request_scopes
        if scope.bookmaker == bookmaker
        and (payload_tournament_id is None
             or payload_tournament_id in scope.tournament_ids)
    ]


def _book_receipt_at(
    payload: Mapping[str, Any],
    bookmaker: str,
    received_at: datetime,
    request_scopes: Sequence[_RequestScope],
    payload_tournament_id: int | None,
    *,
    require_returned_rows: bool = False,
) -> datetime | None:
    if "_brazzy365_book_receipts" in payload:
        clocks = payload["_brazzy365_book_receipts"]
        try:
            if not isinstance(clocks, Mapping):
                raise ValueError("missing receipt mapping")
            receipt = datetime.fromisoformat(str(clocks[bookmaker]))
            if (receipt.tzinfo is None or receipt.utcoffset() is None
                    or receipt > received_at):
                raise ValueError("receipt outside batch boundary")
            return receipt
        except (KeyError, TypeError, ValueError):
            return None
    scopes = _matching_scopes(payload, bookmaker, request_scopes, payload_tournament_id)
    if require_returned_rows:
        scopes = [scope for scope in scopes if scope.row_count > 0]
    if scopes:
        return max(scope.received_at for scope in scopes)
    if request_scopes:
        # The book request did not successfully cover this tournament.
        return None
    return received_at


@dataclass(frozen=True)
class WarmFixtureOmission:
    match_id: int
    fixture_id: str
    tournament_id: int
    bookmaker: str
    received_at: datetime
    scope_tournament_ids: tuple[int, ...]
    scope_row_count: int


def warm_fixture_omission_holds(
    *,
    warm: Mapping[int, OddspapiCachedIdentity],
    merged_rows: Sequence[Mapping[str, Any]],
    request_metadata: Mapping[str, Any],
    received_at: datetime,
) -> tuple[WarmFixtureOmission, ...]:
    """Derive raw-only holds for trusted fixtures missing from every board.

    Use only successful nonempty request scopes, just as discovery omissions
    do. Failed, empty, deferred and unrequested scopes stay unknown. Never
    construct a provider fixture, participants, market, price or generation.
    """
    requested, scopes, _ = _request_context({
        "_brazzy365_requested_bookmakers": request_metadata.get("requested_bookmakers"),
        "_brazzy365_successful_requests": request_metadata.get("successful_requests"),
    }, received_at)
    if not requested or not scopes:
        return ()
    represented = {str(row.get("fixtureId") or "").strip() for row in merged_rows}
    result = []
    for match_id, cached in sorted(warm.items()):
        fixture_id = cached.oddspapi_event_id
        if (cached.resolution_status != "EXACT" or not fixture_id
                or cached.canonical_match_id != match_id or fixture_id in represented):
            continue
        for book in ODDSPAPI_PLAN_BOOKMAKERS:
            if book not in requested:
                continue
            matched = [scope for scope in scopes
                       if scope.bookmaker == book and scope.row_count > 0
                       and cached.oddspapi_tournament_id in scope.tournament_ids]
            if matched:
                latest = max(matched, key=lambda scope: (
                    scope.received_at, tuple(sorted(scope.tournament_ids)), scope.row_count))
                result.append(WarmFixtureOmission(
                    match_id, fixture_id, cached.oddspapi_tournament_id, book,
                    latest.received_at, tuple(sorted(latest.tournament_ids)), latest.row_count))
    return tuple(result)


def _ingest_warm_omission_holds(
    conn: psycopg.Connection,
    *,
    holds: Sequence[WarmFixtureOmission],
    candidate_match_ids: tuple[int, ...],
    received_at: datetime,
    response_id: str,
    represented_fixture_ids: set[str],
) -> int:
    persisted = 0
    seen = set()
    for hold in holds:
        if (hold.match_id not in candidate_match_ids or not hold.fixture_id
                or hold.fixture_id in represented_fixture_ids
                or hold.bookmaker not in ODDSPAPI_PLAN_BOOKMAKERS
                or hold.received_at.tzinfo is None
                or hold.received_at.utcoffset() is None
                or hold.received_at > received_at
                or hold.tournament_id not in hold.scope_tournament_ids
                or type(hold.scope_row_count) is not int or hold.scope_row_count <= 0):
            continue
        # A cache entry is not authority to create or change a mapping. Recheck
        # the canonical link before recording exact event/book negative evidence.
        status, match_id = resolve_provider_event(
            conn, provider_code=ODDSPAPI_PROVIDER_CODE, provider_event_id=hold.fixture_id)
        feed = (hold.fixture_id, hold.bookmaker)
        if status != "RESOLVED" or match_id != hold.match_id or feed in seen:
            continue
        seen.add(feed)
        key = f"{response_id}:BOOK:{hold.bookmaker}:EVENT:{hold.fixture_id}:WARM_OMISSION"
        observation = ProviderObservation(
            provider_code=ODDSPAPI_PROVIDER_CODE,
            provider_event_id=hold.fixture_id,
            provider_observation_key=key,
            provider_response_id=response_id,
            received_at=hold.received_at,
            adapter_version=ODDSPAPI_ADAPTER_VERSION,
            markets=(),
            payload={
                "fixtureId": hold.fixture_id,
                "tournamentId": hold.tournament_id,
                "_brazzy365_evidence_origin": "LOCAL_WARM_CACHE_REQUEST_SCOPE_OMISSION",
                "_brazzy365_successful_request": {
                    "bookmaker": hold.bookmaker,
                    "tournament_ids": list(hold.scope_tournament_ids),
                    "received_at": hold.received_at.isoformat(),
                    "row_count": hold.scope_row_count,
                },
                "bookmakerOdds": {hold.bookmaker: {
                    "_brazzy365_market_hold": "REQUESTED_BOOK_ABSENT",
                }},
            },
        )
        ingest_provider_observation(conn, observation)
        persisted += 1
    return persisted


def _persist_event_negative_evidence(
    conn: psycopg.Connection,
    payload: Mapping[str, Any],
    *,
    received_at: datetime,
    response_id: str,
    reason: str,
    requested_set: frozenset[str] | None,
    request_scopes: Sequence[_RequestScope],
    payload_tournament_id: int | None,
) -> int:
    """Persist exact event/book negative evidence after reconciliation failure.

    Scope is one exact provider event and one represented/requested book. No
    normalized market row is emitted. Receipt clocks use the per-book receipt
    or successful request scope when available; otherwise the batch boundary is
    retained only as already-unproven fallback evidence.
    """
    raw_books = payload.get("bookmakerOdds")
    if isinstance(raw_books, Mapping):
        candidates = [str(slug) for slug in raw_books]
    elif requested_set is not None:
        candidates = [bookmaker for bookmaker in ODDSPAPI_PLAN_BOOKMAKERS
                      if bookmaker in requested_set]
    else:
        candidates = []
    persisted = 0
    for bookmaker in candidates:
        receipt = _book_receipt_at(
            payload, bookmaker, received_at, request_scopes, payload_tournament_id)
        if receipt is None:
            receipt = received_at
        raw_value = (raw_books.get(bookmaker)
                     if isinstance(raw_books, Mapping) else None)
        hold = {"_brazzy365_market_hold": reason}
        if raw_value is not None:
            hold["_brazzy365_conflicting_book_payloads"] = [raw_value]
        book_payload = {
            **payload,
            "bookmakerOdds": {bookmaker: hold},
        }
        try:
            observation = build_oddspapi_tennis_observation(
                event_payload=book_payload,
                received_at=receipt,
                response_id=f"{response_id}:BOOK:{bookmaker}:NEGATIVE",
                allowed_bookmakers=(bookmaker,),
            )
            observation = replace(observation, payload={
                **observation.payload,
                "bookmakerOdds": {bookmaker: hold},
            })
            ingest_provider_observation(conn, observation)
            persisted += 1
        except Exception:
            # Negative evidence persistence must not convert an underlying
            # conflict into a positive quote; caller still counts the conflict.
            continue
    return persisted


def ingest_oddspapi_tennis_odds(
    conn: psycopg.Connection,
    *,
    payload_rows: Sequence[Mapping[str, Any]],
    received_at: datetime,
    candidate_match_ids: tuple[int, ...],
    response_id: str | None = None,
    max_start_delta_minutes: int | None = None,
    warm_omission_holds: Sequence[WarmFixtureOmission] = (),
) -> OddspapiOddsIngestOutcome:
    if received_at.tzinfo is None:
        raise ValueError("received_at must be timezone-aware")
    response_id = response_id or new_oddspapi_response_id(received_at=received_at)
    window: dict[str, int] = (
        {} if max_start_delta_minutes is None
        else {"max_start_delta_minutes": int(max_start_delta_minutes)}
    )

    exact = existing = unmatched = ambiguous = conflicts = 0
    normalized_quotes = unknown_bookmaker = unknown_participant = 0
    seen = 0
    seen_fixture_ids: set[str] = set()
    events: list[tuple[Mapping[str, Any], Any]] = []

    for payload in payload_rows:
        try:
            envelope = parse_oddspapi_tennis_fixture(payload)
        except ValueError:
            # A qualified board row without complete provider identity must fail
            # closed rather than abort the whole cycle; reconciliation never sees
            # it, so it can never be persisted.
            unmatched += 1
            continue
        if envelope.fixture_id in seen_fixture_ids:
            continue
        seen_fixture_ids.add(envelope.fixture_id)
        seen += 1
        events.append((payload, envelope))

    # Pass 1 (read-only): a canonical match claimed by two different fixtures in
    # this batch is linked to neither, independent of payload order.
    claims: dict[int, set[str]] = {}
    for _payload, envelope in events:
        preview = reconcile_oddspapi_event(
            conn,
            envelope=envelope,
            candidate_match_ids=candidate_match_ids,
            as_of=received_at,
            persist=False,
            **window,
        )
        if preview.status in ("EXACT", "EXISTING") and preview.match_id is not None:
            claims.setdefault(int(preview.match_id), set()).add(envelope.fixture_id)
    contested = {
        fixture_id
        for fixtures in claims.values()
        if len(fixtures) > 1
        for fixture_id in fixtures
    }

    for payload, envelope in events:
        requested_set, request_scopes, payload_tournament_id = _request_context(
            payload, received_at)
        if envelope.fixture_id in contested:
            _persist_event_negative_evidence(
                conn, payload, received_at=received_at, response_id=response_id,
                reason="EVENT_IDENTITY_CONFLICT", requested_set=requested_set,
                request_scopes=request_scopes,
                payload_tournament_id=payload_tournament_id,
            )
            conflicts += 1
            continue
        try:
            # The event mapping and participant bridge commit together or not at
            # all; an identity conflict on one event never aborts the cycle.
            with conn.transaction():
                resolution = reconcile_oddspapi_event(
                    conn,
                    envelope=envelope,
                    candidate_match_ids=candidate_match_ids,
                    as_of=received_at,
                    persist=True,
                    **window,
                )
        except OddspapiReconciliationError as exc:
            if "identity_conflict" in str(exc):
                reason = ("REJECTED_EXISTING_CANONICAL_MAPPING"
                          if "event_identity_conflict" in str(exc)
                          else "EVENT_IDENTITY_CONFLICT")
                _persist_event_negative_evidence(
                    conn, payload, received_at=received_at, response_id=response_id,
                    reason=reason, requested_set=requested_set,
                    request_scopes=request_scopes,
                    payload_tournament_id=payload_tournament_id,
                )
            conflicts += 1
            continue
        if resolution.status == "UNMATCHED":
            unmatched += 1
            continue
        if resolution.status == "AMBIGUOUS":
            ambiguous += 1
            continue
        if resolution.status == "CONFLICT":
            reason_text = str(resolution.reason or "")
            if reason_text in {
                "existing_mapping_outside_candidate_scope",
                "existing_mapping_evidence_conflict",
                "match_mapped_to_other_fixture",
                "multiple_betradar_matches",
                "betradar_mapping_outside_candidate_scope",
                "betradar_mapping_evidence_conflict",
            }:
                reason = ("REJECTED_EXISTING_CANONICAL_MAPPING"
                          if reason_text.startswith("existing_mapping")
                          else "EVENT_IDENTITY_CONFLICT")
                _persist_event_negative_evidence(
                    conn, payload, received_at=received_at, response_id=response_id,
                    reason=reason, requested_set=requested_set,
                    request_scopes=request_scopes,
                    payload_tournament_id=payload_tournament_id,
                )
            conflicts += 1
            continue
        if resolution.status == "EXACT":
            exact += 1
        elif resolution.status == "EXISTING":
            existing += 1
        else:
            raise OddspapiReconciliationError(
                f"unsupported OddsPapi reconciliation status {resolution.status!r}"
            )

        # Transport-tagged boards retain distinct local receipt clocks.
        # Untagged single-response/replay callers keep their legacy contract.
        # Reconciliation still uses the aggregate batch boundary; this is not
        # proof that identity or storage was available at the earlier receipt.
        for bookmaker in ODDSPAPI_PLAN_BOOKMAKERS:
            if requested_set is not None and bookmaker not in requested_set:
                continue
            book_received_at = received_at
            book_payload = payload
            raw_books = payload.get("bookmakerOdds")
            books = raw_books if isinstance(raw_books, Mapping) else {}
            malformed_container = (
                "bookmakerOdds" in payload
                and not isinstance(raw_books, Mapping)
                and requested_set is not None
                and bookmaker in requested_set
            )
            represented_malformed = (
                bookmaker in books
                and not isinstance(books[bookmaker], Mapping)
            )
            absent_requested = (
                bookmaker not in books and requested_set is not None
                and not malformed_container
            )
            if malformed_container:
                book_payload = {**payload, "bookmakerOdds": {bookmaker: {
                    "_brazzy365_market_hold": "MALFORMED_BOOKMAKER_PAYLOAD",
                    "_brazzy365_conflicting_book_payloads": [raw_books],
                }}}
            elif represented_malformed:
                book_payload = {**payload, "bookmakerOdds": {bookmaker: {
                    "_brazzy365_market_hold": "MALFORMED_BOOKMAKER_PAYLOAD",
                    "_brazzy365_conflicting_book_payloads": [books[bookmaker]],
                }}}
            elif absent_requested:
                matching = _matching_scopes(
                    payload, bookmaker, request_scopes, payload_tournament_id)
                returned = [scope for scope in matching if scope.row_count > 0]
                if request_scopes and not returned:
                    # No successful response returned fixture rows for this
                    # book/tournament, so absence is unknown, not invented.
                    continue
                if returned:
                    book_received_at = max(scope.received_at for scope in returned)
                book_payload = {**payload, "bookmakerOdds": {bookmaker: {
                    "_brazzy365_market_hold": "REQUESTED_BOOK_ABSENT",
                }}}
            elif "_brazzy365_book_receipts" in payload:
                if bookmaker not in books:
                    continue
                clocks = payload["_brazzy365_book_receipts"]
                try:
                    if not isinstance(clocks, Mapping):
                        raise ValueError("missing receipt mapping")
                    book_received_at = datetime.fromisoformat(clocks[bookmaker])
                    if (book_received_at.tzinfo is None or book_received_at.utcoffset() is None
                            or book_received_at > received_at):
                        raise ValueError("receipt outside batch boundary")
                except (KeyError, TypeError, ValueError):
                    # Preserve negative evidence at the batch boundary, never
                    # normalize a positive quote with an unproven clock.
                    book_received_at = received_at
                    book_payload = {**payload, "bookmakerOdds": {bookmaker: {
                        "_brazzy365_market_hold": "REQUEST_RECEIPT_UNPROVEN",
                        "_brazzy365_conflicting_book_payloads": [books[bookmaker]],
                    }}}
            observation = build_oddspapi_tennis_observation(
                event_payload=book_payload,
                received_at=book_received_at,
                response_id=f"{response_id}:BOOK:{bookmaker}",
                allowed_bookmakers=(bookmaker,),
            )
            if not observation.markets:
                # An explicitly returned or requested book can convey negative
                # or unknown state even without a normalized pair. Never invent
                # an observation for an unrequested book.
                books = observation.payload.get("bookmakerOdds")
                if not isinstance(books, dict) or bookmaker not in books:
                    continue
                raw_book = books[bookmaker]
                if isinstance(raw_book, Mapping):
                    book = dict(raw_book)
                    book.setdefault("_brazzy365_market_hold", "INCOMPLETE_OR_UNUSABLE_PAIR")
                else:
                    book = {
                        "_brazzy365_market_hold": "MALFORMED_BOOKMAKER_PAYLOAD",
                        "_brazzy365_conflicting_book_payloads": [raw_book],
                    }
                observation = replace(observation, payload={
                    **observation.payload, "bookmakerOdds": {bookmaker: book},
                })
            result = ingest_provider_observation(conn, observation)
            normalized_quotes += (
                result.normalized_inserted + result.normalized_existing
            )
            unknown_bookmaker += result.unknown_bookmaker
            unknown_participant += result.unknown_participant

    warm_hold_count = _ingest_warm_omission_holds(
        conn, holds=warm_omission_holds, candidate_match_ids=candidate_match_ids,
        received_at=received_at, response_id=response_id,
        represented_fixture_ids={str(row.get("fixtureId") or "").strip() for row in payload_rows},
    )
    return OddspapiOddsIngestOutcome(
        candidate_matches=len(candidate_match_ids),
        provider_events_seen=seen,
        exact_events=exact,
        existing_events=existing,
        unmatched_events=unmatched,
        ambiguous_events=ambiguous,
        conflict_events=conflicts,
        normalized_quotes=normalized_quotes,
        unknown_bookmaker_groups=unknown_bookmaker,
        unknown_participant_groups=unknown_participant,
        warm_omission_holds=warm_hold_count,
    )


__all__ = ["OddspapiOddsIngestOutcome", "WarmFixtureOmission",
           "ingest_oddspapi_tennis_odds", "warm_fixture_omission_holds"]
