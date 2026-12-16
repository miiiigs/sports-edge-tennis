from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import psycopg

from sports_edge_tennis.data import model_identity
from sports_edge_tennis.data.identity_provenance import ResolvedIdentity, resolve_with_provenance
from sports_edge_tennis.data.model_identity_bridge import LIVE_FIXTURE_SOURCE_SYSTEMS
from sports_edge_tennis.data.normalize import (
    normalize_person_lookup,
    normalize_tournament_identity,
    tennis_data_aliases,
)
from sports_edge_tennis.runner.contracts import (
    ResolvedTargetV1,
    TargetResolutionError,
)


def _has_non_api_source_identity(conn: psycopg.Connection, player_id: int) -> bool:
    """Return True when this canonical player already belongs to historical identity truth.

    Live fixture providers (API-Tennis and Sportradar) attach source IDs without
    carrying the deep historical corpus identity, so they must not disable the
    live-to-history model bridge.
    """
    return model_identity.has_historical_model_identity(conn, player_id)


def _resolve_model_player_id(
    conn: psycopg.Connection,
    *,
    player_id: int,
    as_of: datetime,
) -> int:
    """Resolve a live-only API-Tennis player to one unambiguous historical identity.

    Delegates to :func:`sports_edge_tennis.data.model_identity.resolve_model_player_id`,
    the single shared implementation. It is model-input-only, never rewrites source
    mappings, and fails closed (retaining the live player id) on zero or multiple
    candidates. Historical replay overrides this with the stricter point-in-time
    resolver in ``replay.identity_pit``.
    """
    return model_identity.resolve_model_player_id(conn, player_id=player_id, as_of=as_of)


def _model_identity_status(
    conn: psycopg.Connection,
    *,
    live_player_id: int,
    model_player_id: int,
) -> str:
    if model_player_id != live_player_id:
        return "BRIDGED"
    if _has_non_api_source_identity(conn, live_player_id):
        return "HISTORICAL"
    return "LIVE_UNRESOLVED"


def _model_identity_gap_diagnostic(
    conn: psycopg.Connection,
    *,
    player_id: int,
    as_of: datetime,
) -> tuple[str, int, int, tuple[int, ...]]:
    """Explain why the existing fail-closed live-to-history bridge did not resolve.

    This helper is observation only. It deliberately mirrors the aliases and PIT
    history conditions used by `_resolve_model_player_id` and never mutates identity.
    """
    row = conn.execute(
        "SELECT canonical_name FROM players WHERE player_id = %s",
        (player_id,),
    ).fetchone()
    if row is None:
        return "NO_PLAYER_ROW", 0, 0, ()

    normalized_aliases = sorted(
        {
            normalize_person_lookup(alias)
            for alias in tennis_data_aliases(row[0])
            if alias and normalize_person_lookup(alias)
        }
    )
    if not normalized_aliases:
        return "NO_NORMALIZED_ALIAS", 0, 0, ()

    alias_candidates = conn.execute(
        """
        SELECT DISTINCT pa.player_id
        FROM player_aliases pa
        WHERE pa.source_system = 'TENNIS_DATA'
          AND pa.normalized_alias = ANY(%s)
          AND pa.player_id <> %s
          AND EXISTS (
              SELECT 1
              FROM player_source_ids psi
              WHERE psi.player_id = pa.player_id
                AND psi.source_system <> ALL(%s)
          )
        ORDER BY pa.player_id
        """,
        (normalized_aliases, player_id, list(LIVE_FIXTURE_SOURCE_SYSTEMS)),
    ).fetchall()
    alias_ids = tuple(int(candidate[0]) for candidate in alias_candidates)
    if not alias_ids:
        return "NO_HISTORICAL_ALIAS", 0, 0, ()

    pit_candidates = conn.execute(
        """
        SELECT DISTINCT pa.player_id
        FROM player_aliases pa
        WHERE pa.source_system = 'TENNIS_DATA'
          AND pa.normalized_alias = ANY(%s)
          AND pa.player_id <> %s
          AND EXISTS (
              SELECT 1
              FROM player_source_ids psi
              WHERE psi.player_id = pa.player_id
                AND psi.source_system <> ALL(%s)
          )
          AND EXISTS (
              SELECT 1
              FROM match_result_observations hist_mro
              JOIN match_versions hist_mv
                ON hist_mv.match_id = hist_mro.match_id
               AND hist_mv.source_observed_at <= hist_mro.source_observed_at
               AND hist_mv.as_of <= hist_mro.as_of
              WHERE (hist_mv.player_1_id = pa.player_id OR hist_mv.player_2_id = pa.player_id)
                AND hist_mro.outcome_status = 'COMPLETED'
                AND hist_mro.source_observed_at <= %s
                AND hist_mro.as_of <= %s
          )
        ORDER BY pa.player_id
        """,
        (normalized_aliases, player_id, list(LIVE_FIXTURE_SOURCE_SYSTEMS), as_of, as_of),
    ).fetchall()
    pit_ids = tuple(int(candidate[0]) for candidate in pit_candidates)
    if not pit_ids:
        return "ALIAS_WITHOUT_PIT_HISTORY", len(alias_ids), 0, ()
    if len(pit_ids) > 1:
        return "AMBIGUOUS_PIT_CANDIDATES", len(alias_ids), len(pit_ids), pit_ids
    return "UNEXPECTED_UNIQUE_PIT_CANDIDATE", len(alias_ids), 1, pit_ids


def _log_model_identity_gap(
    conn: psycopg.Connection,
    *,
    match_id: int,
    slot: str,
    player_id: int,
    as_of: datetime,
) -> None:
    reason, alias_count, pit_count, pit_ids = _model_identity_gap_diagnostic(
        conn,
        player_id=player_id,
        as_of=as_of,
    )
    print(
        "MODEL_IDENTITY_GAP "
        f"match_id={match_id} slot={slot} live_player_id={player_id} "
        f"reason={reason} alias_candidates={alias_count} pit_candidates={pit_count} "
        f"pit_candidate_ids={','.join(str(value) for value in pit_ids[:3]) or '-'} "
        "mapping_changed=0",
        flush=True,
    )


def _api_tennis_tournament_source_ids(
    conn: psycopg.Connection,
    *,
    tournament_id: int,
) -> tuple[str, ...]:
    """Return deterministic API-Tennis tournament ids for diagnostics only."""
    rows = conn.execute(
        """
        SELECT source_tournament_id
        FROM tournament_source_ids
        WHERE tournament_id = %s
          AND source_system = 'API_TENNIS'
        ORDER BY source_tournament_id
        """,
        (tournament_id,),
    ).fetchall()
    return tuple(dict.fromkeys(str(row[0]) for row in rows if row[0] is not None))


def _safe_log_text(value: object) -> str:
    return " ".join(str(value).replace("\n", " ").replace("\r", " ").split())[:120] or "-"


def _unanimous_latest_surface(
    rows: list[tuple[object, object]],
) -> tuple[str | None, bool]:
    """Return the latest PIT-visible season's surface when it is unanimous.

    Only used for an *exact* tournament identity (same ``tournament_id`` or exact
    ``canonical_name`` + scope). For an exact identity the latest season is the most
    recent authoritative surface even when an earlier season used a different surface
    (venues and surfaces do change). See ``_consistent_surface`` for the stricter rule
    required by the weaker normalized cross-identity fallback.
    """
    latest_year = max(int(row[0]) for row in rows)
    latest = [row for row in rows if int(row[0]) == latest_year]
    if any(row[1] is None for row in latest):
        return None, False
    surfaces = {str(row[1]) for row in latest}
    if len(surfaces) != 1:
        return None, False
    return next(iter(surfaces)), True


def _consistent_surface(
    rows: list[tuple[object, object]],
) -> tuple[str | None, bool]:
    """Require every PIT-visible historical surface to agree across all seasons.

    The normalized fallback may span multiple historical identities, so the latest
    season alone is not sufficient evidence. A single surface across every visible
    season (and every matched identity) is required; any conflict fails closed.
    """
    if any(row[1] is None for row in rows):
        return None, False
    surfaces = {str(row[1]) for row in rows}
    if len(surfaces) != 1:
        return None, False
    return next(iter(surfaces)), True


def _resolve_model_surface(
    conn: psycopg.Connection,
    *,
    tournament_id: int,
    canonical_name: str,
    tour_scope: str,
    season_year: int,
    live_surface: str | None,
    edition_surface: str | None,
    as_of: datetime,
    exclude_match_id: int | None = None,
) -> tuple[str | None, str]:
    """Resolve missing live surface from existing PIT-visible tournament history only.

    API-Tennis fixtures do not consistently carry court surface. We never invent one
    and do not make an extra provider call here. Authority order:

    1. the live match-version surface;
    2. the current tournament-edition surface;
    3. an exact historical tournament identity, using the latest PIT-visible season;
    4. a documented Challenger-suffixed historical identity, which must be fully
       surface-consistent across *every* PIT-visible season and matched identity.

    Every historical row is point-in-time filtered (``source_observed_at``/``as_of``);
    a surface discovered later can never leak backward. Conflicts and missing evidence
    fail closed.
    """
    if live_surface is not None:
        return live_surface, "LIVE"
    if edition_surface is not None:
        # ``tournament_editions.surface`` is mutable master data. A value whose
        # recorded edition update occurred after ``as_of`` cannot prove what
        # surface was knowable at a historical cutoff. When the edition row is
        # present, require its recorded update time to be at or before the
        # cutoff; callers that pass an explicit in-memory surface without a DB
        # edition row retain the legacy contract used by isolated tests.
        row = conn.execute(
            """
            SELECT te.updated_at
            FROM tournament_editions te
            WHERE te.tournament_id = %s
              AND te.season_year = %s
              AND te.surface::text = %s
            ORDER BY te.updated_at DESC
            LIMIT 1
            """,
            (tournament_id, season_year, edition_surface),
        ).fetchone()
        if row is None or row[0] is None or row[0] <= as_of:
            return edition_surface, "CURRENT_EDITION"

    from sports_edge_tennis.data.surface_consensus import (
        latest_season_consensus,
        load_latest_historical_surfaces,
    )

    exact_ids = [
        int(row[0])
        for row in conn.execute(
            """
            SELECT t_hist.tournament_id
            FROM tournaments t_hist
            WHERE t_hist.tournament_id = %s
               OR (t_hist.canonical_name = %s
                   AND t_hist.tour_scope::text = %s)
            """,
            (tournament_id, canonical_name, tour_scope),
        ).fetchall()
    ]
    rows = load_latest_historical_surfaces(
        conn,
        tournament_ids=exact_ids,
        season_year=season_year,
        as_of=as_of,
        exclude_match_id=exclude_match_id,
    )
    if rows:
        surface, outcome = latest_season_consensus(rows)
        if outcome != "OK":
            return None, "AMBIGUOUS_HISTORY"
        return surface, "HISTORICAL_TOURNAMENT"

    # Fallback: same tournament under a documented historical edition suffix. Require
    # the historical identity to be a distinct, non-live-corpus tournament in the same
    # scope, and require *every* PIT-visible historical season (across every matched
    # identity) to agree on one surface. Any historical surface change fails closed.
    target_identity = normalize_tournament_identity(canonical_name)
    if target_identity:
        candidate_rows = conn.execute(
            """
            SELECT DISTINCT t_hist.tournament_id, t_hist.canonical_name
            FROM tournaments t_hist
            JOIN tournament_source_ids tsi_hist
              ON tsi_hist.tournament_id = t_hist.tournament_id
             AND tsi_hist.source_system = 'SACKMANN'
            WHERE t_hist.tour_scope::text = %s
              AND t_hist.tournament_id <> %s
              AND t_hist.canonical_name <> %s
            """,
            (tour_scope, tournament_id, canonical_name),
        ).fetchall()
        matched_ids = sorted(
            int(candidate[0])
            for candidate in candidate_rows
            if normalize_tournament_identity(str(candidate[1])) == target_identity
        )
        if matched_ids:
            history_rows = load_latest_historical_surfaces(
                conn,
                tournament_ids=matched_ids,
                season_year=season_year,
                as_of=as_of,
                exclude_match_id=exclude_match_id,
            )
            if history_rows:
                surface, consistent = _consistent_surface(history_rows)
                if not consistent:
                    return None, "AMBIGUOUS_HISTORY"
                return surface, "HISTORICAL_TOURNAMENT_NORMALIZED"

    return None, "UNRESOLVED"


def resolve_target(
    conn: psycopg.Connection,
    *,
    match_id: int,
    as_of: datetime,
) -> ResolvedTargetV1:
    """Resolve the single latest PIT-visible match version for one target.

    PIT rule: source_observed_at <= as_of AND as_of <= as_of. ingested_at is
    never used as a model cutoff.
    """
    row = conn.execute(
        """
        SELECT
            mv.match_id,
            mv.match_version_id,
            mv.player_1_id,
            mv.player_2_id,
            mv.surface::text,
            te.surface::text,
            mv.tour_scope::text,
            mv.competition_tier::text,
            mv.round_code,
            mv.best_of_sets,
            mv.qualifying_flag,
            mv.match_status::text,
            t.tournament_id,
            t.canonical_name,
            te.season_year
        FROM match_versions mv
        JOIN matches m ON m.match_id = mv.match_id
        JOIN tournament_editions te ON te.tournament_edition_id = m.tournament_edition_id
        JOIN tournaments t ON t.tournament_id = te.tournament_id
        WHERE mv.match_id = %s
          AND mv.source_observed_at <= %s
          AND mv.as_of <= %s
        ORDER BY mv.as_of DESC, mv.source_observed_at DESC, mv.match_version_id DESC
        LIMIT 1
        """,
        (match_id, as_of, as_of),
    ).fetchone()

    if row is None:
        raise TargetResolutionError(
            f"match {match_id} has no PIT-visible match_version at as_of={as_of}"
        )

    (
        match_id,
        match_version_id,
        player_1_id,
        player_2_id,
        surface,
        edition_surface,
        tour_scope,
        competition_tier,
        round_code,
        best_of_sets,
        qualifying_flag,
        match_status,
        tournament_id,
        canonical_name,
        season_year,
    ) = row

    if match_status != "SCHEDULED":
        raise TargetResolutionError(
            f"match {match_id} latest PIT-visible status is {match_status}, not SCHEDULED"
        )

    model_player_1_id = _resolve_model_player_id(conn, player_id=player_1_id, as_of=as_of)
    model_player_2_id = _resolve_model_player_id(conn, player_id=player_2_id, as_of=as_of)
    if model_player_1_id == model_player_2_id:
        # Ambiguous/colliding bridges must never collapse a match to one player.
        model_player_1_id = player_1_id
        model_player_2_id = player_2_id

    player_1_status = _model_identity_status(
        conn,
        live_player_id=player_1_id,
        model_player_id=model_player_1_id,
    )
    player_2_status = _model_identity_status(
        conn,
        live_player_id=player_2_id,
        model_player_id=model_player_2_id,
    )
    print(
        "MODEL_IDENTITY "
        f"match_id={match_id} "
        f"p1_live={player_1_id} p1_model={model_player_1_id} p1_status={player_1_status} "
        f"p2_live={player_2_id} p2_model={model_player_2_id} p2_status={player_2_status}",
        flush=True,
    )
    if player_1_status == "LIVE_UNRESOLVED":
        _log_model_identity_gap(
            conn,
            match_id=int(match_id),
            slot="P1",
            player_id=int(player_1_id),
            as_of=as_of,
        )
    if player_2_status == "LIVE_UNRESOLVED":
        _log_model_identity_gap(
            conn,
            match_id=int(match_id),
            slot="P2",
            player_id=int(player_2_id),
            as_of=as_of,
        )

    model_surface, surface_status = _resolve_model_surface(
        conn,
        tournament_id=int(tournament_id),
        canonical_name=canonical_name,
        tour_scope=tour_scope,
        season_year=int(season_year),
        live_surface=surface,
        edition_surface=edition_surface,
        as_of=as_of,
        exclude_match_id=int(match_id),
    )
    print(
        "MODEL_SURFACE "
        f"match_id={match_id} live={surface or '-'} edition={edition_surface or '-'} "
        f"model={model_surface or '-'} status={surface_status}",
        flush=True,
    )
    if model_surface is None:
        api_tennis_source_ids = _api_tennis_tournament_source_ids(
            conn,
            tournament_id=int(tournament_id),
        )
        print(
            "SURFACE_RESOLUTION_GAP "
            f"match_id={match_id} tournament_id={tournament_id} "
            f"tournament=\"{_safe_log_text(canonical_name).replace(chr(34), chr(39))}\" "
            f"tour_scope={tour_scope} season={season_year} "
            f"api_tennis_source_ids={','.join(api_tennis_source_ids[:3]) or '-'} "
            f"api_tennis_source_id_count={len(api_tennis_source_ids)} "
            f"fallback_status={surface_status}",
            flush=True,
        )

    from sports_edge_tennis.data.agent2_history import normalize_tournament_alias

    return ResolvedTargetV1(
        match_id=match_id,
        match_version_id=match_version_id,
        player_1_id=model_player_1_id,
        player_2_id=model_player_2_id,
        surface=model_surface,
        tour_scope=tour_scope,
        competition_tier=competition_tier,
        round_code=round_code,
        best_of_sets=int(best_of_sets),
        qualifying_flag=bool(qualifying_flag),
        match_status=match_status,
        canonical_tournament_name=canonical_name,
        normalized_tournament_alias=normalize_tournament_alias(canonical_name),
        season_year=int(season_year),
    )


def resolve_targets(
    conn: psycopg.Connection,
    *,
    match_ids: tuple[int, ...],
    as_of: datetime,
) -> list[ResolvedTargetV1]:
    """Resolve every target in request order, preserving caller ordering."""
    return [resolve_target(conn, match_id=match_id, as_of=as_of) for match_id in match_ids]


def resolve_target_with_identity_provenance(
    conn: psycopg.Connection,
    *,
    match_id: int,
    as_of: datetime,
    target: ResolvedTargetV1 | None = None,
) -> tuple[ResolvedTargetV1, dict[int, ResolvedIdentity]]:
    """Resolve a target and freeze the exact identity decisions it used.

    The target resolution itself is unchanged (``resolve_target``). The extra
    provenance pass records which live player id mapped to which model player id,
    through which method/evidence, against which reference-state digest. It is only
    called when runtime provenance is requested or a target uses bridged IDs.
    """
    if target is None:
        target = resolve_target(conn, match_id=match_id, as_of=as_of)
    if target.match_id != match_id:
        raise TargetResolutionError("identity provenance target match differs")
    row = conn.execute(
        "SELECT player_1_id, player_2_id FROM match_versions WHERE match_version_id = %s",
        (target.match_version_id,),
    ).fetchone()
    if row is None:
        raise TargetResolutionError(
            f"match version {target.match_version_id} disappeared during target resolution"
        )
    resolved, _reference = resolve_with_provenance(
        conn,
        player_ids=(row[0], row[1]),
        as_of=as_of,
        reference_policy=model_identity.REFERENCE_POLICY_STRICT,
    )
    original = (int(row[0]), int(row[1]))
    actual = (target.player_1_id, target.player_2_id)
    mapped = tuple(resolved[pid].resolution.resolved_player_id for pid in original)
    if mapped != actual:
        # resolve_target deliberately falls back to the original ordered pair
        # when independent identity resolutions collapse to one model player.
        # Persist the actual fallback, not the rejected proposal.
        if mapped[0] != mapped[1] or actual != original:
            raise TargetResolutionError("identity provenance differs from resolved target")
        for pid in original:
            item = resolved[pid]
            if item.resolution.resolved_player_id != pid:
                resolved[pid] = replace(item, resolution=replace(
                    item.resolution, resolved_player_id=pid,
                    method=model_identity.METHOD_AMBIGUOUS,
                    evidence="model_identity_pair_collision_fallback",
                    matched_alias=None, bridge_event_id=None, visible_from=None,
                ))
    return target, resolved
