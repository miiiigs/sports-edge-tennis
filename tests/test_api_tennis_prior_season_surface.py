from __future__ import annotations

from datetime import UTC, datetime

import psycopg

from sports_edge_tennis.live.api_tennis_fixture_compat import (
    enrich_api_tennis_fixture_surfaces,
)
from sports_edge_tennis.live.transport import TransportError


def _seed_tournament(
    db: psycopg.Connection,
    *,
    tournament_key: str,
    surfaces_by_year: dict[int, str | None],
) -> None:
    tournament_id = db.execute(
        """
        INSERT INTO tournaments (canonical_name, tour_scope, competition_tier)
        VALUES ('Surface Test', 'CHALLENGER', 'CHALLENGER')
        RETURNING tournament_id
        """
    ).fetchone()[0]
    db.execute(
        """
        INSERT INTO tournament_source_ids (
            tournament_id, source_system, source_tournament_id
        )
        VALUES (%s, 'API_TENNIS', %s)
        """,
        (tournament_id, tournament_key),
    )
    for year, surface in surfaces_by_year.items():
        db.execute(
            """
            INSERT INTO tournament_editions (
                tournament_id, season_year, edition_name, surface, start_date
            )
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                tournament_id,
                year,
                f'Surface Test {year}',
                surface,
                datetime(year, 9, 1, tzinfo=UTC).date(),
            ),
        )


def _fixture(
    tournament_key: str,
    *,
    tournament_name: str = 'Surface Test',
    event_type_type: str = 'Atp Challenger Singles',
) -> dict[str, object]:
    return {
        'event_key': 'surface-test-event',
        'tournament_key': tournament_key,
        'tournament_name': tournament_name,
        'event_type_type': event_type_type,
        'event_date': '2026-09-17',
        'event_time': '12:00',
        'event_surface': None,
    }


def test_successful_draw_without_surface_uses_unanimous_prior_seasons(
    db: psycopg.Connection,
):
    _seed_tournament(
        db,
        tournament_key='2706',
        surfaces_by_year={2024: 'HARD', 2025: 'HARD'},
    )

    def fetch_draw(api_key: str, tournament_key: str, season_year: int):
        assert (api_key, tournament_key, season_year) == ('KEY', '2706', 2026)
        return datetime(2026, 9, 17, 10, 0, tzinfo=UTC), {'tournament': {}}

    rows = enrich_api_tennis_fixture_surfaces(
        db,
        [_fixture('2706')],
        api_key='KEY',
        fetch_draw=fetch_draw,
    )

    assert rows[0]['surface'] == 'Hard'


def test_conflicting_prior_seasons_fail_closed_when_draw_has_no_surface(
    db: psycopg.Connection,
):
    _seed_tournament(
        db,
        tournament_key='2707',
        surfaces_by_year={2024: 'HARD', 2025: 'CLAY'},
    )

    rows = enrich_api_tennis_fixture_surfaces(
        db,
        [_fixture('2707')],
        api_key='KEY',
        fetch_draw=lambda *_args: (
            datetime(2026, 9, 17, 10, 0, tzinfo=UTC),
            {'tournament': {}},
        ),
    )

    assert rows[0].get('surface') is None


def test_draw_transport_failure_does_not_use_prior_season_fallback(
    db: psycopg.Connection,
):
    _seed_tournament(
        db,
        tournament_key='2708',
        surfaces_by_year={2024: 'HARD', 2025: 'HARD'},
    )

    def fetch_draw(*_args):
        raise TransportError('TIMEOUT', 'provider timed out')

    rows = enrich_api_tennis_fixture_surfaces(
        db,
        [_fixture('2708')],
        api_key='KEY',
        fetch_draw=fetch_draw,
    )

    assert rows[0].get('surface') is None


def test_davis_cup_never_inherits_prior_season_surface(
    db: psycopg.Connection,
    capsys,
):
    _seed_tournament(
        db,
        tournament_key='3447',
        surfaces_by_year={2024: 'HARD', 2025: 'HARD'},
    )

    rows = enrich_api_tennis_fixture_surfaces(
        db,
        [
            _fixture(
                '3447',
                tournament_name='ATP Davis Cup - World Group II',
                event_type_type='Atp Davis Cup Singles',
            )
        ],
        api_key='KEY',
        fetch_draw=lambda *_args: (
            datetime(2026, 9, 17, 10, 0, tzinfo=UTC),
            {'tournament': {}},
        ),
    )

    assert rows[0].get('surface') is None
    out = capsys.readouterr().out
    assert 'kind=DRAW_NO_SURFACE_TEAM_EVENT' in out


def test_davis_cup_accepts_explicit_current_draw_surface(
    db: psycopg.Connection,
):
    _seed_tournament(
        db,
        tournament_key='3445',
        surfaces_by_year={2024: 'CLAY', 2025: 'CLAY'},
    )

    rows = enrich_api_tennis_fixture_surfaces(
        db,
        [
            _fixture(
                '3445',
                tournament_name='ATP Davis Cup - World Group I',
                event_type_type='Atp Davis Cup Singles',
            )
        ],
        api_key='KEY',
        fetch_draw=lambda *_args: (
            datetime(2026, 9, 17, 10, 0, tzinfo=UTC),
            {'tournament': {'tournament_surface': 'Hard'}},
        ),
    )

    assert rows[0]['surface'] == 'Hard'


def test_conflicting_provider_prior_surface_never_calls_weaker_fallback(db, monkeypatch):
    from sports_edge_tennis.live import api_tennis_fixture_compat as compat
    _seed_tournament(db, tournament_key='2709', surfaces_by_year={2024:'HARD', 2025:'CLAY'})

    def forbidden(*args, **kwargs):
        raise AssertionError("conflicting stronger evidence must not fall through")

    monkeypatch.setattr(compat, "_stored_canonical_prior_surface", forbidden)
    assert compat._stored_api_tennis_prior_surface(
        db, tournament_key='2709', season_year=2026
    ) is None


def test_missing_provider_prior_surface_allows_existing_fallback(db, monkeypatch):
    from sports_edge_tennis.live import api_tennis_fixture_compat as compat
    monkeypatch.setattr(compat, "_stored_canonical_prior_surface", lambda *a, **k: "Hard")
    assert compat._stored_api_tennis_prior_surface(
        db, tournament_key='missing-provider-key', season_year=2026
    ) == "Hard"


def test_ambiguous_cross_source_anchor_is_not_chosen_by_limit_one():
    from sports_edge_tennis.live import api_tennis_fixture_compat as compat

    class Cursor:
        def fetchall(self):
            return [(1,"One","CHALLENGER"), (2,"Two","CHALLENGER")]

    class Conn:
        def execute(self, sql, params):
            assert "SELECT DISTINCT t.tournament_id" in sql
            return Cursor()

    assert compat._stored_canonical_prior_surface(
        Conn(), tournament_key='ambiguous', season_year=2026
    ) is None


def test_explicit_indoor_hard_aliases_in_draw_and_fixture_parser(db):
    from sports_edge_tennis.data.sources.api_tennis_live import _surface
    from sports_edge_tennis.live.api_tennis_fixture_compat import _normalize_surface
    for label in ("Hard", "Indoor Hard", "Hard (Indoor)"):
        calls=[]
        def fetch_draw(*args):
            calls.append(args)
            return datetime(2026,9,17,10,tzinfo=UTC), {"tournament":{"tournament_surface":label}}
        fixtures=[dict(_fixture("surface-alias-test"),event_key=f"synthetic-{i}") for i in range(4)]
        rows=enrich_api_tennis_fixture_surfaces(db,fixtures,api_key="synthetic",fetch_draw=fetch_draw)
        assert [row["surface"] for row in rows]==["Hard"]*4
        assert len(calls)==1
        assert _surface(label)=="HARD"
        assert _normalize_surface(label)=="Hard"
        direct=[dict(row,event_surface=label) for row in fixtures]
        def forbidden(*args):
            raise AssertionError("explicit supported surface must not need a draw request")
        result=enrich_api_tennis_fixture_surfaces(db,direct,api_key="synthetic",fetch_draw=forbidden)
        assert [row["event_surface"] for row in result]==[label]*4
    assert _normalize_surface("Indoor") is None
    assert _normalize_surface("Hard or Clay") is None
    assert _normalize_surface("Synthetic") is None


def test_mixed_event_prior_fallback_is_per_fixture_not_cache_order(db):
    _seed_tournament(db, tournament_key="mixed-scope", surfaces_by_year={2025:"HARD"})
    ordinary = dict(_fixture("mixed-scope"), event_key="ordinary")
    team = dict(_fixture("mixed-scope", tournament_name="ATP Davis Cup - World Group I",
                         event_type_type="Atp Davis Cup Singles"), event_key="team")
    for fixtures in ([ordinary,team],[team,ordinary]):
        calls=[]
        def draw(*args):
            calls.append(args)
            return datetime(2026,9,17,10,tzinfo=UTC), {"tournament":{}}
        result=enrich_api_tennis_fixture_surfaces(db,fixtures,api_key="synthetic",fetch_draw=draw)
        by_id={r["event_key"]:r for r in result}
        assert by_id["ordinary"]["surface"]=="Hard"
        assert by_id["team"].get("surface") is None
        assert len(calls)==1
        no_key=enrich_api_tennis_fixture_surfaces(db,fixtures,api_key=None,fetch_draw=draw)
        by_id={r["event_key"]:r for r in no_key}
        assert by_id["ordinary"]["surface"]=="Hard"
        assert by_id["team"].get("surface") is None
        assert len(calls)==1
