"""Exact raw-lineage inactive flag check; no mutation of stored odds."""
from hashlib import sha256
from decimal import Decimal, InvalidOperation

from sports_edge_tennis.odds.normalizer import SNAPSHOT_ID_VERSION, stable_json


def exact_feed(payload, snapshot_id, event, observation_key, observed):
    books = payload.get("bookmakerOdds", {}) if isinstance(payload, dict) else {}
    if not isinstance(books, dict):
        return None
    found = []
    for slug, book in books.items():
        if not isinstance(book, dict):
            continue
        identity = {"provider_code": "ODDSPAPI", "provider_event_id": event,
                    "provider_bookmaker_key": slug,
                    "provider_market_key": f"{event}:{slug}:121",
                    "provider_observation_key": observation_key,
                    "market_type": "MATCH_WINNER", "observation_time": observed}
        digest = SNAPSHOT_ID_VERSION + ":" + sha256(stable_json(identity).encode()).hexdigest()
        if digest == snapshot_id:
            found.append(slug)
    return found[0] if len(found) == 1 else None


def inactive_snapshot_ids(rows):
    """Mark explicit inactive observations and earlier same-feed observations.

    Only use raw observations actually available in the supplied cutoff-bounded
    collection. An unknown flag is not proof of renewed activity. Preserve
    other providers and exact-feed identity; unknown lineage is not inferred.
    """
    by_feed = {}
    blocked = set()
    for snapshot_id, payload, event, key, observed, received, raw_id, odds_id in rows:
        slug = exact_feed(payload, snapshot_id, event, key, observed)
        if slug is None:
            continue
        flag = payload["bookmakerOdds"][slug].get("bookmakerIsActive")
        by_feed.setdefault((event, slug), []).append(((received, raw_id), flag, odds_id))
    for observations in by_feed.values():
        last_explicit = max((r for r in observations if type(r[1]) is bool),
                            key=lambda r: r[0], default=None)
        # Missing flags cannot reopen a feed once explicit inactivity is seen.
        # Preserve the current cutoff's inactive state even for later unknown
        # observations, and retain exclusions during older inactive intervals.
        state = None
        for stamp, flag, odds_id in sorted(observations, key=lambda r: r[0]):
            if type(flag) is bool:
                state = flag
            if state is False or (last_explicit is not None and last_explicit[1] is False):
                blocked.add(odds_id)
    return blocked


def _unavailable_book(book):
    """Fail closed on incomplete/unknown represented book state.

    A missing expected bookmaker in a response still needs independent request
    scope evidence; this helper does not invent a provider suspension for it.
    """
    if not isinstance(book, dict) or book.get("_brazzy365_market_hold"):
        return True
    if book.get("bookmakerIsActive") is not True or book.get("suspended") is True:
        return True
    markets = book.get("markets")
    market = markets.get("121") if isinstance(markets, dict) else None
    if not isinstance(market, dict) or market.get("marketActive") is not True:
        return True
    outcomes = market.get("outcomes")
    if not isinstance(outcomes, dict):
        return True
    for key in ("121", "122"):
        outcome = outcomes.get(key)
        players = outcome.get("players") if isinstance(outcome, dict) else None
        quote = players.get("0") if isinstance(players, dict) else None
        if not isinstance(quote, dict) or quote.get("active") is not True:
            return True
        try:
            price = Decimal(str(quote.get("price")))
        except (InvalidOperation, ValueError):
            return True
        if not price.is_finite() or price <= 1:
            return True
    return False


def raw_suspension_snapshot_ids(lineage, raw_rows):
    """Suppress cached quotes using cutoff-visible raw suspension evidence.

    Exact provider event and exact hashed bookmaker lineage are mandatory.
    A raw-only active response cannot reopen a prior cached quote. Receipt
    order is not verified provider generation order. Until a trustworthy
    generation contract is available, keep a visible withdrawal latched.
    """
    feeds = {}
    for snapshot, payload, event, key, observed, received, raw_id, odds_id in lineage:
        slug = exact_feed(payload, snapshot, event, key, observed)
        if slug is None:
            continue
        book = payload["bookmakerOdds"][slug]
        feeds.setdefault((event, slug), []).append(
            ((received, raw_id), odds_id, book))
    invalid = {}
    for payload, event, received, raw_id in raw_rows:
        books = payload.get("bookmakerOdds") if isinstance(payload, dict) else None
        if not isinstance(books, dict):
            continue
        for slug, book in books.items():
            feed = (event, slug)
            if feed in feeds and _unavailable_book(book):
                stamp = (received, raw_id)
                if feed not in invalid or stamp > invalid[feed]:
                    invalid[feed] = stamp
    blocked = set()
    for feed in invalid:
        # All inputs were bounded by the caller's observation cutoff. Do not
        # mistake a later HTTP receipt or database row ID for a new generation.
        # This is containment only: no automated reopening is authorized
        # without a separately verified generation and complete-pair contract.
        blocked.update(odds_id for _, odds_id, _ in feeds[feed])
    return blocked
