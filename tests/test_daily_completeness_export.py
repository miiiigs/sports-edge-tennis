from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from sports_edge_tennis.validation.daily_completeness import (
    VERSION,
    digest,
    export_day,
    export_window,
)
from tests.abstention_helpers import insert_match


DAY = date(2026, 12, 9)
CUTOFF = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)


def test_digest_is_order_independent_and_deterministic():
    a = {"b": 2, "a": 1}
    b = {"a": 1, "b": 2}
    assert digest(a) == digest(b)
    assert len(digest(a)) == 64


def test_export_day_fails_closed_on_naive_or_early_cutoff():
    with pytest.raises(ValueError, match="timezone"):
        export_day(None, day=DAY, cutoff=datetime(2026, 12, 10), generated_at=CUTOFF)
    with pytest.raises(ValueError, match="cutoff >= end of day"):
        export_day(None, day=DAY, cutoff=datetime(2026, 12, 9, 23, tzinfo=UTC),
                   generated_at=CUTOFF)
    with pytest.raises(ValueError, match="generated_at"):
        export_day(None, day=DAY, cutoff=CUTOFF,
                   generated_at=datetime(2026, 12, 9, 23, tzinfo=UTC))


def test_export_day_reports_internal_evidence_without_an_official_denominator(db):
    start = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
    insert_match(db, match_start_at=start, ingested_at=start)
    result = export_day(
        db,
        day=DAY,
        cutoff=CUTOFF,
        generated_at=datetime(2026, 12, 10, 0, 5, tzinfo=UTC),
    )

    assert result["version"] == VERSION
    assert result["day_utc"] == "2026-12-09"
    assert result["eligible"] == 1
    assert result["tours"]["ATP_MAIN"]["eligible"] == 1
    assert result["tours"]["CHALLENGER"]["eligible"] == 0
    assert result["official_eligible"] is None
    assert result["official_coverage"] is None
    assert result["independent_tournament_verification"] is None
    assert result["operational_acceptance"] is False
    assert result["provider_calls"] == 0
    assert result["database_writes"] == 0
    assert set(result["counts"]) == {
        "api_tennis_mapped", "oddspapi_mapped", "raw_observation_present",
        "persisted_valid_pair", "tournament_crosswalk_present",
        "complete_edition_window", "original_a1_issued",
    }
    # Nothing is inferred from stored absence.
    assert result["counts"]["api_tennis_mapped"] == 0
    assert result["missing_match_ids"]["api_tennis_mapped"] == [1]
    assert result["status"] == "INTERNAL_EVIDENCE_ONLY"


def test_export_window_is_deterministic_and_hashed(db):
    result = export_window(
        db,
        start_day=date(2026, 12, 8),
        end_day=date(2026, 12, 9),
        cutoff=CUTOFF,
        generated_at=datetime(2026, 12, 10, 0, 5, tzinfo=UTC),
    )
    assert len(result["days"]) == 2
    assert result["sha256"] == digest({k: v for k, v in result.items() if k != "sha256"})
    assert result["official_eligible"] is None
