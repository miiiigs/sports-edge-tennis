"""Synthetic format contradictions raised in the 11 December independent review."""
from datetime import UTC, datetime

import pytest
from sports_edge_tennis.data.sources.api_tennis_live import ApiTennisSourceAError
from sports_edge_tennis.live.sportradar_fixtures import SportradarFixtureError, parse_summary
from tests.test_ao_2027_format_readiness import _parse
from tests.test_sportradar_fixtures import _summary


@pytest.mark.parametrize('name', ['Aus Open', 'Australian-Open', 'ATP Australian–Open', 'AUS_OPEN'])
def test_ao_like_names_must_be_reviewed(name):
    with pytest.raises(ApiTennisSourceAError, match='ao_2027_unverified_tournament_alias'):
        _parse(tournament_name=name)


@pytest.mark.parametrize('primary,secondary', [
    ('Brisbane','Australian Open'), ('Australian Open','Brisbane'),
    ('Ordinary ATP Event','Australian-Open'), ('Brisbane','Aus Open'),
])
def test_contradictory_tournament_labels_block_before_generic_routing(primary, secondary):
    with pytest.raises(ApiTennisSourceAError, match='ao_2027_unverified_tournament_alias'):
        _parse(tournament_name=primary, event_tournament_name=secondary)


def test_both_reviewed_titles_are_compatible():
    assert _parse(tournament_name='ATP Australian Open',event_tournament_name='Australian Open').best_of_sets==5


@pytest.mark.parametrize('supplied', [5.9, '5.1', True, 4, 'NaN'])
def test_noncanonical_length_does_not_replace_scoring_evidence(supplied):
    with pytest.raises(ApiTennisSourceAError, match='ao_2027_match_format_conflict'):
        _parse(event_best_of_sets=supplied)


@pytest.mark.parametrize('supplied',[5,' 5 ',5.0,'05','+5'])
def test_exact_five_retained(supplied):
    assert _parse(best_of_sets=supplied).best_of_sets == 5


def test_disagreeing_surface_fields_quarantined():
    with pytest.raises(ApiTennisSourceAError,match='ao_2027_surface_conflict'):
        _parse(surface='Hard',event_surface='Clay')


@pytest.mark.parametrize('label, code, day', [
    ('qualifying round 2', 'R128', '19'), ('1/64-finals', 'QF', '19'),
    ('Q2','Q1','13'), ('Qualifying', 'R128', '19'),
])
def test_provider_stage_conflict(label,code,day):
    with pytest.raises(ApiTennisSourceAError, match='ao_2027_round_conflict'):
        _parse(round=code,event_date=f'2027-01-{day}',tournament_round=f'Australian Open - {label}')


def test_qualifying_final_can_be_generic_final():
    assert _parse(round='Q3',tournament_round='Australian Open - Final',event_date='2027-01-14').best_of_sets==3


@pytest.mark.parametrize('utc_date, utc_time, round_code, allow',[
    ('2027-01-16','12:59','R128',False), ('2027-01-16','13:00','R128',True),
    ('2027-01-31','12:59','F',True), ('2027-01-31','13:00','F',False),
    ('2027-01-10','12:59','Q1',False), ('2027-01-10','13:00','Q1',True),
    ('2027-01-16','12:59','Q3',True), ('2027-01-16','13:00','Q3',False),
    ('2026-12-31','13:00','R128',False), ('2027-07-14','01:00','QF',False),
])
def test_official_provisional_window_uses_melbourne_local_date(utc_date,utc_time,round_code,allow):
    fields=dict(event_date=utc_date,event_time=utc_time,round=round_code)
    if allow:
        assert _parse(**fields).best_of_sets== (3 if round_code.startswith('Q') and round_code!='QF' else 5)
    else:
        with pytest.raises(ApiTennisSourceAError,match='ao_2027_outside_announced_draw_window'):
            _parse(**fields)


@pytest.mark.parametrize('name,length,err',[('Australian-Open',None,'ao_2027_unverified_match_format'),('Aus Open',None,'ao_2027_unverified_match_format'),('Australian Open',5.9,'invalid_best_of_sets')])
def test_secondary_feed_cannot_promote_an_incomplete_format(name,length,err):
    raw=_summary(level='grand_slam',competition_name=name,category_name='ATP')
    raw['sport_event']['start_time']='2027-01-19T13:00:00Z'
    raw['sport_event']['sport_event_context']['mode']={'best_of':length}
    with pytest.raises(SportradarFixtureError,match=err):
        parse_summary(raw,received_at=datetime(2026,12,10,tzinfo=UTC))


def test_tournament_round_header_can_flag_a_conflict():
    with pytest.raises(ApiTennisSourceAError, match="ao_2027_unverified_tournament_alias"):
        _parse(tournament_name="Brisbane", tournament_round="Australian Open - 1/64-finals")


@pytest.mark.parametrize("with_neighbours",[(), ("Semi-finals",), ("Semi-finals","Quarter-finals")])
def test_qualifying_final_requires_stage_independent_of_partial_batch(with_neighbours):
    from sports_edge_tennis.live.api_tennis_fixture_compat import normalize_api_tennis_fixture_rounds

    def row(label):
        return {"tournament_name": "Australian Open", "tournament_key": "test-key",
                "event_date": "2027-01-13", "event_qualification": "1",
                "tournament_round": f"Australian Open - {label}"}

    rows = normalize_api_tennis_fixture_rounds([row("Final"), *(row(label) for label in with_neighbours)])
    assert all(fixture.get("round_code") is None for fixture in rows)
    verified = normalize_api_tennis_fixture_rounds([row("qualifying round 3")])
    assert verified[0]["round_code"] == "Q3"


@pytest.mark.parametrize("header", ["Brisbane", "Aus Open"])
def test_other_or_unreviewed_round_header_cannot_confirm_main_draw(header):
    with pytest.raises(ApiTennisSourceAError, match="ao_2027_unverified_tournament_alias"):
        _parse(tournament_name="Australian Open", tournament_round=f"{header} - 1/64-finals")


@pytest.mark.parametrize("raw_round", ["ATP Australian Open - 1/64-finals", "1/64-finals"])
def test_compatible_header_or_unqualified_round_is_supported(raw_round):
    assert _parse(tournament_name="Australian Open", tournament_round=raw_round).best_of_sets == 5
