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
# A real Australian Open fixture: the Grand Slam tier is what makes the seeded
# historical corpus admissible for Agent 2. The acquisition horizon is widened for
# the rehearsal only; supplier execution is still simulated.
AO_DAY = date(2027, 1, 18)
FIXTURE_TIME = NOW - timedelta(hours=1)
REHEARSAL_HORIZON = timedelta(days=400)
BOOK = "SIM_BOOK"
SHARP = ("REHEARSAL_REF", "PINNACLE")

# A deliberately decisive profile so the Manager clears the market probability
# floor without any threshold change.
STRONG = {"a": {"serve": 39, "return": 31}, "b": {"serve": 27, "return": 14},
          "filler": {"serve": 30, "return": 20}, "a_wins": True, "b_wins": False}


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
