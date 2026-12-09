"""Bounded, read-only stored evidence for explicitly frozen fixture/book keys.

No supplier payloads, prices, new census, requests or historical availability
certification. A row proves stored presence under recorded clocks, not actual
provider generation, request coverage or transaction-commit time.
"""
from datetime import datetime, timedelta
from hashlib import sha256
import json

MAX_KEYS = 300
BOOKS = {"bet365", "1xbet", "pinnacle+30"}

SQL = """
WITH keys AS (
  SELECT * FROM unnest(%(matches)s::bigint[], %(books)s::text[]) AS k(match_id, book)
), mappings AS (
  SELECT k.match_id, k.book,
         count(DISTINCT m.source_match_id)::int AS mapping_count,
         min(m.source_match_id) AS event_id
  FROM keys k LEFT JOIN match_source_ids m ON m.match_id=k.match_id
    AND m.source_system='ODDSPAPI' AND m.created_at<=%(cutoff)s
    AND m.source_match_id IS NOT NULL
  GROUP BY k.match_id,k.book
)
SELECT m.match_id,m.book,m.mapping_count,
       r.raw_odds_observation_id,r.received_at,r.observation_time,
       r.observation_time_basis::text,r.created_at,
       coalesce(r.order_conflict_count,0),
       coalesce(p.snapshot_count,0),coalesce(p.open_sides,0),
       coalesce(p.distinct_snapshot_groups,0)
FROM mappings m
LEFT JOIN LATERAL (
  SELECT seq.*,
         count(*) FILTER (WHERE received_at=previous_receipt
                           OR observation_time<=previous_observation
                           OR observation_time_basis IS DISTINCT FROM previous_basis
                              AND previous_receipt IS NOT NULL) OVER ()::int AS order_conflict_count
  FROM (
    SELECT raw_odds_observation_id,received_at,observation_time,
           observation_time_basis,created_at,
           lag(received_at) OVER receipt_sequence AS previous_receipt,
           lag(observation_time) OVER receipt_sequence AS previous_observation,
           lag(observation_time_basis) OVER receipt_sequence AS previous_basis
    FROM raw_odds_observations
    WHERE m.mapping_count=1 AND provider_code='ODDSPAPI'
      AND provider_event_id=m.event_id
      AND received_at >= %(window_start)s AND received_at<=%(cutoff)s
      AND observation_time<=%(cutoff)s AND created_at<=%(cutoff)s
      AND jsonb_exists(payload_json->'bookmakerOdds',m.book)
    WINDOW receipt_sequence AS (ORDER BY received_at,raw_odds_observation_id)
  ) seq
  ORDER BY received_at DESC,raw_odds_observation_id DESC LIMIT 1
) r ON TRUE
LEFT JOIN LATERAL (
  SELECT count(*)::int AS snapshot_count,
         count(DISTINCT o.selection_type) FILTER (WHERE o.market_status='OPEN')::int AS open_sides,
         count(DISTINCT o.source_snapshot_id)::int AS distinct_snapshot_groups
  FROM odds_snapshots o
  JOIN provider_bookmaker_mappings b USING(provider_bookmaker_mapping_id)
  WHERE o.raw_odds_observation_id=r.raw_odds_observation_id
    AND o.match_id=m.match_id AND o.market_type='MATCH_WINNER'
    AND b.provider_code='ODDSPAPI' AND b.provider_bookmaker_key=m.book
    AND o.bookmaker_code=b.bookmaker_code AND o.source_system=b.normalization_class::text
    AND o.source_observed_at<=%(cutoff)s AND o.as_of<=%(cutoff)s
    AND o.ingested_at<=%(cutoff)s AND o.created_at<=%(cutoff)s
    AND b.created_at<=%(cutoff)s AND b.effective_from<=o.source_observed_at
) p ON TRUE
ORDER BY m.match_id,m.book
"""

def key_digest(keys):
    return sha256(json.dumps(sorted(keys),separators=(",",":")).encode()).hexdigest()

def read_book_evidence(conn, *, keys, expected_digest, window_start, cutoff):
    keys=list(keys)
    if not keys or len(keys)>MAX_KEYS or any(
        not isinstance(k,tuple) or len(k)!=2 or type(k[0]) is not int or k[0]<=0 or k[1] not in BOOKS for k in keys
    ) or len(set(keys))!=len(keys):
        raise ValueError("bounded unique fixture/book keys required")
    if key_digest(keys)!=expected_digest:
        raise ValueError("frozen fixture/book digest mismatch")
    if any(not isinstance(t,datetime) or t.utcoffset() is None for t in (window_start,cutoff)):
        raise ValueError("aware clocks required")
    if not timedelta(0)<cutoff-window_start<=timedelta(days=7):
        raise ValueError("bounded observation window required")
    if not conn.autocommit:
        raise ValueError("dedicated autocommit connection required")
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute("SET LOCAL statement_timeout='15s'")
        if conn.execute("SHOW transaction_read_only").fetchone()[0]!="on":
            raise RuntimeError("read-only transaction required")
        result = read_stored_rows(conn, keys=keys, window_start=window_start, cutoff=cutoff)
    return {"key_digest":expected_digest,"cutoff":cutoff.isoformat(),"window_start":window_start.isoformat(),
            "rows":result,"read_only":True,"provider_calls":0,"supplier_absence_verified":False,
            "ordered_identity_verified":False,"provider_generation_verified":False,
            "market_available_verified":False,"actual_commit_time_verified":False,
            "request_scope_verified":False,"independent_archive_verified":False}


def read_stored_rows(conn, *, keys, window_start, cutoff):
    """Internal bounded reader in caller's verified read-only transaction."""
    if not keys or len(keys)>MAX_KEYS:
        raise ValueError("bounded nonempty chunk required")
    if conn.execute("SHOW transaction_read_only").fetchone()[0]!="on":
        raise RuntimeError("read-only transaction required")
    rows=conn.execute(SQL,{"matches":[k[0] for k in keys],"books":[k[1] for k in keys],
                           "window_start":window_start,"cutoff":cutoff}).fetchall()
    if len(rows)!=len(keys) or {(r[0],r[1]) for r in rows}!=set(keys):
        raise RuntimeError("fixture/book population mismatch")
    result=[]
    for mid,book,mapping,raw,receipt,observed,basis,created,conflicts,n,sides,groups in rows:
        state=("NO_UNIQUE_STORED_MAPPING" if mapping!=1 else "NO_REPRESENTED_RAW_IN_WINDOW"
               if raw is None else "AMBIGUOUS_STORED_RECEIPT_ORDER" if conflicts
               else "RECORDED_TWO_OPEN_SIDES" if n==2 and sides==2 and groups==1
               else "RAW_PRESENT_PAIR_NOT_ESTABLISHED")
        result.append({"match_id":mid,"bookmaker":book,"mapping_count":mapping,
                       "raw_observation_id":raw,"received_at":receipt.isoformat() if receipt else None,
                       "observation_time":observed.isoformat() if observed else None,
                       "observation_time_basis":basis,"raw_created_at":created.isoformat() if created else None,
                       "normalized_snapshot_count":n,"open_side_count":sides,
                       "snapshot_group_count":groups,"stored_order_conflict_count":conflicts,
                       "stored_presence_state":state})
    return result
