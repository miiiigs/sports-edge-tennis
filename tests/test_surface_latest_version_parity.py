"""Latest eligible historical match-version selection across live/replay/target paths."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import psycopg

from sports_edge_tennis.data.agent2_history import _resolve_missing_match_surfaces
from sports_edge_tennis.replay.surface_pit import (
    SURFACE_CONFLICT_AT_T,
    SURFACE_KNOWN_AT_T,
    resolve_surface_pit,
)
from sports_edge_tennis.runner.targets import _resolve_model_surface, resolve_target

CUTOFF = datetime(2026, 5, 15, tzinfo=UTC)


def _player(db, name):
    return int(db.execute(
        "INSERT INTO players(canonical_name) VALUES (%s) RETURNING player_id", (name,)
    ).fetchone()[0])


def _tournament(db, name):
    return int(db.execute(
        """INSERT INTO tournaments(canonical_name,tour_scope,competition_tier)
           VALUES (%s,'CHALLENGER','CHALLENGER') RETURNING tournament_id""", (name,)
    ).fetchone()[0])


def _edition(db, tournament_id, season, surface=None, *, updated_at=None):
    row = db.execute(
        """INSERT INTO tournament_editions
               (tournament_id,season_year,edition_name,surface,created_at,updated_at)
           VALUES (%s,%s,%s,%s,%s,%s) RETURNING tournament_edition_id""",
        (tournament_id, season, f"{season} edition", surface,
         updated_at or datetime(2025, 1, 1, tzinfo=UTC),
         updated_at or datetime(2025, 1, 1, tzinfo=UTC)),
    ).fetchone()
    return int(row[0])


def _match(db, edition_id, p1, p2, start, status="COMPLETED"):
    return int(db.execute(
        "INSERT INTO matches(tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition_id,),
    ).fetchone()[0])


def _version(db, match_id, p1, p2, *, start, surface, observed, status="COMPLETED"):
    db.execute(
        """INSERT INTO match_versions
               (match_id,player_1_id,player_2_id,match_start_at,tour_scope,
                competition_tier,surface,round_code,best_of_sets,qualifying_flag,
                match_status,source_observed_at,as_of,ingested_at,created_at)
           VALUES (%s,%s,%s,%s,'CHALLENGER','CHALLENGER',%s,'R32',3,FALSE,
                   %s,%s,%s,%s,%s)""",
        (match_id, p1, p2, start, surface, status, observed, observed, observed, observed),
    )


def test_live_resolver_uses_latest_pit_version_before_consensus_and_respects_null(
    db: psycopg.Connection,
):
    p1, p2 = _player(db, "Live Version P1"), _player(db, "Live Version P2")
    tid = _tournament(db, "Live Version Open")
    edition = _edition(db, tid, 2025)
    match = _match(db, edition, p1, p2, datetime(2025, 5, 1, tzinfo=UTC))
    _version(db, match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface="HARD", observed=datetime(2025, 5, 2, tzinfo=UTC))
    _version(db, match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface="CLAY", observed=datetime(2025, 5, 3, tzinfo=UTC))
    kwargs = dict(
        tournament_id=tid, canonical_name="Live Version Open",
        tour_scope="CHALLENGER", season_year=2026,
        live_surface=None, edition_surface=None,
        as_of=datetime(2025, 6, 1, tzinfo=UTC),
    )
    assert _resolve_model_surface(db, **kwargs) == ("CLAY", "HISTORICAL_TOURNAMENT")
    _version(db, match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface=None, observed=datetime(2025, 5, 4, tzinfo=UTC))
    assert _resolve_model_surface(db, **kwargs) == (None, "AMBIGUOUS_HISTORY")


def test_replay_surface_pit_uses_latest_pit_version_and_null_correction(
    db: psycopg.Connection,
):
    p1, p2 = _player(db, "Replay Version P1"), _player(db, "Replay Version P2")
    tid = _tournament(db, "Replay Version Open")
    edition = _edition(db, tid, 2025)
    match = _match(db, edition, p1, p2, datetime(2025, 5, 1, tzinfo=UTC))
    _version(db, match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface="HARD", observed=datetime(2025, 5, 2, tzinfo=UTC))
    _version(db, match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface="CLAY", observed=datetime(2025, 5, 3, tzinfo=UTC))
    kwargs = dict(
        match_id=999999, as_of=datetime(2025, 6, 1, tzinfo=UTC),
        canonical_name="Replay Version Open", tour_scope="CHALLENGER",
        season_year=2026,
    )
    known = resolve_surface_pit(db, **kwargs)
    assert known.surface == "CLAY" and known.status == SURFACE_KNOWN_AT_T
    _version(db, match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface=None, observed=datetime(2025, 5, 4, tzinfo=UTC))
    conflicted = resolve_surface_pit(db, **kwargs)
    assert conflicted.surface is None
    assert conflicted.status == SURFACE_CONFLICT_AT_T


def test_target_resolver_excludes_itself_and_uses_latest_historical_version(
    db: psycopg.Connection,
):
    p1, p2 = _player(db, "Target Version P1"), _player(db, "Target Version P2")
    tid = _tournament(db, "Target Version Open")
    historical_edition = _edition(db, tid, 2025)
    hist_match = _match(db, historical_edition, p1, p2, datetime(2025, 5, 1, tzinfo=UTC))
    _version(db, hist_match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface="HARD", observed=datetime(2025, 5, 2, tzinfo=UTC))
    _version(db, hist_match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface="CLAY", observed=datetime(2025, 5, 3, tzinfo=UTC))
    current_edition = _edition(db, tid, 2026)
    target_match = _match(db, current_edition, p1, p2, CUTOFF + timedelta(hours=4))
    _version(db, target_match, p1, p2, start=CUTOFF + timedelta(hours=4),
             surface=None, observed=CUTOFF - timedelta(days=1), status="SCHEDULED")
    resolved = resolve_target(db, match_id=target_match, as_of=CUTOFF)
    assert resolved.surface == "CLAY"

    _version(db, hist_match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface=None, observed=datetime(2025, 5, 4, tzinfo=UTC))
    resolved = resolve_target(db, match_id=target_match, as_of=CUTOFF)
    assert resolved.surface is None


def test_agent2_live_surface_recovery_uses_latest_historical_version_with_null_correction(
    db: psycopg.Connection,
):
    p1, p2 = _player(db, "A2 Version P1"), _player(db, "A2 Version P2")
    tid = _tournament(db, "A2 Version Open")
    prior_edition = _edition(db, tid, 2024)
    prior_match = _match(db, prior_edition, p1, p2, datetime(2024, 5, 1, tzinfo=UTC))
    _version(db, prior_match, p1, p2, start=datetime(2024, 5, 1, tzinfo=UTC),
             surface="HARD", observed=datetime(2024, 5, 2, tzinfo=UTC))
    _version(db, prior_match, p1, p2, start=datetime(2024, 5, 1, tzinfo=UTC),
             surface="CLAY", observed=datetime(2024, 5, 3, tzinfo=UTC))
    target_edition = _edition(db, tid, 2025, updated_at=datetime(2025, 5, 1, tzinfo=UTC))
    target_match = _match(db, target_edition, p1, p2, datetime(2025, 5, 1, tzinfo=UTC))
    _version(db, target_match, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface=None, observed=datetime(2025, 5, 1, tzinfo=UTC))
    second_target = _match(db, target_edition, p1, p2, datetime(2025, 5, 1, tzinfo=UTC))
    _version(db, second_target, p1, p2, start=datetime(2025, 5, 1, tzinfo=UTC),
             surface=None, observed=datetime(2025, 5, 1, tzinfo=UTC))
    cutoff = datetime(2025, 6, 1, tzinfo=UTC)
    assert _resolve_missing_match_surfaces(
        db, match_ids=[target_match, second_target], cutoff=cutoff
    ) == {target_match: "CLAY", second_target: "CLAY"}

    _version(db, prior_match, p1, p2, start=datetime(2024, 5, 1, tzinfo=UTC),
             surface=None, observed=datetime(2024, 5, 4, tzinfo=UTC))
    assert _resolve_missing_match_surfaces(
        db, match_ids=[target_match, second_target], cutoff=cutoff) == {}
