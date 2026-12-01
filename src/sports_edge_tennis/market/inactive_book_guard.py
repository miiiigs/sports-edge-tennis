"""Exact raw-lineage inactive flag check; no mutation of stored odds."""
from hashlib import sha256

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
        for stamp, flag, odds_id in observations:
            if flag is False or (last_explicit is not None and last_explicit[1] is False
                                and stamp <= last_explicit[0]):
                blocked.add(odds_id)
    return blocked
