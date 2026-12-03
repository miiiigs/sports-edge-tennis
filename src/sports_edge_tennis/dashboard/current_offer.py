"""Conservative read-only current-offer check for a genuinely issued BET.

The issued decision, original player orientation and publication timestamp stay
immutable. Unverified, stale, changed, or suspended offers are not actionable.
This module does not issue decisions or request fresh provider data.
"""
from __future__ import annotations

from decimal import Decimal

from sports_edge_tennis.market.inactive_book_guard import exact_feed
from sports_edge_tennis.market.persistence import load_match_winner_odds
from sports_edge_tennis.market.policy import is_fresh
from sports_edge_tennis.publication_control import load_publication_control_state
from sports_edge_tennis.odds.providers.oddspapi_tennis import extract_oddspapi_match_winner_prices


def current_offer_available(conn, decision, *, now):
    if (decision.decision_status != "BET" or decision.published_at is None
            or decision.published_at > now or decision.decision_id is None
            or decision.selected_side not in (1, 2)
            or decision.market_decimal_price is None
            or not decision.issued_player or not decision.issued_opponent
            or not decision.price_source_system or not decision.price_bookmaker_code):
        return False
    if not load_publication_control_state(conn).enabled:
        return False
    # Only the exact published decision and linked offered observation can
    # establish provider event identity. Reject ambiguous or absent lineage.
    rows = conn.execute(
        """
        SELECT o.source_snapshot_id, r.payload_json, r.provider_event_id,
               r.provider_observation_key, r.observation_time,
               mp.odds_max_staleness_minutes, old.player_1_id, old.player_2_id,
               cur.player_1_id, cur.player_2_id, cur.match_start_at, cur.match_status::text
        FROM decisions d
        JOIN decision_odds_snapshots l ON l.decision_id=d.decision_id
            AND l.snapshot_role='OFFERED_SELECTION'
        JOIN odds_snapshots o ON o.odds_snapshot_id=l.odds_snapshot_id
        JOIN raw_odds_observations r ON r.raw_odds_observation_id=o.raw_odds_observation_id
        JOIN market_policy_versions mp ON mp.market_policy_version_id=d.market_policy_version_id
        JOIN LATERAL (
          SELECT player_1_id,player_2_id FROM match_versions
          WHERE match_id=d.match_id AND as_of<=d.as_of AND source_observed_at<=d.as_of
            AND ingested_at<=d.as_of AND created_at<=d.as_of
          ORDER BY as_of DESC,source_observed_at DESC,match_version_id DESC LIMIT 1
        ) old ON TRUE
        JOIN LATERAL (
          SELECT player_1_id,player_2_id,match_start_at,match_status FROM match_versions
          WHERE match_id=d.match_id AND as_of<=%s AND source_observed_at<=%s
            AND ingested_at<=%s AND created_at<=%s
          ORDER BY as_of DESC,source_observed_at DESC,match_version_id DESC LIMIT 1
        ) cur ON TRUE
        WHERE d.decision_id=%s AND d.match_id=%s AND d.prediction_run_id=%s
          AND d.decision_status='BET' AND d.published_at IS NOT NULL
          AND r.provider_code='ODDSPAPI' AND o.match_id=d.match_id
          AND o.selection_type=d.selection_type AND o.source_system=d.price_source_system
          AND o.bookmaker_code=d.price_bookmaker_code
          AND o.decimal_price=d.market_decimal_price
        """,
        (now,now,now,now,decision.decision_id,decision.match_id,decision.prediction_run_id),
    ).fetchall()
    if len(rows) != 1:
        return False
    snapshot,payload,event,key,observed,ttl,old1,old2,cur1,cur2,start,status = rows[0]
    if (old1,old2)!=(cur1,cur2) or start is None or start<=now or status!="SCHEDULED":
        return False
    slug=exact_feed(payload,snapshot,event,key,observed)
    if slug is None:
        return False
    # Newest receipt for this exact bookmaker, not another book on the event.
    raw=conn.execute(
        """
        SELECT payload_json, received_at, raw_odds_observation_id,
               provider_observation_key, observation_time
        FROM raw_odds_observations
        WHERE provider_code='ODDSPAPI' AND provider_event_id=%s
          AND received_at<=%s AND observation_time<=%s AND created_at<=%s
          AND jsonb_exists(payload_json->'bookmakerOdds', %s)
        ORDER BY received_at DESC, raw_odds_observation_id DESC LIMIT 1
        """,(event,now,now,now,slug)).fetchone()
    if raw is None:
        return False
    newest,receipt,raw_id,new_key,new_observed=raw
    if not isinstance(newest,dict) or not is_fresh(receipt,now,ttl):
        return False
    if any(str(newest.get(k))!=str(payload.get(k)) or newest.get(k) is None
           for k in ("participant1Id","participant2Id")):
        return False
    books=newest.get("bookmakerOdds")
    book=books.get(slug) if isinstance(books,dict) else None
    if not isinstance(book,dict) or book.get("bookmakerIsActive") is not True:
        return False
    markets=book.get('markets')
    market=markets.get('121') if isinstance(markets,dict) else None
    if not isinstance(market,dict) or market.get('marketActive') is not True:
        return False
    prices=extract_oddspapi_match_winner_prices(newest,bookmaker=slug)
    if prices is None:
        return False
    # The exact normalized side is authoritative; provider participant order
    # may differ from canonical order. Require both raw prices to be valid,
    # and a matching latest normalized observation linked to this receipt.
    side="PLAYER_1" if decision.selected_side==1 else "PLAYER_2"
    quotes=[q for q in load_match_winner_odds(conn,match_id=decision.match_id,
                decision_as_of=now) if q.source_system==decision.price_source_system
                and q.bookmaker_code==decision.price_bookmaker_code and q.selection_type==side]
    if not quotes:
        return False
    latest=max(quotes,key=lambda q:(q.source_observed_at,q.as_of,q.odds_snapshot_id))
    if (latest.market_status!="OPEN" or latest.decimal_price!=decision.market_decimal_price
            or latest.decimal_price not in prices or not is_fresh(latest.source_observed_at,now,ttl)):
        return False
    if exact_feed(newest,latest.source_snapshot_id,event,new_key,new_observed)!=slug:
        return False
    link=conn.execute(
        """SELECT 1 FROM odds_snapshots
           WHERE odds_snapshot_id=%s AND raw_odds_observation_id=%s
             AND ingested_at<=%s AND created_at<=%s""",
        (latest.odds_snapshot_id,raw_id,now,now)).fetchone()
    return link is not None
