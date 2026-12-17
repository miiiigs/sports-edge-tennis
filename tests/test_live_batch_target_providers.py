from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from types import SimpleNamespace

import sports_edge_tennis.live.batch as batch
from sports_edge_tennis.live.oddspapi_reconciliation import (
    OddspapiCanonicalCandidate,
    OddspapiEventResolution,
)


class _Conn:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _Connect:
    def __call__(self, *args, **kwargs):
        return _Conn()


class _NoopLedger:
    def __init__(self, *args, **kwargs):
        self.before_attempt = kwargs.get("before_attempt")

    def reserve(self, *args, **kwargs):
        if self.before_attempt is not None:
            self.before_attempt()
        return 1

    def record(self, *args, **kwargs):
        return None


def _live_result():
    return SimpleNamespace(
        slate_date="2026-09-19",
        status="LIVE_MVP_SUCCESS",
        fixture_count=1,
        fixture_rows_seen=1,
        fixture_rows_ingested=1,
        fixture_rows_rejected=0,
        fixture_rejection_reasons=(),
        target_count=1,
        manager_consensus_count=1,
        pinnapi_requests=0,
        prediction_run_id=60,
    )


def _oddspapi_row():
    return {
        "fixtureId": "id1200000000000001",
        "participant1Id": 101,
        "participant2Id": 202,
        "participant1Name": "Carlos Alcaraz",
        "participant2Name": "Jannik Sinner",
        "sportId": 12,
        "tournamentId": 303,
        "startTime": "2026-09-19T14:00:00Z",
        "hasOdds": True,
        "externalProviders": {"betradarId": 12345},
        "bookmakerOdds": {},
    }


@pytest.mark.parametrize("pending_review", [False, True])
def test_target_mode_uses_only_sportradar_and_oddspapi(monkeypatch, tmp_path, pending_review):
    guard_calls = []
    def guard():
        guard_calls.append("before_attempt")
    authority = SimpleNamespace(
        data_mode=batch.TARGET_DATA_MODE,
        odds_mode=batch.TARGET_ODDS_MODE,
    )
    monkeypatch.setattr(batch, "load_provider_authority", lambda env: authority)
    monkeypatch.setattr(batch, "assert_cutover_ready", lambda conn, env: authority)
    monkeypatch.setattr(batch.psycopg, "connect", _Connect())

    secrets = {
        "SPORTRADAR_TENNIS_API_KEY": "sr-key",
        "ODDSPAPI_API_KEY": "odds-key",
        "API_TENNIS_API_KEY": "legacy-api-tennis",
        "PINNAPI_KEY": "legacy-pinnapi",
    }
    monkeypatch.setattr(batch, "load_secret", lambda name: secrets.get(name))
    monkeypatch.setattr(batch, "OddspapiLedgerBinding", _NoopLedger)

    live_calls = []

    def fake_live(**kwargs):
        live_calls.append(kwargs)
        return _live_result()

    monkeypatch.setattr(batch, "run_live_mvp", fake_live)
    monkeypatch.setattr(batch, "_load_manager_reason_counts", lambda *a, **k: ())

    price_calls = []

    def fake_price_slate(*args, **kwargs):
        price_calls.append(kwargs)
        return (10,)

    monkeypatch.setattr(
        batch,
        "load_price_scanner_candidate_match_ids",
        fake_price_slate,
    )

    def legacy_call_forbidden(*args, **kwargs):
        raise AssertionError("legacy provider call executed in target mode")

    monkeypatch.setattr(batch, "fetch_api_tennis_odds", legacy_call_forbidden)
    monkeypatch.setattr(batch, "fetch_pinnapi_board", legacy_call_forbidden)
    monkeypatch.setattr(
        batch,
        "normalize_pinnapi_board_for_matches",
        legacy_call_forbidden,
    )

    odds_received = datetime(2026, 9, 19, 12, 30, tzinfo=UTC)
    discovery_calls = []

    def fake_discovery(key, **kwargs):
        discovery_calls.append((key, kwargs))
        kwargs["ledger"].reserve(endpoint="synthetic discovery")
        return odds_received, [_oddspapi_row()]

    monkeypatch.setattr(
        batch,
        "fetch_oddspapi_tennis_fixtures",
        fake_discovery,
    )
    # Manager consensus gating: one consensus match with a cold identity cache.
    monkeypatch.setattr(
        batch,
        "_load_manager_consensus_context",
        lambda conn, run_ids: [
            {
                "match_id": 1,
                "sportradar_event_id": "sr:sport_event:12345",
                "betradar_id": "12345",
                "scheduled_start": datetime(2026, 9, 19, 14, tzinfo=UTC),
            }
        ],
    )
    monkeypatch.setattr(
        batch,
        "partition_cached_identities",
        lambda conn, candidates, now: ({}, [1]),
    )
    cached_identities = []
    monkeypatch.setattr(
        batch,
        "upsert_cached_identity",
        lambda conn, identity: cached_identities.append(identity),
    )
    monkeypatch.setattr(
        batch,
        "reconcile_oddspapi_event",
        lambda conn, **kwargs: OddspapiEventResolution(
            "EXACT",
            1,
            OddspapiCanonicalCandidate(
                match_id=1,
                match_version_id=10,
                canonical_player_1_id=11,
                canonical_player_2_id=22,
                canonical_player_1_name="A",
                canonical_player_2_name="B",
                provider_orientation="DIRECT",
                start_delta_minutes=0,
            ),
            1,
            "BETRADAR_ID",
        ),
    )

    board_calls = []

    def fake_board(key, **kwargs):
        board_calls.append((key, kwargs))
        kwargs["ledger"].reserve(endpoint="synthetic qualification")
        return odds_received, [_oddspapi_row()], 1

    monkeypatch.setattr(
        batch,
        "fetch_oddspapi_tennis_odds_for_books",
        fake_board,
    )

    ingest_calls = []

    def fake_oddspapi_ingest(conn, **kwargs):
        ingest_calls.append(kwargs)
        return SimpleNamespace(
            candidate_matches=1,
            provider_events_seen=1,
            exact_events=1,
            existing_events=0,
            unmatched_events=0,
            ambiguous_events=0,
            conflict_events=0,
            normalized_quotes=6,
            unknown_bookmaker_groups=0,
            unknown_participant_groups=0,
        )

    monkeypatch.setattr(
        batch,
        "ingest_oddspapi_tennis_odds",
        fake_oddspapi_ingest,
    )
    monkeypatch.setattr(
        batch,
        "ensure_market_policy_version_v2",
        lambda conn: SimpleNamespace(
            market_policy_version_id=77,
            odds_max_staleness_minutes=15,
        ),
    )
    monkeypatch.setattr(
        batch,
        "evaluate_and_persist_market_slate",
        lambda *a, **k: SimpleNamespace(
            status="PERSISTED",
            new_decision_count=1,
            qualified_bet_count=0,
        ),
    )
    monkeypatch.setattr(batch, "_load_market_reason_counts", lambda *a, **k: ())
    monkeypatch.setattr(batch, "scan_type_b_value_signals", lambda *a, **k: ())
    monkeypatch.setattr(
        batch,
        "persist_type_b_scan",
        lambda *a, **k: SimpleNamespace(
            scan_run_id=1,
            inserted_signal_count=0,
            persisted_signal_count=0,
        ),
    )
    monkeypatch.setattr(batch, "consecutive_zero_signal_days", lambda *a, **k: 0)
    monkeypatch.setattr(batch, "activation_from_env", lambda: None)

    if pending_review:
        # Exercise the real private runner entrypoint, using a mocked provider
        # and DB here; durable behavior is covered by the separate PG suite.
        def forbidden(*args, **kwargs):
            raise AssertionError("commercial stage ran in pending review")
        for name in ("ensure_market_policy_version_v2",
                     "evaluate_and_persist_market_slate", "scan_type_b_value_signals",
                     "persist_type_b_scan"):
            monkeypatch.setattr(batch, name, forbidden)
        args = SimpleNamespace(start_date=date(2026,9,19), days=1,
                               dsn="postgresql://example", artifacts_dir=str(tmp_path))
        summaries = []
        from contextlib import contextmanager
        class ReviewOwner:
            books=batch.ODDSPAPI_PLAN_BOOKMAKERS
            @contextmanager
            def locked_writer(self):
                yield None
            tokens={book:1 for book in books}
            def before_attempt(self):
                guard()
            def persist_held_observations(self, **kwargs):
                assert kwargs.pop('response_id')
                return fake_oddspapi_ingest(None, **kwargs)
        monkeypatch.setattr(batch,'ReviewPendingAcquisition',ReviewOwner)
        monkeypatch.setattr(batch,'ingest_oddspapi_tennis_odds',forbidden)
        assert batch._run_batch(args, summaries.append,pending_review_before_attempt=guard)==2
        assert not guard_calls and not ingest_calls and not live_calls
        with monkeypatch.context() as patch:
            patch.setenv("RAILWAY_ENVIRONMENT_NAME","production")
            assert batch._run_batch(args, summaries.append,pending_review_owner=ReviewOwner())==2
        assert not guard_calls and not live_calls
        rc = batch._run_batch(args, summaries.append,pending_review_owner=ReviewOwner())
        assert guard_calls == ["before_attempt", "before_attempt"]
        assert summaries[-1]["targets"] == 1
        assert summaries[-1]["bets"] == 0
        assert summaries[-1]["type_b_value_signals"] == 0
    else:
        rc = batch.main(
            [
                "--start-date",
                "2026-09-19",
                "--days",
                "1",
                "--dsn",
                "postgresql://example",
                "--artifacts-dir",
                str(tmp_path),
            ]
        )
        assert not guard_calls

    assert rc == 0
    assert len(live_calls) == 1
    assert live_calls[0]["api_tennis_key"] == "sr-key"
    assert live_calls[0]["fetch_fixtures"] is batch.fetch_sportradar_fixture_rows
    assert live_calls[0]["ingest_fixtures"] is batch.ingest_sportradar_fixture_rows
    assert live_calls[0]["pinnapi_key"] is None
    assert price_calls[0]["source_systems"] == ("SPORTRADAR",)
    assert discovery_calls[0][0] == "odds-key"
    assert discovery_calls[0][1]["bookmakers"] is None
    assert board_calls[0][0] == "odds-key"
    assert board_calls[0][1]["tournament_ids"] == (303,)
    assert board_calls[0][1]["bookmakers"] == (
        "pinnacle+30",
        "1xbet",
        "bet365",
    )
    assert ingest_calls[0]["candidate_match_ids"] == (10,)
    assert ingest_calls[0]["received_at"] == odds_received
    assert len(cached_identities) == 1
    assert cached_identities[0].resolved_at == odds_received
    assert cached_identities[0].last_verified_at == odds_received


def test_target_mode_zero_consensus_makes_no_oddspapi_calls(monkeypatch, tmp_path):
    authority = SimpleNamespace(
        data_mode=batch.TARGET_DATA_MODE,
        odds_mode=batch.TARGET_ODDS_MODE,
    )
    monkeypatch.setattr(batch, "load_provider_authority", lambda env: authority)
    monkeypatch.setattr(batch, "assert_cutover_ready", lambda conn, env: authority)
    monkeypatch.setattr(batch.psycopg, "connect", _Connect())
    secrets = {
        "SPORTRADAR_TENNIS_API_KEY": "sr-key",
        "ODDSPAPI_API_KEY": "odds-key",
        "API_TENNIS_API_KEY": "legacy-api-tennis",
        "PINNAPI_KEY": "legacy-pinnapi",
    }
    monkeypatch.setattr(batch, "load_secret", lambda name: secrets.get(name))
    monkeypatch.setattr(batch, "OddspapiLedgerBinding", _NoopLedger)
    monkeypatch.setattr(batch, "run_live_mvp", lambda **kwargs: _live_result())
    monkeypatch.setattr(batch, "_load_manager_reason_counts", lambda *a, **k: ())
    monkeypatch.setattr(
        batch, "load_price_scanner_candidate_match_ids", lambda *a, **k: (10,)
    )
    monkeypatch.setattr(batch, "_load_manager_consensus_context", lambda conn, run_ids: [])
    discovery_calls = []
    monkeypatch.setattr(
        batch,
        "fetch_oddspapi_tennis_fixtures",
        lambda *a, **k: discovery_calls.append((a, k)) or (datetime(2026, 9, 19, 12, tzinfo=UTC), []),
    )
    board_calls = []
    monkeypatch.setattr(
        batch,
        "fetch_oddspapi_tennis_odds_for_books",
        lambda *a, **k: board_calls.append((a, k)) or (datetime(2026, 9, 19, 12, tzinfo=UTC), [], 0),
    )
    monkeypatch.setattr(
        batch,
        "ensure_market_policy_version_v2",
        lambda conn: SimpleNamespace(
            market_policy_version_id=77, odds_max_staleness_minutes=15
        ),
    )
    monkeypatch.setattr(
        batch,
        "evaluate_and_persist_market_slate",
        lambda *a, **k: SimpleNamespace(
            status="PERSISTED", new_decision_count=1, qualified_bet_count=0
        ),
    )
    monkeypatch.setattr(batch, "_load_market_reason_counts", lambda *a, **k: ())
    monkeypatch.setattr(batch, "scan_type_b_value_signals", lambda *a, **k: ())
    monkeypatch.setattr(
        batch,
        "persist_type_b_scan",
        lambda *a, **k: SimpleNamespace(
            scan_run_id=1, inserted_signal_count=0, persisted_signal_count=0
        ),
    )
    monkeypatch.setattr(batch, "consecutive_zero_signal_days", lambda *a, **k: 0)
    monkeypatch.setattr(batch, "activation_from_env", lambda: None)

    rc = batch.main(
        [
            "--start-date",
            "2026-09-19",
            "--days",
            "1",
            "--dsn",
            "postgresql://example",
            "--artifacts-dir",
            str(tmp_path),
        ]
    )

    assert rc == 0
    assert discovery_calls == []
    assert board_calls == []


@pytest.mark.parametrize("busy_slate", [False, True])
@pytest.mark.parametrize("omit_warm", [False, True])
def test_target_mode_warm_identity_cache_skips_discovery(monkeypatch, tmp_path, busy_slate, omit_warm):
    authority = SimpleNamespace(
        data_mode=batch.TARGET_DATA_MODE,
        odds_mode=batch.TARGET_ODDS_MODE,
    )
    monkeypatch.setattr(batch, "load_provider_authority", lambda env: authority)
    monkeypatch.setattr(batch, "assert_cutover_ready", lambda conn, env: authority)
    monkeypatch.setattr(batch.psycopg, "connect", _Connect())
    secrets = {
        "SPORTRADAR_TENNIS_API_KEY": "sr-key",
        "ODDSPAPI_API_KEY": "odds-key",
        "API_TENNIS_API_KEY": "legacy-api-tennis",
        "PINNAPI_KEY": "legacy-pinnapi",
    }
    monkeypatch.setattr(batch, "load_secret", lambda name: secrets.get(name))
    monkeypatch.setattr(batch, "OddspapiLedgerBinding", _NoopLedger)
    monkeypatch.setattr(batch, "run_live_mvp", lambda **kwargs: _live_result())
    monkeypatch.setattr(batch, "_load_manager_reason_counts", lambda *a, **k: ())
    monkeypatch.setattr(
        batch, "load_price_scanner_candidate_match_ids", lambda *a, **k: (10,)
    )
    monkeypatch.setattr(
        batch,
        "_load_manager_consensus_context",
        lambda conn, run_ids: [
            {
                "match_id": 1,
                "sportradar_event_id": "sr:sport_event:12345",
                "betradar_id": "12345",
                "scheduled_start": datetime(2026, 9, 19, 14, tzinfo=UTC),
            }
        ],
    )
    monkeypatch.setattr(
        batch,
        "partition_cached_identities",
        lambda conn, candidates, now: (
            {
                i: SimpleNamespace(
                    oddspapi_tournament_id=303+i-1,
                    oddspapi_event_id=("id1200000000000001" if i == 1 else f"warm-{i}"),
                    canonical_match_id=i, resolution_status="EXACT",
                )
                for i in range(1, 7 if busy_slate else 2)
            },
            [],
        ),
    )
    discovery_calls = []
    monkeypatch.setattr(
        batch,
        "fetch_oddspapi_tennis_fixtures",
        lambda *a, **k: discovery_calls.append(1)
        or (datetime(2026, 9, 19, 12, tzinfo=UTC), []),
    )
    board_calls = []
    def fetch_board(*a, **k):
        board_calls.append(k)
        receipt = datetime(2026, 9, 19, 12, tzinfo=UTC)
        if omit_warm:
            # One nonempty successful scope for the requested tournaments,
            # but no requested warm fixture appears in the returned board.
            k["metadata_out"].update(
                requested_bookmakers=["pinnacle+30"],
                successful_requests=[dict(bookmaker="pinnacle+30",
                    tournament_ids=list(k["tournament_ids"]),
                    received_at=receipt.isoformat(), row_count=1)],
            )
            return receipt, [{"fixtureId": "unrelated"}], 1
        return receipt, [_oddspapi_row()], 1
    monkeypatch.setattr(batch, "fetch_oddspapi_tennis_odds_for_books", fetch_board)
    ingest_calls = []

    def fake_oddspapi_ingest(conn, **kwargs):
        ingest_calls.append(kwargs)
        return SimpleNamespace(
            candidate_matches=1,
            provider_events_seen=1,
            exact_events=0,
            existing_events=1,
            unmatched_events=0,
            ambiguous_events=0,
            conflict_events=0,
            normalized_quotes=0 if omit_warm else 6,
            warm_omission_holds=len(kwargs.get("warm_omission_holds", ())),
            unknown_bookmaker_groups=0,
            unknown_participant_groups=0,
        )

    monkeypatch.setattr(batch, "ingest_oddspapi_tennis_odds", fake_oddspapi_ingest)
    monkeypatch.setattr(
        batch,
        "ensure_market_policy_version_v2",
        lambda conn: SimpleNamespace(
            market_policy_version_id=77, odds_max_staleness_minutes=15
        ),
    )
    monkeypatch.setattr(
        batch,
        "evaluate_and_persist_market_slate",
        lambda *a, **k: SimpleNamespace(
            status="PERSISTED", new_decision_count=1, qualified_bet_count=0
        ),
    )
    monkeypatch.setattr(batch, "_load_market_reason_counts", lambda *a, **k: ())
    monkeypatch.setattr(batch, "scan_type_b_value_signals", lambda *a, **k: ())
    monkeypatch.setattr(
        batch,
        "persist_type_b_scan",
        lambda *a, **k: SimpleNamespace(
            scan_run_id=1, inserted_signal_count=0, persisted_signal_count=0
        ),
    )
    monkeypatch.setattr(batch, "consecutive_zero_signal_days", lambda *a, **k: 0)
    monkeypatch.setattr(batch, "activation_from_env", lambda: None)

    rc = batch.main(
        [
            "--start-date",
            "2026-09-19",
            "--days",
            "1",
            "--dsn",
            "postgresql://example",
            "--artifacts-dir",
            str(tmp_path),
        ]
    )

    assert rc == 0
    assert discovery_calls == []
    assert len(board_calls)==1
    if busy_slate:
        assert len(board_calls[0]["tournament_ids"])==5
        assert set(board_calls[0]["tournament_ids"])<=set(range(303,309))
        assert board_calls[0]["fallback_budget"]==2
    else:
        assert board_calls[0]["tournament_ids"] == (303,)
    # Warm-cache cycle: discovery is skipped, but the qualified board odds must
    # still reach ingestion.
    assert len(ingest_calls) == 1
    if omit_warm:
        assert ingest_calls[0]["payload_rows"] == []
        holds = ingest_calls[0]["warm_omission_holds"]
        assert {h.tournament_id for h in holds} == set(board_calls[0]["tournament_ids"])
        assert all(h.bookmaker == "pinnacle+30" for h in holds)
    else:
        assert ingest_calls[0]["payload_rows"], "warm-cache board rows were discarded"
        assert ingest_calls[0]["payload_rows"][0]["fixtureId"] == "id1200000000000001"


def test_acquisition_correlation_is_unique_per_invocation_and_binds_run_scope():
    first = batch._new_acquisition_correlation_id(date(2026,12,8), [61,60,60])
    second = batch._new_acquisition_correlation_id(date(2026,12,8), [60,61])
    assert first.startswith("live:2026-12-08:60,61:")
    assert second.startswith("live:2026-12-08:60,61:")
    assert first != second
    assert batch._new_acquisition_correlation_id(date(2026,12,8), []).startswith(
        "live:2026-12-08:none:")
