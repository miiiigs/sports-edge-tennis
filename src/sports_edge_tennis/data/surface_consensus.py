"""Shared latest-eligible historical match-version surface evidence.

Historical surface consensus must inspect one version per historical match:
the latest point-in-time visible version, including a later NULL correction.
Filtering NULL surfaces before ordering would resurrect an older superseded
surface; treating every historical version as independent would let a corrected
version conflict with its own predecessor.
"""
from __future__ import annotations

from datetime import datetime

import psycopg


def load_latest_historical_surfaces(
    conn: psycopg.Connection,
    *,
    tournament_ids: list[int] | tuple[int, ...],
    season_year: int,
    as_of: datetime,
    exclude_match_id: int | None = None,
) -> list[tuple[int, str | None]]:
    """Return (season_year, latest eligible surface) per historical match.

    ``surface`` is returned even when NULL so a latest null correction remains
    an explicit unknown rather than falling back to an older non-null version.
    The target match itself is excluded when supplied by the caller so a
    scheduled/match-under-resolution NULL version does not mask historical
    tournament evidence.
    """
    ids = sorted({int(value) for value in tournament_ids})
    if not ids or as_of.tzinfo is None:
        return []
    rows = conn.execute(
        """
        SELECT DISTINCT ON (m_hist.match_id)
            te_hist.season_year,
            hist_mv.surface::text
        FROM tournament_editions te_hist
        JOIN matches m_hist
          ON m_hist.tournament_edition_id = te_hist.tournament_edition_id
        JOIN match_versions hist_mv
          ON hist_mv.match_id = m_hist.match_id
        WHERE te_hist.tournament_id = ANY(%s)
          AND hist_mv.source_observed_at <= %s
          AND hist_mv.as_of <= %s
          AND (hist_mv.match_start_at IS NULL OR hist_mv.match_start_at < %s)
          AND te_hist.season_year <= %s
          AND (%s::bigint IS NULL OR m_hist.match_id <> %s)
        ORDER BY m_hist.match_id,
                 hist_mv.as_of DESC,
                 hist_mv.source_observed_at DESC,
                 hist_mv.match_version_id DESC
        """,
        (ids, as_of, as_of, as_of, int(season_year), exclude_match_id,
         exclude_match_id),
    ).fetchall()
    return [(int(row[0]), str(row[1]) if row[1] is not None else None)
            for row in rows]


def latest_season_consensus(
    rows: list[tuple[int, str | None]] | tuple[tuple[int, str | None], ...],
) -> tuple[str | None, str]:
    """Consensus across latest versions in the latest historical season."""
    if not rows:
        return None, "NO_EVIDENCE"
    latest_year = max(int(row[0]) for row in rows)
    latest = [row for row in rows if int(row[0]) == latest_year]
    if any(row[1] is None for row in latest):
        return None, "CONFLICT"
    surfaces = {str(row[1]) for row in latest}
    if len(surfaces) != 1:
        return None, "CONFLICT"
    return next(iter(surfaces)), "OK"


def all_history_consensus(
    rows: list[tuple[int, str | None]] | tuple[tuple[int, str | None], ...],
) -> tuple[str | None, str]:
    """Consensus across every latest historical version in the matched scope."""
    if not rows:
        return None, "NO_EVIDENCE"
    if any(row[1] is None for row in rows):
        return None, "CONFLICT"
    surfaces = {str(row[1]) for row in rows}
    if len(surfaces) != 1:
        return None, "CONFLICT"
    return next(iter(surfaces)), "OK"


__all__ = [
    "all_history_consensus",
    "latest_season_consensus",
    "load_latest_historical_surfaces",
]
