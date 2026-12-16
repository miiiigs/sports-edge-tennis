"""Independent same-event receipt regressions on a disposable migrated database."""

from copy import deepcopy
from types import SimpleNamespace
import pytest
from sports_edge_tennis.live.api_tennis_match_stats import prepare_stat_receipts
from datetime import date, timedelta
from tests.test_api_tennis_stats_backfill import (
    BACKFILL_AT,
    _fixture,
    _fetch,
    _seed_existing_match,
)
from sports_edge_tennis.live.api_tennis_stats_backfill import backfill_stats_chunk


def run(db, *fixtures, tick=0, **kwargs):
    day = date(2026, 9, 9)
    return backfill_stats_chunk(
        db,
        api_key="offline-test",
        start_date=day,
        end_date=day,
        fetch_window=_fetch(
            list(fixtures), received_at=BACKFILL_AT + timedelta(seconds=tick)
        ),
        **kwargs,
    )


def make(label):
    f = _fixture()
    if label == "reversed":
        f["first_player_key"], f["second_player_key"] = "p2", "p1"
        f["event_first_player"], f["event_second_player"] = "Player Two", "Player One"
        f["event_winner"], f["event_final_result"] = "Second Player", "0 - 2"
    elif label == "replaced":
        f["first_player_key"], f["second_player_key"] = "p3", "p4"
        for row in f["statistics"]:
            row["player_key"] = {"p1": "p3", "p2": "p4"}[row["player_key"]]
    elif label == "unresolved":
        f["first_player_key"], f["second_player_key"] = "u1", "u2"
        for row in f["statistics"]:
            row["player_key"] = {"p1": "u1", "p2": "u2"}[row["player_key"]]
    elif label == "live":
        f["event_status"] = "Playing"
        f["statistics"][2]["stat_won"] = 27
    elif label == "changed":
        f["statistics"][2]["stat_won"] = 27
    elif label == "one_side":
        f["statistics"][2]["stat_won"] = 22
        f["statistics"][2]["stat_total"] = 39
    elif label == "conflicting_stat":
        other = deepcopy(f["statistics"][2])
        other["stat_won"] = 27
        f["statistics"].append(other)
    elif label == "identical_stat":
        f["statistics"].append(deepcopy(f["statistics"][2]))
    elif label != "valid":
        raise ValueError(label)
    return f


def seed(db):
    _seed_existing_match(db)
    for key in ("p3", "p4"):
        (pid,) = db.execute(
            "insert into players (canonical_name) values (%s) returning player_id",
            (key,),
        ).fetchone()
        db.execute(
            "insert into player_source_ids (player_id,source_system,source_player_id) values (%s,'API_TENNIS',%s)",
            (pid, key),
        )


def read(db):
    return db.execute("""select mso.source_observed_at,k.source_player_id,mso.source_record_id,
        mso.first_serve_points_won + mso.second_serve_points_won,mso.service_points_played,mso.return_points_won
        from match_stat_observations mso left join player_source_ids k on k.player_id=mso.player_id and k.source_system='API_TENNIS'
        order by mso.match_stat_observation_id""").fetchall()


@pytest.mark.parametrize(
    "bad", ["replaced", "unresolved", "live", "changed", "reversed"]
)
@pytest.mark.parametrize("inverse", [False, True])
def test_ambiguous_raw_fixture_is_withheld_in_either_order(db, bad, inverse):
    seed(db)
    cases = [make("valid"), make(bad)]
    if inverse:
        cases.reverse()
    assert (
        "CONFLICTING_STAT_RECEIPTS" in run(db, *cases, dry_run=True).skip_reason_summary
    )
    outcome = run(db, *cases)
    assert outcome.inserted_stat_rows == 0
    assert "CONFLICTING_STAT_RECEIPTS" in outcome.skip_reason_summary
    assert read(db) == []


@pytest.mark.parametrize("bad", ["conflicting_stat", "identical_stat"])
@pytest.mark.parametrize("inverse", [False, True])
def test_individual_stat_repetitions_match_semantics(db, bad, inverse):
    seed(db)
    one = make(bad)
    if inverse:
        one["statistics"].reverse()
    result = run(db, one)
    assert result.inserted_stat_rows == (2 if bad == "identical_stat" else 0)


@pytest.mark.parametrize("case", ["valid", "reversed", "identical_stat"])
def test_legitimate_repetition_preserves_canonical_assignments(db, case):
    seed(db)
    a = make(case)
    other = deepcopy(a)
    other["statistics"].reverse()
    assert run(db, a, other).inserted_stat_rows == 2
    assert run(db, other, a, tick=1).existing_stat_rows == 2
    assert all(r[1] == r[2].split(":")[1] for r in read(db))


def test_unique_valid_change_preserves_existing_writer_behaviour(db):
    seed(db)
    assert [
        run(db, make(key), tick=i).inserted_stat_rows
        for i, key in enumerate(["valid", "changed"])
    ] == [2, 2]
    assert len(read(db)) == 4


def test_single_unmatched_ordered_binding_is_refused(db):
    seed(db)
    other = SimpleNamespace(
        source_match_id="990777", match_id=1, player_1_id=999, player_2_id=998
    )
    accepted, reasons = prepare_stat_receipts(db, [make("valid")], (other,))
    assert accepted == [] and reasons == {"STAT_SOURCE_ID_MISMATCH": 1}


def test_other_valid_match_survives_conflict_in_one_event(db):
    from sports_edge_tennis.data.sources.api_tennis_live import (
        ingest_api_tennis_source_a_fixtures,
    )
    from tests.test_api_tennis_stats_backfill import INGESTED_AT

    seed(db)
    different = make("valid")
    different.update(event_key="82344", event_date="2026-09-10")
    result = ingest_api_tennis_source_a_fixtures(
        db, [different], received_at=INGESTED_AT + timedelta(days=1)
    )
    assert result.rows_ingested == 1
    outcome = run(db, make("valid"), make("replaced"), different)
    assert outcome.inserted_stat_rows == 2
    assert outcome.eligible_stat_matches == 1
    assert all(
        r[2].startswith("82344:") and r[2].split(":")[1] == r[1] for r in read(db)
    )
