"""Bounded full run() rehearsal: native disposable DB, simulated HTTP only.

No provider request is made. The command's hard-coded genuine-supplier label is
retained as program output inside an explicitly synthetic outer observation;
it is never used as evidence that these invented supplier responses are real.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import hashlib
import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from threading import Event, Lock

import psycopg
import pytest

from sports_edge_tennis.live import genuine_bookmaker_verification as verification
from sports_edge_tennis.live import oddspapi
from sports_edge_tennis.live.oddspapi_ledger import OddspapiLedgerBinding, OddspapiLedgerConfig
from sports_edge_tennis.publication_control import halt_publication


def _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
              *, missing=False, unrelated_ledger_row=False,
              monthly_limit=5000, monthly_reserve=500, invoke_twice=False,
              prior_manifest_discoveries=0, legacy_unattributed_odds=0, max_attempts=4,
              prior_correlation_version="legacy", prior_discovery_failed=False,
              run_interceptor=None):
    now = datetime.now(UTC)
    start = now + timedelta(hours=3)
    freeze = now - timedelta(minutes=5)
    fixture = {
        "canonical_match_id": 4242, "canonical_match_version_id": 9001,
        "tournament_name": "Synthetic Report Challenger", "tour_scope": "CHALLENGER",
        "competition_tier": "CHALLENGER", "surface": "HARD", "round_code": "R32",
        "best_of_sets": 3, "scheduled_start_utc": start.isoformat(),
        "player_1_name": "Synthetic Report Alpha", "player_2_name": "Synthetic Report Beta",
        "player_1_canonical_id": 101, "player_2_canonical_id": 102,
        "api_tennis_match_id": "synthetic-report-api-1",
        "api_tennis_tournament_id": "synthetic-report-tour-1",
        "api_tennis_player_1_id": "synthetic-report-api-player-1",
        "api_tennis_player_2_id": "synthetic-report-api-player-2",
    }
    forecast = {"classification": "CONTROLLED_SYNTHETIC_LOCAL",
                "manager_consensus": [
                    {"match_id": 4242, "prediction_run_id": 100,
                     "manager_status": "NO_BET", "reason_code": "TWO_OR_MORE_ABSTENTIONS"},
                    {"match_id": 9999, "prediction_run_id": 999,
                     "manager_status": "CONSENSUS", "reason_code": "NONE"},
                ]}
    artifact = tmp_path / "synthetic_forecast.json"
    artifact.write_text(json.dumps(forecast))
    manifest = {
        "version": "FORWARD_BOOKMAKER_VERIFICATION_MANIFEST_V1",
        "authorization_reference": "SYNTHETIC_LOCAL_TEST_ONLY_NOT_EXTERNAL_AUTHORITY",
        "retention_reference": "SYNTHETIC_LOCAL_TEST_ONLY",
        "allowance_reference": "SYNTHETIC_LOCAL_LEDGER_ONLY",
        "allowance_observed_at": (now - timedelta(minutes=1)).isoformat(),
        "expires_at": (now + timedelta(minutes=40)).isoformat(),
        "authorized_ceiling": max_attempts, "configured_cycle_limit": 5, "max_attempts": max_attempts,
        "planned_requests": {"discovery": 1, "odds_by_bookmaker": 3, "total": 4},
        "selection_rule": "one invented frozen fixture; not a real eligible census",
        "frozen_at_utc": freeze.isoformat(), "fixture": fixture,
        "bookmakers": ["pinnacle+30", "1xbet", "bet365"],
        "expected_isolated_database": db.info.dbname,
        "forecast_evidence_path": str(artifact),
    }
    path = tmp_path / "synthetic_manifest.json"
    path.write_text(json.dumps(manifest))
    halt_publication(db, source="SYSTEM", reason="synthetic capture rehearsal; never enabled")
    prior_manifest_ids = []
    manifest_prefix = "forward-verification:v2:" if prior_correlation_version == "v2" else "forward-verification:"
    manifest_correlation = manifest_prefix + hashlib.sha256(path.read_bytes()).hexdigest()[:24]
    for _ in range(prior_manifest_discoveries):
        prior_binding = OddspapiLedgerBinding(
            conn=db, config=OddspapiLedgerConfig(), request_purpose="DISCOVERY",
            classification="SHADOW", correlation_id=manifest_correlation)
        prior_id = prior_binding.reserve(endpoint="synthetic-prior-discovery", now=now)
        prior_binding.record(prior_id, success=not prior_discovery_failed,
                             http_status=None if prior_discovery_failed else 200,
                             error_kind="TIMEOUT" if prior_discovery_failed else None)
        prior_manifest_ids.append(prior_id)
    legacy_unattributed_ids = []
    for i in range(legacy_unattributed_odds):
        legacy_binding = OddspapiLedgerBinding(
            conn=db, config=OddspapiLedgerConfig(), request_purpose="QUALIFICATION",
            classification="SHADOW", correlation_id="preissue:synthetic-legacy-cutoff")
        legacy_id = legacy_binding.reserve(endpoint="synthetic-prior-odds", bookmaker=str(i), now=now)
        legacy_binding.record(legacy_id, success=True, http_status=200)
        legacy_unattributed_ids.append(legacy_id)
    background_id = None
    if unrelated_ledger_row:
        binding = OddspapiLedgerBinding(
            conn=db, config=OddspapiLedgerConfig(), request_purpose="DISCOVERY",
            classification="SHADOW", correlation_id="unrelated-synthetic-prior-work")
        background_id = binding.reserve(endpoint="synthetic-unrelated-bookkeeping", now=now)
        binding.record(background_id, success=True, http_status=200)
    monkeypatch.setenv("TENNIS_DATABASE_URL", postgres_dsn)
    monkeypatch.setenv("DATABASE_URL", postgres_dsn)
    monkeypatch.setenv("ODDSPAPI_API_KEY", "synthetic-no-provider-access")
    monkeypatch.setenv("ODDSPAPI_MONTHLY_LIMIT", str(monthly_limit))
    monkeypatch.setenv("ODDSPAPI_MONTHLY_RESERVE", str(monthly_reserve))
    monkeypatch.setenv("ODDSPAPI_PER_CYCLE_LIMIT", "5")
    monkeypatch.setattr("time.sleep", lambda *args: None)

    event = {
        "fixtureId": "synthetic-report-provider-event-1", "sportId": 12,
        "tournamentId": 303, "participant1Id": "synthetic-report-provider-player-1",
        "participant2Id": "synthetic-report-provider-player-2",
        "participant1Name": fixture["player_1_name"],
        "participant2Name": fixture["player_2_name"],
        "startTime": start.isoformat(), "statusId": 0,
    }
    calls = []

    def forbidden_http(*args, **kwargs):
        raise AssertionError("No actual HTTP allowed in synthetic full-run rehearsal")

    def fake_get(url, *, params, timeout):
        endpoint = url.rsplit("/", 1)[-1]
        # Deliberately omit credentials and raw URLs from retained observations.
        calls.append({"endpoint": endpoint, "bookmaker": params.get("bookmaker")})
        if endpoint == "fixtures":
            body = [deepcopy(event)]
        elif endpoint == "odds-by-tournaments":
            if missing:
                body = []
            else:
                book = params["bookmaker"]
                prices = (1.95, 1.95) if book == "pinnacle+30" else (2.10, 1.80)
                old_change = (now - timedelta(hours=2)).isoformat()
                board = {"bookmakerIsActive": True, "suspended": False,
                         "markets": {"121": {"marketActive": True, "outcomes": {
                             key: {"players": {"0": {"active": True, "price": price,
                                  "changedAt": old_change, "bookmakerChangedAt": old_change}}}
                             for key, price in zip(("121", "122"), prices)
                         }}}}
                body = [{**deepcopy(event), "bookmakerOdds": {book: board}}]
        else:
            raise AssertionError("Unexpected endpoint in synthetic transport: " + endpoint)
        return SimpleNamespace(status_code=200, headers={}, json=lambda: body)

    monkeypatch.setattr(oddspapi.requests.sessions.Session, "request", forbidden_http)
    monkeypatch.setattr(oddspapi.requests, "get", fake_get)
    extra_observations = {}
    if run_interceptor is None:
        code, report = verification.run(path, tmp_path / "saved_reports")
    else:
        code, report, extra_observations = run_interceptor(path, tmp_path / "saved_reports", calls)
    first_invocation_call_count = len(calls)
    second_code, second_report = None, None
    if invoke_twice:
        second_code, second_report = verification.run(path, tmp_path / "second_saved_reports")
    with psycopg.connect(postgres_dsn, autocommit=True) as reader:
        counts = reader.execute("""SELECT
          (SELECT count(*) FROM oddspapi_request_ledger),
          (SELECT count(*) FROM raw_odds_observations),
          (SELECT count(*) FROM odds_snapshots),
          (SELECT count(*) FROM predictions),
          (SELECT count(*) FROM decisions),
          (SELECT count(*) FROM forward_delivery_events)""").fetchone()
        pending = reader.execute(
            "SELECT state, attempt_count, last_reason, evidence_sha256 FROM acquisition_pending"
        ).fetchall()
    fingerprints = {}
    for suffix in ("live.genuine_bookmaker_verification", "live.approved_preissue_collection",
                   "live.acquisition_pending", "live.oddspapi", "odds.service"):
        module = importlib.import_module("sports_edge_tennis." + suffix)
        file = Path(module.__file__).resolve()
        fingerprints[suffix] = {"path": str(file), "sha256": hashlib.sha256(file.read_bytes()).hexdigest()}
    observation = {
        "classification": "CONTROLLED_SYNTHETIC_LOCAL_FULL_RUN_REHEARSAL",
        "all_supplier_responses_invented": True, "actual_provider_requests": 0,
        "no_independent_receipt_or_custody_claim": True,
        "code": code, "report": report, "simulated_transport_calls": calls,
        "first_invocation_call_count": first_invocation_call_count,
        "second_code": second_code, "second_report": second_report,
        "prior_manifest_ledger_ids": prior_manifest_ids,
        "legacy_unattributed_ledger_ids": legacy_unattributed_ids,
        "database_counts_ledger_raw_odds_predictions_decisions_deliveries": counts,
        "pending_rows": pending, "unrelated_ledger_id": background_id,
        "source_fingerprints": fingerprints,
        "additional_observations": extra_observations,
    }
    record_property("synthetic_observation", json.dumps(observation, sort_keys=True, default=str))
    return observation


def _common(observation):
    report = observation["report"]
    assert observation["code"] == 0
    assert len(observation["simulated_transport_calls"]) == 4
    assert report["actual_request_consumption"]["attempt_cap_used"] == 4
    assert report["actual_request_consumption"]["attempt_cap_limit"] == 4
    assert report["collection"]["qualified"] == 0
    assert report["halt_preserved"] and report["zero_customer_publication"]
    assert observation["database_counts_ledger_raw_odds_predictions_decisions_deliveries"][3:] == (0, 0, 0)
    assert Path(report["report_path"]).is_file()
    return report


def test_full_command_complete_pair_capture_with_no_publication(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property)
    report = _common(observed)
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"][:3] == (4, 3, 6)
    assert report["status"] == "COMPLETED_GENUINE_SUPPLIER_VERIFICATION_CAPTURED_OR_WITHHELD"
    assert set(report["complete_two_sided_books"]) == {"pinnacle+30", "1xbet", "bet365"}
    assert report["pending_capture_state"]["state"] == "CAPTURED"
    assert report["offer_admissibility"]["status"] == "ADMISSIBLE"
    receipt = report["discovery"]["individual_fixture_receipt"]
    assert receipt["individual_fixture_receipt_available"] is False
    assert receipt["batch_receipt_available"] is True
    assert "no individual per-fixture" in receipt["receipt_scope"]
    row_hash = hashlib.sha256(json.dumps(
        receipt["provider_row"], sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()
    assert receipt["provider_row_sha256"] == row_hash
    assert report["identity_resolution"]["discovery_row_sha256"] == row_hash
    assert report["identity_resolution"]["batch_discovery_received_at_utc"] == receipt["batch_received_at_utc"]


def test_full_command_preserves_missing_books_as_withheld_case(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property, missing=True)
    report = _common(observed)
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"][:3] == (4, 0, 0)
    assert report["status"] == "COMPLETED_GENUINE_SUPPLIER_VERIFICATION_CAPTURED_OR_WITHHELD"
    assert report["complete_two_sided_books"] == []
    assert report["pending_capture_state"]["state"] == "PENDING"
    assert report["offer_admissibility"]["status"] != "ADMISSIBLE"
    assert all(v["status"] == "REQUESTED_BOOK_ABSENT" for v in report["book_evidence"].values())


def test_full_command_does_not_label_unrelated_imported_manager_original(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property)
    report = _common(observed)
    eligibility = report["eligibility_or_withholding_reason"]
    assert eligibility.get("original_forecast_manager_status") is None
    binding = report["forecast_evidence_binding"]
    assert binding["status"] == "UNVERIFIED_IMPORTED_ARTIFACT"
    assert binding["selected_manager"] is None
    assert not binding["first_issue_verified"] and not binding["independent_receipt_verified"]
    assert report["imported_forecast_evidence"]["manager_consensus"][-1]["match_id"] == 9999
    order = report["imported_forecast_row_order_diagnostic"]
    assert order["earliest_supplied_prediction_run_id"] == 100
    assert order["other_supplied_prediction_run_ids"] == [999]
    assert order["first_issue_verified"] is False
    assert order["used_for_referenced_manager_selection"] is False
    assert eligibility["original_first_issue_verified"] is False
    assert eligibility["referenced_forecast_manager_status"] is None


def test_full_command_request_consumption_excludes_unrelated_prior_ledger_row(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
                         unrelated_ledger_row=True)
    report = _common(observed)
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"][0] == 5
    assert observed["unrelated_ledger_id"] is not None
    assert report["preflight"]["isolated_ledger_month_used_before"] == 1
    assert report["actual_request_consumption"]["ledger_reserved_count"] == 4
    assert report["actual_request_consumption"]["discovery_requests"] == 1
    assert report["status"] == "COMPLETED_GENUINE_SUPPLIER_VERIFICATION_CAPTURED_OR_WITHHELD"


def test_full_command_subtracts_monthly_reserve_once_at_exact_budget_boundary(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
                         monthly_limit=7, monthly_reserve=3)
    report = _common(observed)
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"][:3] == (4, 3, 6)
    assert report["preflight"]["isolated_ledger_remaining_before"] == 4
    assert report["collection"]["provider_calls"] == 3
    assert report["pending_capture_state"]["state"] == "CAPTURED"
    assert 7 - observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"][0] == 3


def test_full_command_same_manifest_is_not_replayed_after_complete_capture(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
                         invoke_twice=True)
    assert observed["code"] == 0
    assert observed["first_invocation_call_count"] == 4
    assert observed["second_code"] == 2
    assert observed["second_report"]["status"] == "BLOCKED_MANIFEST_ALREADY_USED"
    assert len(observed["simulated_transport_calls"]) == 4
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"] == (4, 3, 6, 0, 0, 0)


def test_full_command_exhausted_discovery_allowance_does_not_make_another_request(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
                         prior_manifest_discoveries=5, max_attempts=5)
    assert observed["code"] == 2
    assert observed["simulated_transport_calls"] == []
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"] == (5, 0, 0, 0, 0, 0)


def test_full_command_legacy_discovery_only_attribution_does_not_guess_unused_allowance(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
                         prior_manifest_discoveries=1, legacy_unattributed_odds=3, max_attempts=5)
    assert observed["code"] == 2
    assert observed["simulated_transport_calls"] == []
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"] == (4, 0, 0, 0, 0, 0)


def test_full_command_v2_discovery_only_retry_preserves_remaining_five_request_ceiling(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
                         prior_manifest_discoveries=1, max_attempts=5,
                         prior_correlation_version="v2", prior_discovery_failed=True)
    report = _common(observed)
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"] == (5, 3, 6, 0, 0, 0)
    assert report["manifest_usage_before"]["prior_v2_manifest_attempts"] == 1
    assert report["manifest_usage_before"]["remaining_v2_manifest_attempts"] == 4
    assert report["actual_request_consumption"]["ledger_reserved_count"] == 4
    assert report["pending_capture_state"]["state"] == "CAPTURED"


@pytest.mark.parametrize("prior_count,ceiling", [(4, 4), (2, 5)])
def test_full_command_v2_retry_with_insufficient_complete_cohort_allowance_stops(
        db, postgres_dsn, tmp_path, monkeypatch, record_property, prior_count, ceiling):
    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
                         prior_manifest_discoveries=prior_count, max_attempts=ceiling,
                         prior_correlation_version="v2", prior_discovery_failed=True)
    assert observed["code"] == 2
    assert observed["simulated_transport_calls"] == []
    assert observed["report"]["status"] == "BLOCKED_REQUEST_CEILING"
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"] == (prior_count, 0, 0, 0, 0, 0)



def _test_manifest_lock_key(path):
    manifest_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    return int.from_bytes(hashlib.sha256(
        ("forward-verification-manifest:" + manifest_sha).encode("ascii")
    ).digest()[:8], "big", signed=True)


def _lock_available_from_independent_session(postgres_dsn, path):
    with psycopg.connect(postgres_dsn, autocommit=True) as reader:
        return bool(reader.execute(
            "SELECT pg_try_advisory_lock(%s::bigint)",
            (_test_manifest_lock_key(path),)).fetchone()[0])


def test_full_command_simultaneous_same_manifest_has_one_owner(
        db, postgres_dsn, tmp_path, monkeypatch, record_property):
    entered, release = Event(), Event()
    guard = Lock()
    discovery_entries, seed_entries = [], []
    real_discovery = verification.fetch_oddspapi_tennis_fixtures
    real_seed = verification._seed_fixture

    def counted_seed(*args, **kwargs):
        seed_entries.append(1)
        return real_seed(*args, **kwargs)

    def paused_first_discovery(*args, **kwargs):
        # Pause before native transport reserves any request-ledger row. Pausing
        # after reservation would mask this race behind the remaining-cap check.
        with guard:
            first = not discovery_entries
            discovery_entries.append(1)
        if first:
            entered.set()
            if not release.wait(10):
                raise AssertionError("Synthetic discovery pause timed out")
        return real_discovery(*args, **kwargs)

    monkeypatch.setattr(verification, "_seed_fixture", counted_seed)
    monkeypatch.setattr(verification, "fetch_oddspapi_tennis_fixtures", paused_first_discovery)

    def intercept(path, report_dir, calls):
        def snapshot():
            with psycopg.connect(postgres_dsn, autocommit=True) as reader:
                rows = reader.execute("""SELECT
                    (SELECT count(*) FROM players),
                    (SELECT count(*) FROM matches),
                    (SELECT count(*) FROM match_versions),
                    (SELECT count(*) FROM oddspapi_request_ledger)""").fetchone()
            return {"seed_calls": len(seed_entries), "transport_calls": len(calls),
                    "players_matches_versions_ledger": rows}

        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(verification.run, path, report_dir)
            try:
                if not entered.wait(10):
                    raise AssertionError("First synthetic invocation did not reach discovery")
                before = snapshot()
                available_while_first_running = _lock_available_from_independent_session(postgres_dsn, path)
                second_code, second_report = verification.run(path, report_dir / "contender")
                after = snapshot()
            finally:
                release.set()
            first_code, first_report = first.result(timeout=10)
        return first_code, first_report, {
            "contender_code": second_code, "contender_report": second_report,
            "before_contender": before, "after_contender": after,
            "lock_available_while_first_running": available_while_first_running,
            "lock_available_after_normal_completion": _lock_available_from_independent_session(postgres_dsn, path),
        }

    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
                         run_interceptor=intercept)
    extra = observed["additional_observations"]
    assert extra["contender_code"] == 2
    assert extra["contender_report"]["status"] == "BLOCKED_MANIFEST_ALREADY_RUNNING"
    assert extra["before_contender"] == extra["after_contender"]
    assert extra["after_contender"]["seed_calls"] == 1
    assert extra["after_contender"]["transport_calls"] == 0
    assert not extra["lock_available_while_first_running"]
    assert extra["lock_available_after_normal_completion"]
    _common(observed)
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"] == (4, 3, 6, 0, 0, 0)


@pytest.mark.parametrize("exit_mode", ["handled_return", "unexpected_exception"])
def test_full_command_manifest_session_lock_releases_on_seed_exit(
        db, postgres_dsn, tmp_path, monkeypatch, record_property, exit_mode):
    def intercept(path, report_dir, calls):
        available_during = []

        def synthetic_seed_exit(*args, **kwargs):
            available_during.append(_lock_available_from_independent_session(postgres_dsn, path))
            if exit_mode == "handled_return":
                raise FileExistsError("synthetic early-return control")
            raise RuntimeError("synthetic unexpected-exception control")

        monkeypatch.setattr(verification, "_seed_fixture", synthetic_seed_exit)
        if exit_mode == "handled_return":
            code, report = verification.run(path, report_dir)
        else:
            with pytest.raises(RuntimeError, match="synthetic unexpected-exception control"):
                verification.run(path, report_dir)
            code, report = None, {"status": "TEST_CAUGHT_EXPECTED_SYNTHETIC_EXCEPTION"}
        return code, report, {
            "exit_mode": exit_mode,
            "lock_available_during_seed_exit": available_during,
            "lock_available_after_exit": _lock_available_from_independent_session(postgres_dsn, path),
        }

    observed = _exercise(db, postgres_dsn, tmp_path, monkeypatch, record_property,
                         run_interceptor=intercept)
    extra = observed["additional_observations"]
    assert extra["lock_available_during_seed_exit"] == [False]
    assert extra["lock_available_after_exit"]
    assert observed["simulated_transport_calls"] == []
    assert observed["database_counts_ledger_raw_odds_predictions_decisions_deliveries"] == (0, 0, 0, 0, 0, 0)
    if exit_mode == "handled_return":
        assert observed["code"] == 2
        assert observed["report"]["status"] == "BLOCKED_FIXTURE_ALREADY_SEEDED"


@pytest.mark.parametrize("scheduled_start,expected_year", [
    ("2026-12-29T12:00:00Z", 2026), ("2027-01-03T12:00:00Z", 2027)])
def test_seeded_fixture_edition_uses_scheduled_calendar_year(db, record_property, scheduled_start, expected_year):
    fixture = {
        "tournament_name": "Synthetic Calendar Challenger", "tour_scope": "CHALLENGER",
        "competition_tier": "CHALLENGER", "surface": "HARD", "round_code": "R32",
        "best_of_sets": 3, "scheduled_start_utc": scheduled_start,
        "player_1_name": "Synthetic Calendar Alpha", "player_2_name": "Synthetic Calendar Beta",
        "api_tennis_match_id": "synthetic-calendar-match",
        "api_tennis_tournament_id": "synthetic-calendar-tour",
        "api_tennis_player_1_id": "synthetic-calendar-player-1",
        "api_tennis_player_2_id": "synthetic-calendar-player-2",
    }
    seeded = verification._seed_fixture(db, {"fixture": fixture}, seed_time=datetime(2026, 12, 14, tzinfo=UTC))
    row = db.execute(
        "SELECT season_year, edition_name, start_date, end_date FROM tournament_editions "
        "WHERE tournament_edition_id=%s", (seeded["edition_id"],)).fetchone()
    repeated = verification._seed_fixture(db, {"fixture": fixture}, seed_time=datetime(2026, 12, 14, tzinfo=UTC))
    record_property("synthetic_observation", json.dumps({
        "classification": "CONTROLLED_SYNTHETIC_LOCAL_CALENDAR_REHEARSAL",
        "actual_provider_requests": 0, "scheduled_start_utc": scheduled_start,
        "expected_year": expected_year, "native_edition_row": row,
        "repeat_seed_same_fixture": repeated == seeded,
    }, default=str, sort_keys=True))
    assert row[0] == expected_year
    assert row[1] == f"Synthetic Calendar Challenger {expected_year}"
    assert row[2].year == row[3].year == expected_year
    assert repeated == seeded
