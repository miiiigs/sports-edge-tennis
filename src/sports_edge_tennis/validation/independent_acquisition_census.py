"""Selection-independent, read-only internal fixture acquisition census.

Counts persisted evidence, not HTTP success or original-time qualification.
No provider requests, database writes, or production scheduling.
"""
from __future__ import annotations

from datetime import datetime
from typing import Mapping, Sequence

VERSION = "INDEPENDENT_ODDS_ACQUISITION_CENSUS_V1"
FIELDS = (
    "api_tennis_mapped", "oddspapi_mapped", "raw_observation_present",
    "persisted_valid_pair", "tournament_crosswalk_present",
    "complete_edition_window", "original_a1_issued",
)
SQL = """
WITH latest AS (
    SELECT DISTINCT ON (mv.match_id) mv.match_id, mv.match_start_at,
           mv.tour_scope, mv.qualifying_flag, mv.match_status
    FROM match_versions mv
    WHERE mv.as_of <= %(cutoff)s AND mv.source_observed_at <= %(cutoff)s
          AND mv.ingested_at <= %(cutoff)s
    ORDER BY mv.match_id, mv.as_of DESC, mv.source_observed_at DESC,
             mv.match_version_id DESC
), eligible AS (
    SELECT l.*, m.tournament_edition_id
    FROM latest l JOIN matches m USING (match_id)
    WHERE l.match_start_at >= %(start)s AND l.match_start_at < %(end)s
      AND l.tour_scope IN ('ATP_MAIN','CHALLENGER')
      AND NOT l.qualifying_flag
      AND l.match_status = 'SCHEDULED'
), pairs AS (
    SELECT s.match_id, r.provider_event_id
    FROM odds_snapshots s
    JOIN raw_odds_observations r USING (raw_odds_observation_id)
    JOIN eligible e ON e.match_id = s.match_id
    WHERE r.provider_code = 'ODDSPAPI' AND r.payload_json ? 'bookmakerOdds'
      AND s.market_type = 'MATCH_WINNER' AND s.market_status = 'OPEN'
      AND s.selection_type IN ('PLAYER_1','PLAYER_2')
      AND s.decimal_price > 1 AND s.decimal_price < 'Infinity'::numeric
      AND s.source_snapshot_id IS NOT NULL
      AND s.source_observed_at <= %(cutoff)s AND s.as_of <= %(cutoff)s
      AND s.ingested_at <= %(cutoff)s AND r.received_at <= %(cutoff)s
      AND r.created_at <= %(cutoff)s
      AND s.source_observed_at < e.match_start_at
      AND r.received_at < e.match_start_at
    GROUP BY s.match_id, r.provider_event_id, r.raw_odds_observation_id,
             s.source_snapshot_id, s.source_system, s.bookmaker_code
    HAVING COUNT(*) = 2 AND COUNT(DISTINCT s.selection_type) = 2
       AND SUM(1.0 / s.decimal_price) BETWEEN 0.95 AND 1.25
)
SELECT e.match_id, e.tour_scope::text, e.match_start_at,
       EXISTS (SELECT 1 FROM match_source_ids ms WHERE ms.match_id=e.match_id
                AND ms.source_system='API_TENNIS' AND ms.source_match_id IS NOT NULL
                AND ms.created_at <= %(cutoff)s),
       EXISTS (SELECT 1 FROM match_source_ids ms WHERE ms.match_id=e.match_id
                AND ms.source_system='ODDSPAPI' AND ms.source_match_id IS NOT NULL
                AND ms.created_at <= %(cutoff)s),
       EXISTS (SELECT 1 FROM match_source_ids ms
                JOIN raw_odds_observations r ON r.provider_event_id=ms.source_match_id
                WHERE ms.match_id=e.match_id AND ms.source_system='ODDSPAPI'
                  AND ms.created_at <= %(cutoff)s AND r.provider_code='ODDSPAPI'
                  AND r.received_at <= %(cutoff)s AND r.created_at <= %(cutoff)s),
       EXISTS (SELECT 1 FROM pairs p JOIN match_source_ids ms
                ON ms.source_match_id=p.provider_event_id AND ms.match_id=p.match_id
                WHERE p.match_id=e.match_id AND ms.source_system='ODDSPAPI'
                  AND ms.created_at <= %(cutoff)s),
       EXISTS (SELECT 1 FROM tournament_source_ids ts
                WHERE ts.tournament_id=te.tournament_id
                  AND ts.source_system='ODDSPAPI' AND ts.created_at <= %(cutoff)s),
       COALESCE(te.start_date IS NOT NULL AND te.end_date IS NOT NULL
                AND (e.match_start_at AT TIME ZONE 'UTC')::date BETWEEN te.start_date AND te.end_date
                AND te.updated_at <= %(cutoff)s, FALSE),
       EXISTS (SELECT 1 FROM predictions p JOIN prediction_runs pr USING (prediction_run_id)
                WHERE p.match_id=e.match_id AND p.agent_code='AGENT_1_SURFACE_ELO'
                  AND p.prediction_status='PREDICTED' AND pr.experiment_id IS NULL
                  AND pr.run_status='COMPLETED' AND pr.prediction_finalized_at <= %(cutoff)s
                  AND p.prediction_locked_at <= %(cutoff)s)
FROM eligible e JOIN tournament_editions te USING (tournament_edition_id)
ORDER BY e.match_start_at,e.match_id
"""


def summarize(rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
    ids = [row["match_id"] for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate fixture")
    if any(type(row.get(field)) is not bool for row in rows for field in FIELDS):
        raise ValueError("census requires explicit boolean evidence")
    counts = {field: sum(row[field] is True for row in rows) for field in FIELDS}
    missing = {field: [row["match_id"] for row in rows if not row[field]] for field in FIELDS}
    if any(row["persisted_valid_pair"] and not row["raw_observation_present"] for row in rows):
        raise ValueError("normalized pair lacks raw observation")
    return {
        "version": VERSION, "internal_eligible": len(rows),
        "denominator": "INTERNAL_CANONICAL_SCHEDULED_MAIN_DRAW_AS_OF_CUTOFF",
        "official_eligible": None, "official_coverage": None,
        "counts": counts, "missing_match_ids": missing,
        "internal_rates": {field: count / len(rows) if rows else None
                           for field, count in counts.items()},
        "unissued_internal": [row["match_id"] for row in rows if not row["original_a1_issued"]],
        "independent_tournament_verification": None,
        "verified_orientation": None, "original_time_qualified": None,
        "provider_attempt_coverage": None,
        "status": "EMPTY_INTERNAL_CENSUS" if not rows else "INTERNAL_EVIDENCE_ONLY",
        "operational_acceptance": False,
        "limitations": [
            "Stored mapping presence is not independent verification.",
            "Current stored pair is not proof of availability at first issue.",
            "Missing attempt ledger evidence is unknown, not zero.",
            "Original A1 issued means a completed non-experiment prediction exists; not publication proof.",
            "No external official fixture denominator or independent orientation proof.",
        ],
    }


def census(conn, *, cutoff: datetime, start: datetime, end: datetime,
           require_future: bool = True) -> dict[str, object]:
    if any(x.tzinfo is None or x.utcoffset() is None for x in (cutoff,start,end)):
        raise ValueError("timezone-aware clocks required")
    if not start < end:
        raise ValueError("window end must follow window start")
    if require_future and not cutoff <= start:
        raise ValueError("future window required")
    rows = [
        dict(zip(("match_id", "tour", "scheduled_start_at", *FIELDS), row, strict=True))
        for row in conn.execute(SQL, {"cutoff":cutoff,"start":start,"end":end}).fetchall()
    ]
    return {**summarize(rows), "cutoff":cutoff.isoformat(), "window_start":start.isoformat(),
            "window_end":end.isoformat(), "fixtures":rows, "provider_calls":0}
