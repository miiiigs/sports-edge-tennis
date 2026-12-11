from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Mapping, Sequence

import psycopg

from sports_edge_tennis.live.oddspapi import (
    ODDSPAPI_PLAN_BOOKMAKERS,
    parse_oddspapi_tennis_fixture,
)
from sports_edge_tennis.live.oddspapi_reconciliation import (
    OddspapiReconciliationError,
    reconcile_oddspapi_event,
)
from sports_edge_tennis.odds.providers.oddspapi_tennis import (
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


def ingest_oddspapi_tennis_odds(
    conn: psycopg.Connection,
    *,
    payload_rows: Sequence[Mapping[str, Any]],
    received_at: datetime,
    candidate_match_ids: tuple[int, ...],
    response_id: str | None = None,
    max_start_delta_minutes: int | None = None,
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
        if envelope.fixture_id in contested:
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
        except OddspapiReconciliationError:
            conflicts += 1
            continue
        if resolution.status == "UNMATCHED":
            unmatched += 1
            continue
        if resolution.status == "AMBIGUOUS":
            ambiguous += 1
            continue
        if resolution.status == "CONFLICT":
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
            book_received_at = received_at
            book_payload = payload
            if "_brazzy365_book_receipts" in payload:
                clocks = payload["_brazzy365_book_receipts"]
                books = payload.get("bookmakerOdds")
                if not isinstance(books, Mapping) or bookmaker not in books:
                    continue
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
                # An explicitly returned book can convey negative or unknown
                # state even without a normalized pair. Never invent a book
                # observation for an absent/unrequested book.
                books = observation.payload.get("bookmakerOdds")
                if not isinstance(books, dict) or bookmaker not in books:
                    continue
                book = dict(books[bookmaker])
                book.setdefault("_brazzy365_market_hold", "INCOMPLETE_OR_UNUSABLE_PAIR")
                observation = replace(observation, payload={
                    **observation.payload, "bookmakerOdds": {bookmaker: book},
                })
            result = ingest_provider_observation(conn, observation)
            normalized_quotes += (
                result.normalized_inserted + result.normalized_existing
            )
            unknown_bookmaker += result.unknown_bookmaker
            unknown_participant += result.unknown_participant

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
    )


__all__ = ["OddspapiOddsIngestOutcome", "ingest_oddspapi_tennis_odds"]
