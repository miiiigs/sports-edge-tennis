"""Runner-level automated acquisition rehearsal.

Drives the real ``run_live_mvp`` entry point twice, with the acquisition runtime
installed on its ``preissue_collect`` hook and an isolated simulated supplier:

cycle 1 - fixture ingestion, forecast, Manager, no supplier price -> durable
          pending for the next cycle;
restart - a new connection and a new process-level call;
cycle 2 - the supplier now returns a compatible two-sided pair, which the runtime
          persists; the market evaluator then decides and the publication gate
          runs.

No manual decision rows, no direct publication of a hand-built decision, no
supplier traffic.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "ops" / "validation"))

import ao_integrated_acceptance_20261213 as ao  # noqa: E402
import private_operational_journey_20261214 as journey  # noqa: E402

from sports_edge_tennis.live.acquisition_runtime import (  # noqa: E402
    AcquisitionRuntimeConfig,
    build_preissue_collector,
)
from sports_edge_tennis.live.orchestrator import run_live_mvp  # noqa: E402

NOW = datetime.now(UTC)
# Australian Open tier is required by Agent 2 for this corpus; the acquisition
# horizon is widened for the rehearsal only, and the most recent completed match
# is three days old so the six-week-absence Veto cannot fire.
AO_DAY = date(2027, 1, 18)
FIXTURE_TIME = NOW - timedelta(hours=1)
REHEARSAL_HORIZON = timedelta(days=400)
BOOK = "SIM_BOOK"
SHARP = ("REHEARSAL_REF", "PINNACLE")

# A deliberately decisive profile so the Manager clears the market probability
# floor without any threshold change.
STRONG = {"a": {"serve": 39, "return": 31}, "b": {"serve": 27, "return": 14},
          "filler": {"serve": 30, "return": 20}, "a_wins": True, "b_wins": False}


def _recent_match(conn, *, player, opponent, start, serve, ret) -> None:
    """One recent completed match so the 6-week-absence veto cannot fire."""
    edition = ao._fetchval(
        conn, "SELECT tournament_edition_id FROM tournament_editions "
              "ORDER BY tournament_edition_id LIMIT 1")
    match = ao._fetchval(
        conn, "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
        (edition,))
    conn.execute(
        """INSERT INTO match_versions (match_id, player_1_id, player_2_id, match_start_at,
                  tour_scope, competition_tier, surface, round_code, best_of_sets,
                  qualifying_flag, match_status, source_observed_at, as_of)
           VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'GRAND_SLAM', 'HARD', 'R16', 5, FALSE,
                   'COMPLETED', %s, %s)""",
        (match, player, opponent, start, start, start))
    now = datetime.now(UTC)
    conn.execute(
        """INSERT INTO match_result_observations (match_id, outcome_status, winner_side,
                  source_observed_at, as_of) VALUES (%s, 'COMPLETED', 1, %s, %s)""",
        (match, start, now))
    bundle = ao.StatBundle(
        match_id=match, player_1_id=player, player_2_id=opponent,
        player_1=ao._line(serve, 60, ret), player_2=ao._line(27, 60, 14),
        source_system="API_TENNIS", source_record_id=f"acq-recent-{player}",
        source_observed_at=start, as_of=start,
        order_basis=ao.OrderBasis.SOURCE_REVISION, source_revision=1)
    result = ao.admit_completed_stat_bundle(conn, bundle)
    assert result.accepted, result


def _seed_corpus(conn, *, player_a: int, player_b: int) -> None:
    """Tier-matched historical corpus plus one recent match per player.

    The target fixture is a near-term outdoor hard-court event, so its tier is
    ATP_TOUR. Agent 2 only scores against compatible history, and the Veto refuses
    a return from a six-week absence; both are satisfied by legitimate inputs.
    """
    now = datetime.now(UTC)
    edition = ao._fetchval(conn, "SELECT tournament_edition_id FROM tournament_editions "
                                 "ORDER BY tournament_edition_id LIMIT 1")
    fillers = [ao._fetchval(conn, "INSERT INTO players (canonical_name) VALUES (%s) "
                                  "RETURNING player_id", (f"AcqFill{i}",)) for i in range(4)]
    for player, opponent, serve, ret in ((player_a, fillers[0], 39, 31),
                                         (player_b, fillers[1], 27, 14)):
        for index in range(6):
            start = now - timedelta(days=70 + index)
            match = ao._fetchval(
                conn, "INSERT INTO matches (tournament_edition_id) VALUES (%s) "
                      "RETURNING match_id", (edition,))
            conn.execute(
                """INSERT INTO match_versions (match_id, player_1_id, player_2_id,
                          match_start_at, tour_scope, competition_tier, surface, round_code,
                          best_of_sets, qualifying_flag, match_status, source_observed_at, as_of)
                   VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'GRAND_SLAM', 'HARD', 'R32', 3, FALSE,
                           'COMPLETED', %s, %s)""",
                (match, player, fillers[2 + index % 2], start, start, start))
            conn.execute(
                """INSERT INTO match_result_observations (match_id, outcome_status, winner_side,
                          source_observed_at, as_of) VALUES (%s, 'COMPLETED', 1, %s, %s)""",
                (match, start, now))
            bundle = ao.StatBundle(
                match_id=match, player_1_id=player, player_2_id=fillers[2 + index % 2],
                player_1=ao._line(serve, 60, ret), player_2=ao._line(28, 60, 16),
                source_system="API_TENNIS", source_record_id=f"acq-hist-{player}-{index}",
                source_observed_at=start, as_of=start,
                order_basis=ao.OrderBasis.SOURCE_REVISION, source_revision=1)
            result = ao.admit_completed_stat_bundle(conn, bundle)
            assert result.accepted, result
        recent = now - timedelta(days=3)
        match = ao._fetchval(
            conn, "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
            (edition,))
        conn.execute(
            """INSERT INTO match_versions (match_id, player_1_id, player_2_id, match_start_at,
                      tour_scope, competition_tier, surface, round_code, best_of_sets,
                      qualifying_flag, match_status, source_observed_at, as_of)
               VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'GRAND_SLAM', 'HARD', 'R32', 3, FALSE,
                       'COMPLETED', %s, %s)""",
            (match, player, fillers[0 if player == player_b else 1], recent, recent, recent))
        conn.execute(
            """INSERT INTO match_result_observations (match_id, outcome_status, winner_side,
                      source_observed_at, as_of) VALUES (%s, 'COMPLETED', 1, %s, %s)""",
            (match, recent, now))
        bundle = ao.StatBundle(
            match_id=match, player_1_id=player,
            player_2_id=fillers[0 if player == player_b else 1],
            player_1=ao._line(serve, 60, ret), player_2=ao._line(28, 60, 16),
            source_system="API_TENNIS", source_record_id=f"acq-recent-{player}",
            source_observed_at=recent, as_of=recent,
            order_basis=ao.OrderBasis.SOURCE_REVISION, source_revision=1)
        assert ao.admit_completed_stat_bundle(conn, bundle).accepted


def _fixture() -> dict:
    return {
        "event_key": "acq-ao-2027-1",
        "tournament_key": "acq-ao",
        "first_player_key": "acq-p1",
        "second_player_key": "acq-p2",
        "event_first_player": "Acq One",
        "event_second_player": "Acq Two",
        "tournament_name": "Australian Open",
        "event_type_type": "ATP Singles",
        "event_status": "Not Started",
        "event_date": AO_DAY.isoformat(),
        "event_time": "10:00",
        "surface": "Hard",
        "round": "R128",
    }


class SimulatedSupplier:
    """Isolated supplier. First call returns nothing; later calls return a pair."""

    def __init__(self):
        self.prices_available = False
        self.identity_calls = 0
        self.price_calls = 0

    def resolve_identity(self, match_id):
        self.identity_calls += 1
        return {"provider_event_id": f"sim-{match_id}"}

    def fetch_prices(self, match_id, identity):
        self.price_calls += 1
        if not self.prices_available:
            return ()
        return (("PLAYER_1", "2.05"), ("PLAYER_2", "1.90"))


def _persist_capture(conn, result) -> None:
    """Odds writer used by the runtime. Stores exactly what the supplier returned."""
    for selection, price in result.prices:
        conn.execute(
            """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                      market_type, selection_type, decimal_price, market_status,
                      source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
               VALUES (%s, 'ODDSPAPI', %s, 'MATCH_WINNER', %s, %s, 'OPEN', %s, %s, %s, %s,
                       'SYNTHETIC')""",
            (result.match_id, BOOK, selection, Decimal(price),
             f"acq-{result.match_id}-{result.completed_at.isoformat()}", result.completed_at,
             result.completed_at, result.completed_at))


def _pending(conn, result) -> None:
    """Durable pending marker: the attempt is recorded and no capture exists."""
    conn.execute(
        """INSERT INTO data_health_checks
               (source_system, dataset_name, checked_at, freshness_state,
                unmatched_count, error_count, status, notes)
           VALUES ('ODDSPAPI', 'acquisition_pending', %s, 'UNKNOWN', 0, 0, 'WARNING', %s)""",
        (result.completed_at, f"match_id={result.match_id} reason={result.reason}"))


def _cycle(dsn: str, *, supplier, persist, pending, artifacts: Path, slate_date: date) -> dict:
    """One run_live_mvp cycle on a fresh connection (process restart boundary)."""
    config = AcquisitionRuntimeConfig(enabled=True, horizon=REHEARSAL_HORIZON)
    collector = build_preissue_collector(
        config=config, client=supplier, persist_capture=persist, record_pending=pending,
        log=lambda message: None)
    def _diagnosed(connection, match_ids, cutoff):
        try:
            return collector(connection, match_ids, cutoff)
        except Exception as exc:  # diagnostic: the orchestrator swallows this
            import traceback
            traceback.print_exc()
            print(f"PREISSUE_DIAGNOSTIC {type(exc).__name__}: {exc}", flush=True)
            raise

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        result = run_live_mvp(
            conn,
            slate_date=slate_date,
            api_tennis_key="simulated",
            pinnapi_key=None,
            preflight=lambda connection: None,
            fetch_fixtures=lambda key, day: (FIXTURE_TIME, [_fixture()]),
            artifacts_dir=artifacts,
            preissue_collect=_diagnosed,
            clock=lambda: datetime.now(UTC),
        )
        return {"result_code": getattr(result, "result_code", str(result)),
                "prediction_run_id": getattr(result, "prediction_run_id", None),
                "manager_consensus_count": getattr(result, "manager_consensus_count", None),
                "notes": list(getattr(result, "notes", ()) or ())}


def run(dsn: str, *, sink_dir: Path) -> dict:
    journey._build_schema(dsn)
    report: dict = {"schema": "automated_acquisition_rehearsal_v1",
                    "fixture_day": AO_DAY.isoformat()}

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        for agent, config in ((ao.AGENT_1, ao.A1_CONFIG), (ao.AGENT_2, ao.A2_CONFIG),
                              (ao.AGENT_3, ao.A3_CONFIG)):
            ao._seed_agent_config(conn, agent, config)
        conn.execute(
            """INSERT INTO publication_control_events (action, source, actor, reason, created_at)
               VALUES ('ENABLE','OPERATOR','acq-rehearsal','isolated acquisition rehearsal',%s)""",
            (FIXTURE_TIME,))

    # Ingest once so the fixture and its players exist, then seed the historical
    # corpus the agents consume. The cycles re-ingest idempotently.
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        ingest = ao.ingest_api_tennis_source_a_fixtures(conn, [_fixture()], received_at=FIXTURE_TIME)
        assert ingest.status == "COMPLETED", ingest
        match_id = ingest.matches[0].match_id
        players = conn.execute(
            """SELECT player_1_id, player_2_id FROM match_versions
               WHERE match_id=%s ORDER BY as_of DESC LIMIT 1""", (match_id,)).fetchone()
        ao._seed_history(conn, player_a=players[0], player_b=players[1], profile=STRONG)
        recent = datetime.now(UTC) - timedelta(days=3)
        edition = ao._fetchval(conn, "SELECT tournament_edition_id FROM tournament_editions "
                                     "ORDER BY tournament_edition_id LIMIT 1")
        for player, serve, ret, name in ((players[0], 39, 31, "RA"),
                                         (players[1], 27, 14, "RB")):
            opponent = ao._fetchval(conn, "INSERT INTO players (canonical_name) VALUES (%s) "
                                          "RETURNING player_id", (f"AcqRecent{name}",))
            match = ao._fetchval(conn, "INSERT INTO matches (tournament_edition_id) VALUES (%s) "
                                       "RETURNING match_id", (edition,))
            conn.execute(
                """INSERT INTO match_versions (match_id, player_1_id, player_2_id, match_start_at,
                          tour_scope, competition_tier, surface, round_code, best_of_sets,
                          qualifying_flag, match_status, source_observed_at, as_of)
                   VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'GRAND_SLAM', 'HARD', 'R32', 5, FALSE,
                           'COMPLETED', %s, %s)""",
                (match, player, opponent, recent, recent, recent))
            conn.execute(
                """INSERT INTO match_result_observations (match_id, outcome_status, winner_side,
                          source_observed_at, as_of) VALUES (%s, 'COMPLETED', 1, %s, %s)""",
                (match, recent, datetime.now(UTC)))
            bundle = ao.StatBundle(
                match_id=match, player_1_id=player, player_2_id=opponent,
                player_1=ao._line(serve, 60, ret), player_2=ao._line(28, 60, 16),
                source_system="API_TENNIS", source_record_id=f"acq-recent-{player}",
                source_observed_at=recent, as_of=recent,
                order_basis=ao.OrderBasis.SOURCE_REVISION, source_revision=1)
            assert ao.admit_completed_stat_bundle(conn, bundle).accepted

    supplier = SimulatedSupplier()
    artifacts = sink_dir / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)

    cycle1 = _cycle(dsn, supplier=supplier, persist=_persist_capture, pending=_pending,
                    artifacts=artifacts, slate_date=AO_DAY)
    report["cycle_1"] = cycle1
    report["cycle_1"]["supplier_price_calls"] = supplier.price_calls

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        report["match_id"] = match_id
        pending_rows = conn.execute(
            "SELECT count(*) FROM data_health_checks "
            "WHERE dataset_name='acquisition_pending'"
        ).fetchone()[0]
        offers_1 = conn.execute("SELECT count(*) FROM odds_snapshots").fetchone()[0]
        report["cycle_1"]["durable_pending_rows"] = pending_rows
        report["cycle_1"]["odds_snapshots"] = offers_1

    # Restart: new connection, new cycle, supplier now has the price.
    supplier.prices_available = True
    cycle2 = _cycle(dsn, supplier=supplier, persist=_persist_capture, pending=_pending,
                    artifacts=artifacts, slate_date=AO_DAY)
    report["cycle_2"] = cycle2
    report["cycle_2"]["supplier_price_calls"] = supplier.price_calls

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        report["cycle_2"]["odds_snapshots"] = conn.execute(
            "SELECT count(*) FROM odds_snapshots").fetchone()[0]
        manager = conn.execute(
            """SELECT manager_status::text, selected_side, consensus_probability
               FROM manager_consensus_results ORDER BY manager_consensus_result_id DESC
               LIMIT 1""").fetchone()
        report["manager"] = {"status": manager[0], "side": manager[1],
                             "probability": str(manager[2]) if manager[2] else None}

        # Fresh evaluation by the real Market service on the captured pair, then
        # the real publication boundary.
        from sports_edge_tennis.market import SharpReferenceSpec, evaluate_and_persist_market_slate
        from sports_edge_tennis.publication import PublicationError, publish_new_bet_decision

        now = datetime.now(UTC)
        for selection, price in (("PLAYER_1", "1.80"), ("PLAYER_2", "2.10")):
            conn.execute(
                """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                          market_type, selection_type, decimal_price, market_status,
                          source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
                   VALUES (%s, 'SHARP', 'PINNACLE', 'MATCH_WINNER', %s, %s, 'OPEN',
                           'acq-sharp', %s, %s, %s, 'SYNTHETIC')""",
                (match_id, selection, Decimal(price), now, now, now))
        policy_id = conn.execute(
            """INSERT INTO market_policy_versions (policy_key, policy_version,
                      atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
                      long_price_min_edge_pct, default_devig_method,
                      sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled,
                      odds_two_sided_required)
               VALUES ('ACQ', 'v1', 0.05, 0.08, 4.0, 0.08, 'POWER', 'PINNACLE_SHARP', 30,
                       FALSE, TRUE) RETURNING market_policy_version_id""").fetchone()[0]
        outcome = evaluate_and_persist_market_slate(
            conn, prediction_run_id=cycle2["prediction_run_id"],
            market_policy_version_id=policy_id, decision_as_of=now,
            market_execution_now=now,
            sharp_reference=SharpReferenceSpec("SHARP", "PINNACLE"))
        decision = conn.execute(
            """SELECT decision_id, decision_status::text, reason_code::text, selection_side,
                      market_decimal_price, published_at
               FROM decisions ORDER BY decision_id DESC LIMIT 1""").fetchone()
        report["market"] = {"new_decisions": outcome.new_decision_count,
                            "qualified": outcome.qualified_bet_count,
                            "status": decision[1], "reason": decision[2],
                            "side": decision[3],
                            "price": str(decision[4]) if decision[4] is not None else None}
        if decision[1] == "BET":
            published_at = publish_new_bet_decision(
                conn, decision_id=decision[0], published_at=now + timedelta(minutes=1))
            report["publication"] = {"published_at": published_at.isoformat()}
            from sports_edge_tennis.dashboard.read_model import get_issued_market_decisions
            picks = get_issued_market_decisions(conn, AO_DAY)
            report["visibility"] = {
                "customer_visible": [m for m in picks if picks[m].published_at is not None],
                "withheld": [m for m in picks if picks[m].published_at is None]}
        else:
            report["publication"] = {"withheld": True, "reason": decision[2]}

        # --- persistent private delivery through the real outbox -------------
        if decision[1] == "BET":
            from sports_edge_tennis.validation.forward_evidence_outbox import (
                claim_delivery, confirm_delivery)
            from sports_edge_tennis.validation.isolated_delivery_sink import IsolatedDeliverySink

            payload = json.dumps({"match_id": match_id, "decision_id": decision[0]},
                                 sort_keys=True).encode()
            conn.execute(
                """INSERT INTO forward_experiment_freezes
                       (experiment_version, freeze_bytes, freeze_sha256)
                   VALUES ('acq-rehearsal', %s, encode(sha256(%s), 'hex'))
                   ON CONFLICT DO NOTHING""", (b"{}", b"{}"))
            conn.execute(
                """INSERT INTO forward_originals
                       (experiment_version, match_id, prediction_run_id, payload,
                        payload_sha256, issued_at)
                   VALUES ('acq-rehearsal', %s, %s, %s, encode(sha256(%s), 'hex'), %s)
                   ON CONFLICT DO NOTHING""",
                (match_id, cycle2["prediction_run_id"], payload, payload, now))
            conn.execute(
                """INSERT INTO forward_delivery_events
                       (experiment_version, match_id, channel, state)
                   VALUES ('acq-rehearsal', %s, 'TELEGRAM', 'PENDING')""", (match_id,))
            claimed, sha = claim_delivery(conn, "acq-rehearsal", match_id, "TELEGRAM")
            sink = IsolatedDeliverySink(sink_dir / "delivery")
            receipt = sink.deliver(payload=claimed, identifiers={
                "fixture_id": str(match_id), "decision_id": str(decision[0]),
                "offer_id": f"{BOOK}:{match_id}:MATCH_WINNER:{decision[3]}"})
            confirm_delivery(conn, "acq-rehearsal", match_id, "TELEGRAM",
                             state="DELIVERED", evidence=receipt["message_id"])
            states = [r[0] for r in conn.execute(
                """SELECT state FROM forward_delivery_events
                   WHERE experiment_version='acq-rehearsal' AND channel='TELEGRAM'
                   ORDER BY event_id""").fetchall()]
            report["delivery"] = {"states": states, "messages": len(sink.receipts()),
                                  "duplicates": sink.duplicate_message_ids(),
                                  "payload_sha256": sha}

            # --- settlement and reporting ------------------------------------
            result_at = now + timedelta(hours=5)
            conn.execute(
                """INSERT INTO match_result_observations (match_id, outcome_status, winner_side,
                          sets_won_player_1, sets_won_player_2, games_won_player_1,
                          games_won_player_2, scoreline_text, source_observed_at, as_of, ingested_at)
                   VALUES (%s, 'COMPLETED', %s, 3, 1, 18, 12, '6-4 6-4 3-6 6-4', %s, %s, %s)""",
                (match_id, decision[3], result_at, result_at, result_at))
            from sports_edge_tennis.settlement import settle_type_a_match_winner_decisions
            first_settle = settle_type_a_match_winner_decisions(
                conn, settled_at=result_at + timedelta(hours=1))
            second_settle = settle_type_a_match_winner_decisions(
                conn, settled_at=result_at + timedelta(hours=2))
            status = conn.execute(
                "SELECT settlement_status::text FROM decision_settlements WHERE decision_id=%s",
                (decision[0],)).fetchone()[0]
            report["settlement"] = {"status": status,
                                    "first_inserted": first_settle.inserted,
                                    "second_inserted": second_settle.inserted}
            report["reporting"] = {
                "bet_decisions": conn.execute(
                    "SELECT count(*) FROM decisions WHERE decision_status='BET'").fetchone()[0],
                "published": conn.execute(
                    "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL").fetchone()[0],
                "settled": conn.execute(
                    "SELECT count(*) FROM decision_settlements").fetchone()[0]}

    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--sink-dir", required=True)
    args = parser.parse_args(argv)
    dsn = os.environ.get("REHEARSAL_DATABASE_URL")
    if not dsn:
        parser.error("REHEARSAL_DATABASE_URL required")
    report = run(dsn, sink_dir=Path(args.sink_dir))
    Path(args.out_json).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8", newline="\n")
    print(json.dumps(report, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
