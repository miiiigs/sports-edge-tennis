"""Two-sided offer recovery and pre-publication re-validation.

The live odds pipeline stores one row per *selection*. A decision, however, needs
a compatible **two-sided offer**: the same book, the same market, the same
observation, both sides present, market open, not crossed, and fresh enough at
the clock that consumes it.

This module evaluates that question against already-persisted observations, so it
can be used for three things the single-selection lookup cannot:

1. **admissibility at a decision clock** - was a complete, open, fresh pair
   durably visible when the decision was taken?
2. **delayed-receipt recovery** - a pair whose provider clock precedes a decision
   but whose local receipt landed afterwards. It is recoverable research evidence
   and is explicitly *not* original-time evidence.
3. **pre-publication re-validation** - the pair may have aged, expired, been
   suspended or been superseded between decision and publication. Publication must
   re-run the gate at its own clock rather than trusting the decision-time read.

It never invents a price, never pairs across books or observations, never
resurrects a suspended quote and never treats a delayed receipt as if it had been
visible. Pure functions over a value type; the database loader is separate.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sports_edge_tennis.market.policy import is_fresh

PLAYER_SIDES = ("PLAYER_1", "PLAYER_2")

ADMISSIBLE = "ADMISSIBLE"
MISSING_PAIR = "MISSING_PAIR"
INCOMPLETE_PAIR = "INCOMPLETE_PAIR"
MARKET_SUSPENDED = "MARKET_SUSPENDED"
CROSSED_MARKET = "CROSSED_MARKET"
STALE_MARKET = "STALE_MARKET"
INVALID_PRICE = "INVALID_PRICE"
EXPIRED = "EXPIRED"
DELAYED_RECEIPT_ONLY = "DELAYED_RECEIPT_ONLY"
NO_ADMISSIBLE_OFFER = "NO_ADMISSIBLE_OFFER"
PUBLICATION_ALLOWED = "PUBLICATION_ALLOWED"


class OfferLifecycleError(ValueError):
    """A quote or offer violates an invariant."""


def _aware(value: datetime, name: str) -> datetime:
    if value is None or value.tzinfo is None:
        raise OfferLifecycleError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class OfferQuote:
    """One side of one book's market at one observation."""

    odds_snapshot_id: int
    match_id: int
    source_system: str
    bookmaker_code: str
    market_type: str
    selection_type: str
    decimal_price: Decimal
    market_status: str
    source_observed_at: datetime
    as_of: datetime
    source_snapshot_id: str | None = None

    def __post_init__(self) -> None:
        if self.selection_type not in PLAYER_SIDES:
            raise OfferLifecycleError(f"unsupported selection_type {self.selection_type!r}")
        if not isinstance(self.decimal_price, Decimal):
            raise OfferLifecycleError("decimal_price must be Decimal")
        if not self.source_system.strip() or not self.bookmaker_code.strip():
            raise OfferLifecycleError("source_system and bookmaker_code are required")
        _aware(self.source_observed_at, "source_observed_at")
        _aware(self.as_of, "as_of")
        if self.as_of < self.source_observed_at:
            raise OfferLifecycleError("as_of cannot precede source_observed_at")

    @property
    def observation_key(self) -> tuple:
        """Group quotes that claim to be the same observation of the same market."""
        local = self.source_snapshot_id or (
            self.source_observed_at.isoformat(), self.as_of.isoformat())
        return (self.match_id, self.source_system, self.bookmaker_code,
                self.market_type, local)


@dataclass(frozen=True)
class OfferPair:
    match_id: int
    source_system: str
    bookmaker_code: str
    market_type: str
    player_1: OfferQuote
    player_2: OfferQuote
    booksum: Decimal

    @property
    def offered_at(self) -> datetime:
        return max(self.player_1.source_observed_at, self.player_2.source_observed_at)

    @property
    def durable_at(self) -> datetime:
        return max(self.player_1.as_of, self.player_2.as_of)

    @property
    def is_open(self) -> bool:
        return self.player_1.market_status == "OPEN" and self.player_2.market_status == "OPEN"

    @property
    def source_snapshot_id(self) -> str | None:
        return self.player_1.source_snapshot_id or self.player_2.source_snapshot_id

    def price(self, selected_side: int) -> Decimal:
        return self.player_1.decimal_price if selected_side == 1 else self.player_2.decimal_price


@dataclass(frozen=True)
class OfferSelection:
    status: str
    reason: str
    selected_side: int
    pair: OfferPair | None = None
    decimal_price: Decimal | None = None
    evaluated_at: datetime | None = None

    @property
    def admissible(self) -> bool:
        return self.status == ADMISSIBLE


@dataclass(frozen=True)
class PublicationGate:
    allowed: bool
    reason: str
    publication_at: datetime
    checked_at: datetime
    age_seconds: float | None = None


def _validate_prices(pair_quotes) -> str | None:
    for quote in pair_quotes:
        if quote.decimal_price <= Decimal("1"):
            return INVALID_PRICE
    return None


def _build_pair(first: OfferQuote, second: OfferQuote) -> OfferPair:
    ordered = sorted((first, second), key=lambda q: q.selection_type)
    player_1, player_2 = ordered
    booksum = (Decimal("1") / player_1.decimal_price) + (Decimal("1") / player_2.decimal_price)
    return OfferPair(
        match_id=player_1.match_id,
        source_system=player_1.source_system,
        bookmaker_code=player_1.bookmaker_code,
        market_type=player_1.market_type,
        player_1=player_1,
        player_2=player_2,
        booksum=booksum,
    )


def _group(quotes) -> dict[tuple, dict[str, OfferQuote]]:
    grouped: dict[tuple, dict[str, OfferQuote]] = {}
    for quote in quotes:
        grouped.setdefault(quote.observation_key, {})[quote.selection_type] = quote
    return grouped


def _latest_visible_observation(quotes, as_of: datetime) -> dict[tuple, tuple]:
    """Latest observation per (match, source, book, market) durably visible at as_of."""
    latest: dict[tuple, tuple] = {}
    for quote in quotes:
        if quote.source_observed_at > as_of or quote.as_of > as_of:
            continue
        book_key = (quote.match_id, quote.source_system, quote.bookmaker_code, quote.market_type)
        rank = (quote.source_observed_at, quote.as_of, quote.source_snapshot_id or "")
        current = latest.get(book_key)
        if current is None or rank > current[0]:
            latest[book_key] = (rank, quote.observation_key)
    return latest


def select_offer(
    quotes,
    *,
    match_id: int,
    selected_side: int,
    decision_as_of: datetime,
    max_staleness_minutes: int,
) -> OfferSelection:
    """Resolve the best admissible two-sided offer for ``selected_side``.

    Only observations that were both provider-visible and durably stored at
    ``decision_as_of`` participate. The latest observation per book wins even if
    it is unusable: a suspended or incomplete latest observation must not fall
    back to an older, more convenient one.
    """
    if selected_side not in (1, 2):
        raise OfferLifecycleError("selected_side must be 1 or 2")
    decision_as_of = _aware(decision_as_of, "decision_as_of")
    scoped = [quote for quote in quotes if quote.match_id == match_id]
    grouped = _group(scoped)
    latest = _latest_visible_observation(scoped, decision_as_of)
    if not latest:
        return OfferSelection(MISSING_PAIR, "NO_VISIBLE_OFFER", selected_side,
                              evaluated_at=decision_as_of)

    rejections: list[str] = []
    candidates: list[OfferPair] = []
    for _, observation_key in latest.values():
        sides = grouped[observation_key]
        present = [sides.get(side) for side in PLAYER_SIDES]
        if any(quote is None for quote in present):
            rejections.append(INCOMPLETE_PAIR)
            continue
        first, second = present
        invalid = _validate_prices((first, second))
        if invalid is not None:
            rejections.append(invalid)
            continue
        pair = _build_pair(first, second)
        if not pair.is_open:
            rejections.append(MARKET_SUSPENDED)
            continue
        if pair.booksum < Decimal("1"):
            rejections.append(CROSSED_MARKET)
            continue
        if not is_fresh(pair.offered_at, decision_as_of, max_staleness_minutes):
            rejections.append(STALE_MARKET)
            continue
        candidates.append(pair)

    if not candidates:
        reason = rejections[0] if rejections else MISSING_PAIR
        return OfferSelection(reason, reason, selected_side, evaluated_at=decision_as_of)

    best = max(candidates, key=lambda p: (p.price(selected_side), p.offered_at))
    return OfferSelection(
        ADMISSIBLE, ADMISSIBLE, selected_side, pair=best,
        decimal_price=best.price(selected_side), evaluated_at=decision_as_of,
    )


def delayed_receipt_candidates(
    quotes,
    *,
    match_id: int,
    decision_as_of: datetime,
    max_staleness_minutes: int,
) -> tuple[OfferPair, ...]:
    """Complete pairs that emitted before the decision but were stored after it.

    These are the only offers a late poll can legitimately recover: the provider
    clock predates the decision, so the quote itself is not hindsight. They remain
    ineligible as original-time evidence because they were not durably visible to
    the decision, and they are reported as such rather than silently promoted.
    """
    decision_as_of = _aware(decision_as_of, "decision_as_of")
    recovered: list[OfferPair] = []
    scoped = [quote for quote in quotes if quote.match_id == match_id]
    for sides in _group(scoped).values():
        present = [sides.get(side) for side in PLAYER_SIDES]
        if any(quote is None for quote in present):
            continue
        first, second = present
        if _validate_prices((first, second)) is not None:
            continue
        pair = _build_pair(first, second)
        if not pair.is_open or pair.booksum < Decimal("1"):
            continue
        if pair.durable_at <= decision_as_of:
            continue
        if pair.offered_at > decision_as_of:
            continue
        if not is_fresh(pair.offered_at, decision_as_of, max_staleness_minutes):
            continue
        recovered.append(pair)
    return tuple(sorted(recovered, key=lambda p: (p.offered_at, p.bookmaker_code)))


def prepublication_gate(
    selection: OfferSelection,
    *,
    publication_at: datetime,
    max_staleness_minutes: int,
    latest_market_status: str = "OPEN",
    expires_at: datetime | None = None,
    checked_at: datetime | None = None,
) -> PublicationGate:
    """Re-validate the chosen offer at the publication clock.

    ``latest_market_status`` is the most recent known state for the same book and
    market, including observations received after the decision. A suspension
    discovered between decision and publication blocks the publication; the gate
    fails closed rather than trusting the decision-time read.
    """
    publication_at = _aware(publication_at, "publication_at")
    checked_at = _aware(checked_at or publication_at, "checked_at")
    if not selection.admissible or selection.pair is None:
        return PublicationGate(False, selection.reason, publication_at, checked_at)
    pair = selection.pair
    if latest_market_status != "OPEN":
        return PublicationGate(False, MARKET_SUSPENDED, publication_at, checked_at)
    if expires_at is not None and checked_at >= _aware(expires_at, "expires_at"):
        return PublicationGate(False, EXPIRED, publication_at, checked_at)
    if publication_at < pair.offered_at:
        raise OfferLifecycleError("publication cannot precede the quote it publishes")
    if not is_fresh(pair.offered_at, checked_at, max_staleness_minutes):
        return PublicationGate(False, STALE_MARKET, publication_at, checked_at,
                               (checked_at - pair.offered_at).total_seconds())
    return PublicationGate(
        True, PUBLICATION_ALLOWED, publication_at, checked_at,
        (checked_at - pair.offered_at).total_seconds(),
    )


def load_match_quotes(conn, match_id: int, *, market_type: str = "MATCH_WINNER") -> tuple[OfferQuote, ...]:
    """Read persisted selections as quotes. Read-only; no write path here."""
    rows = conn.execute(
        """SELECT odds_snapshot_id, match_id, source_system, bookmaker_code, market_type,
                  selection_type, decimal_price, market_status, source_observed_at, as_of,
                  source_snapshot_id
           FROM odds_snapshots
           WHERE match_id = %s AND market_type = %s
           ORDER BY source_observed_at, as_of, odds_snapshot_id""",
        (match_id, market_type),
    ).fetchall()
    return tuple(OfferQuote(
        odds_snapshot_id=row[0], match_id=row[1], source_system=row[2],
        bookmaker_code=row[3], market_type=row[4], selection_type=row[5],
        decimal_price=row[6], market_status=row[7],
        source_observed_at=row[8], as_of=row[9], source_snapshot_id=row[10],
    ) for row in rows)


__all__ = [
    "ADMISSIBLE", "CROSSED_MARKET", "DELAYED_RECEIPT_ONLY", "EXPIRED",
    "INCOMPLETE_PAIR", "INVALID_PRICE", "MARKET_SUSPENDED", "MISSING_PAIR",
    "NO_ADMISSIBLE_OFFER", "PUBLICATION_ALLOWED", "STALE_MARKET",
    "OfferLifecycleError", "OfferPair", "OfferQuote", "OfferSelection",
    "PublicationGate", "delayed_receipt_candidates", "load_match_quotes",
    "prepublication_gate", "select_offer",
]
