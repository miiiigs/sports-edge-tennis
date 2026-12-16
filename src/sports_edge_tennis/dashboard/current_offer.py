"""Conservative read-only current-offer check for a genuinely issued BET.

The issued decision, original player orientation and publication timestamp stay
immutable. Unverified, stale, changed, or suspended offers are not actionable.
This module does not issue decisions or request fresh provider data.
"""
from __future__ import annotations

from datetime import timedelta

from sports_edge_tennis.publication import PublicationError, validate_reference_at_publication

from sports_edge_tennis.market.inactive_book_guard import exact_feed
from sports_edge_tennis.market.persistence import load_match_winner_odds
from sports_edge_tennis.market.policy import is_fresh
from sports_edge_tennis.publication_control import load_publication_control_state
from sports_edge_tennis.odds.providers.oddspapi_tennis import extract_oddspapi_match_winner_prices


def current_offer_deadline(conn, decision, *, now, pending_review_fence=None):
    if (decision.decision_status != "BET" or decision.published_at is None
            or decision.published_at > now or decision.decision_id is None
            or decision.selected_side not in (1, 2)
            or decision.market_decimal_price is None
            or not decision.issued_player or not decision.issued_opponent
            or not decision.price_source_system or not decision.price_bookmaker_code):
        return None
    from sports_edge_tennis.data.fixture_identity_hold import (
        load_fixture_identity_holds, log_fixture_identity_holds,
    )
    holds = load_fixture_identity_holds(conn, match_ids=(decision.match_id,), as_of=now)
    if holds:
        log_fixture_identity_holds(holds, boundary="CURRENT_OFFER")
        return None
    if not load_publication_control_state(conn).enabled:
        return None
    reference_rows = conn.execute(
        """SELECT l.snapshot_role::text, o.odds_snapshot_id, o.source_system,
                  o.bookmaker_code, o.selection_type::text, o.source_snapshot_id
           FROM decision_odds_snapshots l JOIN odds_snapshots o
             ON o.odds_snapshot_id=l.odds_snapshot_id
           WHERE l.decision_id=%s AND o.match_id=%s
             AND l.snapshot_role IN ('REFERENCE_PLAYER_1','REFERENCE_PLAYER_2')
             AND o.created_at<=%s AND o.ingested_at<=%s""",
        (decision.decision_id,decision.match_id,now,now),
    ).fetchall()
    # Explicit review dependency; acquire the same scope locks as the writer
    # before consulting current price evidence. Caller holds the transaction
    # through serialization; this alone cannot protect an in-flight response.
    if pending_review_fence is not None:
        by_role = {r[0]: r for r in reference_rows}
        if len(reference_rows) != 2 or set(by_role) != {"REFERENCE_PLAYER_1", "REFERENCE_PLAYER_2"}:
            return None
        a, b = by_role["REFERENCE_PLAYER_1"], by_role["REFERENCE_PLAYER_2"]
        if a[2:4] != b[2:4] or a[5] != b[5] or (a[4], b[4]) != ("PLAYER_1", "PLAYER_2"):
            return None
        if not pending_review_fence(conn, decision_id=decision.decision_id, cutoff=now, match_id=decision.match_id,
                offered_identity=(decision.price_source_system, decision.price_bookmaker_code),
                reference_identity=(a[2], a[3])):
            return None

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
          SELECT player_1_id,player_2_id,match_start_at,match_status,
                 tour_scope,competition_tier,surface,round_code,best_of_sets,qualifying_flag,
                 as_of,source_observed_at,match_version_id FROM match_versions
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
          AND old.match_status='SCHEDULED'
          AND old.match_start_at=cur.match_start_at
          -- A later material fixture revision invalidates the issued binding,
          -- even when a subsequent revision restores the original schedule.
          AND NOT EXISTS (
            SELECT 1 FROM match_versions v
            WHERE v.match_id=d.match_id
              AND ((v.as_of,v.source_observed_at,v.match_version_id) >
                   (old.as_of,old.source_observed_at,old.match_version_id)
                   OR v.ingested_at>d.as_of OR v.created_at>d.as_of)
              AND v.as_of<=%s AND v.source_observed_at<=%s
              AND v.ingested_at<=%s AND v.created_at<=%s
              AND (v.player_1_id,v.player_2_id,v.match_start_at,v.match_status,
                   v.tour_scope,v.competition_tier,v.surface,v.round_code,v.best_of_sets,v.qualifying_flag)
                  IS DISTINCT FROM
                  (old.player_1_id,old.player_2_id,old.match_start_at,old.match_status,
                   old.tour_scope,old.competition_tier,old.surface,old.round_code,old.best_of_sets,old.qualifying_flag)
          )
        """,
        (now,now,now,now,decision.decision_id,decision.match_id,decision.prediction_run_id,
         now,now,now,now),
    ).fetchall()
    if len(rows) != 1:
        return None
    snapshot,payload,event,key,observed,ttl,old1,old2,cur1,cur2,start,status = rows[0]
    if (old1,old2)!=(cur1,cur2) or start is None or start<=now or status!="SCHEDULED":
        return None
    slug=exact_feed(payload,snapshot,event,key,observed)
    if slug is None:
        return None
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
        return None
    newest,receipt,raw_id,new_key,new_observed=raw
    if not isinstance(newest,dict) or not is_fresh(receipt,now,ttl):
        return None
    if any(str(newest.get(k))!=str(payload.get(k)) or newest.get(k) is None
           for k in ("participant1Id","participant2Id")):
        return None
    books=newest.get("bookmakerOdds")
    book=books.get(slug) if isinstance(books,dict) else None
    if not isinstance(book,dict) or book.get("bookmakerIsActive") is not True:
        return None
    markets=book.get('markets')
    market=markets.get('121') if isinstance(markets,dict) else None
    if not isinstance(market,dict) or market.get('marketActive') is not True:
        return None
    prices=extract_oddspapi_match_winner_prices(newest,bookmaker=slug)
    if prices is None:
        return None
    # Verify the actual provider player mapping before comparing prices. A
    # price appearing on either side of the raw pair is not ownership proof.
    provider_ids = [str(newest[k]) for k in ("participant1Id", "participant2Id")]
    if len(set(provider_ids)) != 2:
        return None
    mapping_rows = conn.execute(
        """SELECT source_player_id, player_id FROM player_source_ids
           WHERE source_system='ODDSPAPI' AND source_player_id=ANY(%s)""",
        (provider_ids,),
    ).fetchall()
    ordered_prices = canonical_pair(prices, provider_ids, mapping_rows, (cur1, cur2))
    if ordered_prices is None:
        return None
    all_quotes = load_match_winner_odds(conn, match_id=decision.match_id, decision_as_of=now)
    quotes = [q for q in all_quotes if q.source_system == decision.price_source_system
                and q.bookmaker_code == decision.price_bookmaker_code]
    latest = []
    for side, price in zip(("PLAYER_1", "PLAYER_2"), ordered_prices):
        candidates = [q for q in quotes if q.selection_type == side]
        if not candidates:
            return None
        q = max(candidates, key=lambda q: (q.source_observed_at, q.as_of, q.odds_snapshot_id))
        if (q.market_status != "OPEN" or q.decimal_price != price
                or not is_fresh(q.source_observed_at, now, ttl)
                or exact_feed(newest,q.source_snapshot_id,event,new_key,new_observed)!=slug):
            return None
        latest.append(q)
    if latest[decision.selected_side - 1].decimal_price != decision.market_decimal_price:
        return None
    links = conn.execute(
        """SELECT odds_snapshot_id FROM odds_snapshots
           WHERE odds_snapshot_id=ANY(%s) AND raw_odds_observation_id=%s
             AND ingested_at<=%s AND created_at<=%s""",
        ([q.odds_snapshot_id for q in latest],raw_id,now,now)).fetchall()
    if {r[0] for r in links} != {q.odds_snapshot_id for q in latest}:
        return None
    # Revalidate the reference used in the original commercial assessment.
    # A changed reference requires reassessment, not a rewritten issued pick.
    try:
        validate_reference_at_publication(reference_rows, all_quotes)
    except PublicationError:
        return None
    reference_ids = {r[1] for r in reference_rows}
    references = [q for q in all_quotes if q.odds_snapshot_id in reference_ids]
    if len(reference_ids) != 2 or len(references) != 2 or not all(
            is_fresh(q.source_observed_at, now, ttl) for q in references):
        return None
    reference_receipt = _verified_reference_receipt(
        conn, references, event=event, canonical_ids=(cur1, cur2), now=now, ttl=ttl)
    if reference_receipt is None:
        return None
    lifetime = timedelta(minutes=ttl)
    deadline = min(start, receipt + lifetime, reference_receipt + lifetime,
                   *(q.source_observed_at + lifetime for q in [*latest, *references]))
    return deadline if deadline > now else None


def current_offer_available(conn, decision, *, now, pending_review_fence=None):
    return current_offer_deadline(conn, decision, now=now, pending_review_fence=pending_review_fence) is not None


def canonical_pair(prices, provider_ids, mapping_rows, canonical_ids):
    """Return raw pair in canonical order, or no trustworthy orientation."""
    if len(provider_ids) != 2 or len(set(provider_ids)) != 2 or len(mapping_rows) != 2:
        return None
    mapping = dict(mapping_rows)
    if set(mapping) != set(provider_ids):
        return None
    ordered = tuple(mapping[i] for i in provider_ids)
    if len(set(canonical_ids)) != 2:
        return None
    if ordered == tuple(canonical_ids):
        return tuple(prices)
    if ordered == tuple(reversed(canonical_ids)):
        return tuple(reversed(prices))
    return None


def _verified_reference_receipt(conn, references, *, event, canonical_ids, now, ttl):
    """Require the exact linked reference pair to be the newest raw receipt.

    Source-observation freshness is not receipt freshness. A normalized pair
    may survive a newer raw-only suspension. Neither a different event nor
    a receipt for another bookmaker can refresh its lease.
    """
    refs=sorted(references,key=lambda q:q.selection_type)
    if len(refs)!=2 or [q.selection_type for q in refs]!=["PLAYER_1","PLAYER_2"]:
        return None
    rows=conn.execute("""
        SELECT o.odds_snapshot_id,r.raw_odds_observation_id,r.payload_json,
               r.provider_event_id,r.provider_observation_key,r.observation_time,
               r.received_at,m.provider_bookmaker_key
        FROM odds_snapshots o JOIN raw_odds_observations r
          ON r.raw_odds_observation_id=o.raw_odds_observation_id
        JOIN provider_bookmaker_mappings m
          ON m.provider_bookmaker_mapping_id=o.provider_bookmaker_mapping_id
        WHERE o.odds_snapshot_id=ANY(%s) AND r.provider_code='ODDSPAPI'
          AND m.provider_code='ODDSPAPI' AND m.normalization_class='SHARP'
          AND m.bookmaker_code=o.bookmaker_code AND m.bookmaker_code='PINNACLE'
          AND r.received_at<=%s AND r.observation_time<=%s AND r.created_at<=%s
          AND o.created_at<=%s AND o.ingested_at<=%s AND m.created_at<=%s
          AND m.effective_from<=r.observation_time
        """,([q.odds_snapshot_id for q in refs],now,now,now,now,now,now)).fetchall()
    if len(rows)!=2 or {r[0] for r in rows}!={q.odds_snapshot_id for q in refs}:
        return None
    if rows[0][1]!=rows[1][1]:
        return None
    _,raw_id,payload,ref_event,key,observed,receipt,slug=rows[0]
    if ref_event!=event or slug!="pinnacle+30" or not is_fresh(receipt,now,ttl):
        return None
    if any(exact_feed(payload,q.source_snapshot_id,event,key,observed)!=slug for q in refs):
        return None
    newest=conn.execute("""
        SELECT raw_odds_observation_id FROM raw_odds_observations
        WHERE provider_code='ODDSPAPI' AND provider_event_id=%s
          AND received_at<=%s AND observation_time<=%s AND created_at<=%s
          AND jsonb_exists(payload_json->'bookmakerOdds',%s)
        ORDER BY received_at DESC,raw_odds_observation_id DESC LIMIT 1
        """,(event,now,now,now,slug)).fetchone()
    if newest is None or newest[0]!=raw_id:
        return None
    if not isinstance(payload,dict):
        return None
    book=payload.get("bookmakerOdds",{}).get(slug) if isinstance(payload.get("bookmakerOdds"),dict) else None
    if not isinstance(book,dict) or book.get("bookmakerIsActive") is not True:
        return None
    markets=book.get("markets")
    market=markets.get("121") if isinstance(markets,dict) else None
    if not isinstance(market,dict) or market.get("marketActive") is not True:
        return None
    prices=extract_oddspapi_match_winner_prices(payload,bookmaker=slug)
    if prices is None or any(payload.get(k) is None for k in ("participant1Id","participant2Id")):
        return None
    ids=[str(payload[k]) for k in ("participant1Id","participant2Id")]
    mappings=conn.execute("""SELECT source_player_id,player_id FROM player_source_ids
        WHERE source_system='ODDSPAPI' AND source_player_id=ANY(%s)""",(ids,)).fetchall()
    if canonical_pair(prices,ids,mappings,canonical_ids)!=tuple(q.decimal_price for q in refs):
        return None
    return receipt
