from datetime import UTC, datetime, timedelta
import pytest

from sports_edge_tennis.validation.independent_acquisition_census import (
    FIELDS, census, summarize,
)

def row(i, **updates):
    return {"match_id":i, **dict.fromkeys(FIELDS, False), **updates}

def test_no_bets_does_not_mean_acquisition_complete():
    result = summarize([row(1, api_tennis_mapped=True), row(2, api_tennis_mapped=True)])
    assert result["internal_eligible"] == 2
    assert result["counts"]["persisted_valid_pair"] == 0
    assert result["missing_match_ids"]["persisted_valid_pair"] == [1,2]
    assert result["official_coverage"] is None
    assert result["original_time_qualified"] is None
    assert not result["operational_acceptance"]

def test_mapping_and_prices_do_not_imply_strict_qualification():
    result = summarize([row(1, **dict.fromkeys(FIELDS, True))])
    assert result["counts"]["persisted_valid_pair"] == 1
    assert result["verified_orientation"] is None
    assert result["independent_tournament_verification"] is None
    assert result["original_time_qualified"] is None

def test_empty_and_duplicate_and_missing_evidence():
    assert summarize([])["internal_rates"]["api_tennis_mapped"] is None
    with pytest.raises(ValueError, match="duplicate"):
        summarize([row(1),row(1)])
    with pytest.raises(ValueError, match="boolean"):
        summarize([row(1, api_tennis_mapped=None)])
    with pytest.raises(ValueError, match="lacks raw"):
        summarize([row(1, persisted_valid_pair=True)])

def test_postgres_census_executes_against_real_schema(db):
    now = datetime.now(UTC)
    result = census(db, cutoff=now, start=now, end=now+timedelta(days=14))
    assert result["internal_eligible"] == len(result["fixtures"])
    assert result["provider_calls"] == 0
    assert result["original_time_qualified"] is None
