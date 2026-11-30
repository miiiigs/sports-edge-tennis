"""Research-only OddsPapi current-board audit; does not change V1/V2 evidence.

Last-change clocks are descriptive, not proof of continued refresh. Raw feed
identity is never inferred from the normalized canonical bookmaker name.
No claim of original-time qualification is made by this module.
"""
from datetime import datetime
from decimal import Decimal, InvalidOperation
from collections.abc import Mapping

TEST_FEEDS = frozenset({"pinnacle+30", "pinnacle+5", "demo"})

def classify_current_pair(book_slug, book, *, received_at):
    if received_at.utcoffset() is None:
        raise ValueError("aware receipt clock required")
    if not isinstance(book, Mapping):
        book = {}
    market = (book.get("markets") or {}).get("121") or {}
    result = {"feed":book_slug, "standard_benchmark_eligible":False,
              "original_time_qualified":False, "receipt":received_at.isoformat(),
              "feed_status":"TEST_FEED_PENDING_PROVIDER_CONFIRMATION" if book_slug in TEST_FEEDS else "EXACT_SLUG_NOT_INDEPENDENTLY_CERTIFIED",
              "flags_verified":False, "change_age_seconds":None, "change_span_seconds":None}
    flags = (book.get("bookmakerIsActive"), book.get("suspended"), market.get("marketActive"))
    legs = [(market.get("outcomes") or {}).get(i,{}).get("players",{}).get("0",{}) for i in ("121","122")]
    statuses = flags + tuple(leg.get("active") for leg in legs)
    if any(type(value) is not bool for value in statuses):
        result["status"]="COLLECTION_OR_AVAILABILITY_UNVERIFIED"
        return result
    if flags!=(True,False,True) or any(leg["active"] is not True for leg in legs):
        result["status"]="INACTIVE_OR_SUSPENDED"
        return result
    result["flags_verified"]=True
    try:
        prices=[Decimal(str(leg.get("price"))) for leg in legs]
        if any(not p.is_finite() or p<=1 for p in prices):
            raise ValueError
    except (InvalidOperation, ValueError):
        result["status"]="INVALID_PRICE"
        return result
    try:
        clocks=[datetime.fromisoformat(leg["changedAt"].replace("Z","+00:00")) for leg in legs]
        if any(c.utcoffset() is None or c>received_at for c in clocks):
            raise ValueError
        result["change_age_seconds"]=(received_at-min(clocks)).total_seconds()
        result["change_span_seconds"]=(max(clocks)-min(clocks)).total_seconds()
    except (KeyError, TypeError, AttributeError, ValueError):
        result["status"]="ACTIVE_PAIR_CHANGE_CLOCK_UNVERIFIED"
        return result
    result["status"]="ACTIVE_PAIR_REPORTED_AT_RECEIPT"
    return result
