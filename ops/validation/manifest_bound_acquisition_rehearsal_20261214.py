"""Manifest-bound runner acceptance and migration 0032 rehearsal.

Part A exercises the actual ``preissue_manifest.bind_collector`` path through the
normal ``run_live_mvp`` entry point, with an approved isolated manifest and a
simulated *executor* injected where ``collect_approved_preissue`` would sit. The
manifest gate, claim file, expiry, allowance and attempt cap are the real ones.

Part B exercises migration 0032 on a scratch database, including the intentional
refusal to downgrade while captured rows exist.

No supplier traffic, no network, no production connection.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "ops" / "validation"))
sys.path.insert(0, str(ROOT))

import ao_integrated_acceptance_20261213 as ao  # noqa: E402
import private_operational_journey_20261214 as journey  # noqa: E402

from sports_edge_tennis.live import acquisition_pending  # noqa: E402
from sports_edge_tennis.live.acquisition_runtime import AcquisitionRuntimeConfig  # noqa: E402
from sports_edge_tennis.live.oddspapi_ledger import (  # noqa: E402
    OddspapiAttemptCap, OddspapiBudgetExceeded,
)
from sports_edge_tennis.live.orchestrator import run_live_mvp  # noqa: E402
from sports_edge_tennis.live.preissue_manifest import bind_collector, load_manifest  # noqa: E402

NOW = datetime.now(UTC)
AO_DAY = date(2027, 1, 18)
FIXTURE_TIME = NOW - timedelta(hours=1)
BOOK = "MANIFEST_BOOK"
STRONG = {"a": {"serve": 39, "return": 31}, "b": {"serve": 27, "return": 14},
          "filler": {"serve": 30, "return": 20}, "a_wins": True, "b_wins": False}


def _fixture() -> dict:
    return {
        "event_key": "manifest-ao-2027-1", "tournament_key": "manifest-ao",
        "first_player_key": "manifest-p1", "second_player_key": "manifest-p2",
        "event_first_player": "Manifest One", "event_second_player": "Manifest Two",
        "tournament_name": "Australian Open", "event_type_type": "ATP Singles",
        "event_status": "Not Started", "event_date": AO_DAY.isoformat(),
        "event_time": "10:00", "surface": "Hard", "round": "R128",
    }


class SimulatedExecutor:
    """Stands in for ``collect_approved_preissue`` with the same contract."""

    def __init__(self, *, match_id: int, deadline: datetime, sink_dir: Path):
        self.match_id = match_id
        self.deadline = deadline
        self.sink_dir = sink_dir
        self.price_calls = 0
        self.requests = 0
        self.available = False

    def __call__(self, conn, ids, cutoff, *, fixtures, api_key,
                 authorization_reference, retention_reference, entitlement_verified,
                 verified_remaining, ledger_config, attempt_cap, clock):
        if not (authorization_reference and retention_reference and entitlement_verified
                and verified_remaining > 0):
            return {"status": "BLOCKED_AUTHORISATION", "provider_calls": 0, "qualified": 0}
        self.requests += 1
        attempt_cap.take()                      # durable cap, shared with the batch
        self.price_calls += 1
        now = clock()
        if not self.available:
            acquisition_pending.record_pending(
                conn, match_id=self.match_id, deadline=self.deadline,
                reason="PRICE_UNAVAILABLE", clock=lambda: now)
            return {"status": "PRICE_UNAVAILABLE", "provider_calls": 1, "qualified": 0,
                    "attempts": self.requests}
        payload = json.dumps({"match_id": self.match_id, "p1": "2.05", "p2": "1.90"},
                             sort_keys=True).encode()
        digest = hashlib.sha256(payload).hexdigest()
        for selection, price in (("PLAYER_1", "2.05"), ("PLAYER_2", "1.90")):
            conn.execute(
                """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                          market_type, selection_type, decimal_price, market_status,
                          source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
                   VALUES (%s, 'ODDSPAPI', %s, 'MATCH_WINNER', %s, %s, 'OPEN', %s, %s, %s, %s,
                           'SYNTHETIC')""",
                (self.match_id, BOOK, selection, Decimal(price), f"manifest-{digest[:12]}",
                 now, now, now))
        acquisition_pending.mark_captured(conn, match_id=self.match_id,
                                          deadline=self.deadline, evidence_sha256=digest,
                                          clock=lambda: now)
        return {"status": "CAPTURED_SIMULATED", "provider_calls": 1, "qualified": 0,
                "evidence_sha256": digest, "attempts": self.requests}


def _manifest(path: Path, *, match_id: int, version_id: int, expires_in=timedelta(minutes=30),
              max_attempts=2, remaining=20) -> None:
    payload = {
        "version": "APPROVED_PREISSUE_MANIFEST_V1",
        "authorization_reference": "AUTH-MANIFEST-1",
        "retention_reference": "RET-MANIFEST-1",
        "allowance_reference": "ALLOW-MANIFEST-1",
        "allowance_observed_at": (NOW - timedelta(minutes=5)).isoformat(),
        "verified_remaining": remaining,
        "expires_at": (NOW + expires_in).isoformat(),
        "max_attempts": max_attempts,
        "fixtures": [{
            "match_id": match_id, "match_version_id": version_id,
            "api_tennis_id": "manifest-api", "oddspapi_id": "manifest-odds",
            "tournament_id": 1, "provider_player_1": "manifest-p1",
            "provider_player_2": "manifest-p2", "orientation": "DIRECT",
            "scheduled_start": datetime(2027, 1, 18, 2, 0, tzinfo=UTC).isoformat(),
            "approval_reference": "APPROVED-MANIFEST-1",
        }],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _cycle(dsn: str, collector, *, artifacts: Path) -> dict:
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        result = run_live_mvp(
            conn, slate_date=AO_DAY, api_tennis_key="simulated", pinnapi_key=None,
            preflight=lambda connection: None,
            fetch_fixtures=lambda key, day: (FIXTURE_TIME, [_fixture()]),
            artifacts_dir=artifacts, preissue_collect=collector,
            clock=lambda: datetime.now(UTC))
        return {"notes": list(getattr(result, "notes", ()) or ()),
                "prediction_run_id": getattr(result, "prediction_run_id", None),
                "consensus": getattr(result, "manager_consensus_count", None)}


def run_manifest(dsn: str, workdir: Path) -> dict:
    journey._build_schema(dsn)
    workdir.mkdir(parents=True, exist_ok=True)
    evidence = workdir / "evidence"
    evidence.mkdir(exist_ok=True)
    report: dict = {"mode": "manifest_bound", "fixture_day": AO_DAY.isoformat()}

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        for agent, config in ((ao.AGENT_1, ao.A1_CONFIG), (ao.AGENT_2, ao.A2_CONFIG),
                              (ao.AGENT_3, ao.A3_CONFIG)):
            ao._seed_agent_config(conn, agent, config)
        conn.execute(
            """INSERT INTO publication_control_events (action, source, actor, reason, created_at)
               VALUES ('ENABLE','OPERATOR','manifest-rehearsal','isolated',%s)""",
            (FIXTURE_TIME,))
        ingest = ao.ingest_api_tennis_source_a_fixtures(conn, [_fixture()],
                                                        received_at=FIXTURE_TIME)
        match_id = ingest.matches[0].match_id
        version_id = conn.execute(
            "SELECT match_version_id FROM match_versions WHERE match_id=%s "
            "ORDER BY as_of DESC LIMIT 1", (match_id,)).fetchone()[0]
        players = conn.execute(
            "SELECT player_1_id, player_2_id FROM match_versions WHERE match_id=%s "
            "ORDER BY as_of DESC LIMIT 1", (match_id,)).fetchone()
        ao._seed_history(conn, player_a=players[0], player_b=players[1], profile=STRONG)
        recent = NOW - timedelta(days=3)
        edition = conn.execute(
            "SELECT tournament_edition_id FROM tournament_editions ORDER BY 1 LIMIT 1"
        ).fetchone()[0]
        for player, serve, ret, tag in ((players[0], 39, 31, "MA"), (players[1], 27, 14, "MB")):
            opponent = conn.execute(
                "INSERT INTO players (canonical_name) VALUES (%s) RETURNING player_id",
                (f"ManifestRecent{tag}",)).fetchone()[0]
            match = conn.execute(
                "INSERT INTO matches (tournament_edition_id) VALUES (%s) RETURNING match_id",
                (edition,)).fetchone()[0]
            conn.execute(
                """INSERT INTO match_versions (match_id, player_1_id, player_2_id,
                          match_start_at, tour_scope, competition_tier, surface, round_code,
                          best_of_sets, qualifying_flag, match_status, source_observed_at, as_of)
                   VALUES (%s, %s, %s, %s, 'ATP_MAIN', 'GRAND_SLAM', 'HARD', 'R32', 5, FALSE,
                           'COMPLETED', %s, %s)""",
                (match, player, opponent, recent, recent, recent))
            conn.execute(
                """INSERT INTO match_result_observations (match_id, outcome_status, winner_side,
                          source_observed_at, as_of) VALUES (%s,'COMPLETED',1,%s,%s)""",
                (match, recent, NOW))
            bundle = ao.StatBundle(
                match_id=match, player_1_id=player, player_2_id=opponent,
                player_1=ao._line(serve, 60, ret), player_2=ao._line(28, 60, 16),
                source_system="API_TENNIS", source_record_id=f"manifest-recent-{player}",
                source_observed_at=recent, as_of=recent,
                order_basis=ao.OrderBasis.SOURCE_REVISION, source_revision=1)
            assert ao.admit_completed_stat_bundle(conn, bundle).accepted

    deadline = datetime(2027, 1, 18, 1, 30, tzinfo=UTC)   # 30 min before start
    executor = SimulatedExecutor(match_id=match_id, deadline=deadline, sink_dir=workdir)
    manifest_path = workdir / "manifest.json"
    _manifest(manifest_path, match_id=match_id, version_id=version_id)
    manifest = load_manifest(manifest_path, now=NOW)
    report["manifest_sha256"] = manifest.manifest_sha256

    cap = OddspapiAttemptCap(5)
    collector = bind_collector(manifest, directory=evidence, api_key="simulated",
                               ledger_config=None, attempt_cap=cap,
                               clock=lambda: datetime.now(UTC), collect=executor)

    report["cycle_1"] = _cycle(dsn, collector, artifacts=workdir / "a1")
    report["cycle_1"]["executor_requests"] = executor.requests
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        row = acquisition_pending.pending_for_match(conn, match_id)
        report["pending_after_1"] = None if row is None else {
            "state": row.state, "attempts": row.attempt_count}
        report["odds_after_1"] = conn.execute(
            "SELECT count(*) FROM odds_snapshots").fetchone()[0]

    # duplicate claim must not start a second execution
    try:
        bind_collector(manifest, directory=evidence, api_key="simulated",
                       ledger_config=None, attempt_cap=cap,
                       clock=lambda: datetime.now(UTC), collect=executor)
        report["duplicate_claim"] = "ALLOWED_BUG"
    except FileExistsError:
        report["duplicate_claim"] = "REFUSED"

    # restart: new connection, supplier now has the price
    executor.available = True
    report["cycle_2"] = _cycle(dsn, collector, artifacts=workdir / "a2")
    report["cycle_2"]["executor_requests"] = executor.requests
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        row = acquisition_pending.pending_for_match(conn, match_id)
        report["pending_after_2"] = None if row is None else {
            "state": row.state, "attempts": row.attempt_count,
            "evidence": (row.evidence_sha256 or "")[:12]}
        report["odds_after_2"] = conn.execute(
            "SELECT count(*) FROM odds_snapshots").fetchone()[0]
        report["attempt_cap_used"] = cap.used

    # expired manifest: a fresh directory, clock past expiry, no execution
    expired_dir = workdir / "expired"
    expired_dir.mkdir(exist_ok=True)
    expired_manifest_path = workdir / "expired.json"
    _manifest(expired_manifest_path, match_id=match_id, version_id=version_id,
              expires_in=timedelta(minutes=1))
    expired_manifest = load_manifest(expired_manifest_path, now=NOW)
    expired_executor = SimulatedExecutor(match_id=match_id, deadline=deadline,
                                         sink_dir=workdir)
    expired_collector = bind_collector(
        expired_manifest, directory=expired_dir, api_key="simulated", ledger_config=None,
        attempt_cap=OddspapiAttemptCap(2), collect=expired_executor,
        clock=lambda: datetime.now(UTC) + timedelta(hours=2))
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        report["expired_manifest"] = expired_collector(conn, (match_id,), NOW)
    report["expired_executor_requests"] = expired_executor.requests

    # budget exhaustion: one allowed attempt, second callback blocked
    budget_dir = workdir / "budget"
    budget_dir.mkdir(exist_ok=True)
    budget_manifest_path = workdir / "budget.json"
    _manifest(budget_manifest_path, match_id=match_id, version_id=version_id,
              max_attempts=1, remaining=10)
    budget_manifest = load_manifest(budget_manifest_path, now=NOW)
    budget_executor = SimulatedExecutor(match_id=match_id, deadline=deadline,
                                        sink_dir=workdir)
    budget_cap = OddspapiAttemptCap(3)
    budget_collector = bind_collector(budget_manifest, directory=budget_dir,
                                      api_key="simulated", ledger_config=None,
                                      attempt_cap=budget_cap, collect=budget_executor,
                                      clock=lambda: datetime.now(UTC))
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        budget_collector(conn, (match_id,), NOW)
        report["budget_second_call"] = budget_collector(conn, (match_id,), NOW)["status"]
    report["budget_executor_requests"] = budget_executor.requests

    # market evaluation and publication through the real services
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        now = datetime.now(UTC)
        for selection, price in (("PLAYER_1", "1.80"), ("PLAYER_2", "2.10")):
            conn.execute(
                """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                          market_type, selection_type, decimal_price, market_status,
                          source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
                   VALUES (%s, 'SHARP', 'PINNACLE', 'MATCH_WINNER', %s, %s, 'OPEN',
                           'manifest-sharp', %s, %s, %s, 'SYNTHETIC')""",
                (match_id, selection, Decimal(price), now, now, now))
        from sports_edge_tennis.market import SharpReferenceSpec, evaluate_and_persist_market_slate
        policy_id = conn.execute(
            """INSERT INTO market_policy_versions (policy_key, policy_version,
                      atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
                      long_price_min_edge_pct, default_devig_method,
                      sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled,
                      odds_two_sided_required)
               VALUES ('MANIFEST','v1',0.05,0.08,4.0,0.08,'POWER','PINNACLE_SHARP',30,FALSE,TRUE)
               RETURNING market_policy_version_id""").fetchone()[0]
        outcome = evaluate_and_persist_market_slate(
            conn, prediction_run_id=report["cycle_2"]["prediction_run_id"],
            market_policy_version_id=policy_id, decision_as_of=now,
            market_execution_now=now, sharp_reference=SharpReferenceSpec("SHARP", "PINNACLE"))
        decision = conn.execute(
            """SELECT decision_id, decision_status::text, reason_code::text, selection_side,
                      market_decimal_price, published_at
               FROM decisions ORDER BY decision_id DESC LIMIT 1""").fetchone()
        report["market"] = {"new": outcome.new_decision_count, "qualified": outcome.qualified_bet_count,
                            "status": decision[1], "reason": decision[2],
                            "price": str(decision[4]) if decision[4] is not None else None,
                            "published_at": decision[5].isoformat() if decision[5] else None}
        if decision[1] == "BET":
            from sports_edge_tennis.dashboard.read_model import get_issued_market_decisions
            picks = get_issued_market_decisions(conn, AO_DAY)
            report["visibility"] = {"published": [m for m in picks if picks[m].published_at],
                                    "withheld": [m for m in picks if not picks[m].published_at]}
        else:
            report["visibility"] = {"withheld": True, "reason": decision[2]}

    # HALT containment on a fresh decision path
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        conn.execute(
            """INSERT INTO publication_control_events (action, source, actor, reason, created_at)
               VALUES ('HALT','OPERATOR','manifest-rehearsal','halt',%s)""",
            (datetime.now(UTC),))
        from sports_edge_tennis.publication_control import load_publication_control_state
        report["halt"] = {"enabled_after_halt": load_publication_control_state(conn).enabled,
                          "published_rows": conn.execute(
                              "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL"
                          ).fetchone()[0]}
    return report


def run_migration_check(postgres_dsn: str) -> dict:
    admin = psycopg.connect(postgres_dsn, autocommit=True)
    name = "tennis_migration_0032_check"
    admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name)))
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    parts = psycopg.conninfo.conninfo_to_dict(postgres_dsn)
    parts["dbname"] = name
    dsn = psycopg.conninfo.make_conninfo(**parts)
    conn = psycopg.connect(dsn, autocommit=True)
    report: dict = {}
    try:
        manifest = json.loads((ROOT / "db/migrations/manifest.json").read_text())["migrations"]
        for entry in manifest:
            text = (ROOT / entry["up"]).read_text(encoding="utf-8").replace(
                "ALTER TYPE competition_tier\n"
                "    ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500';\n", "")
            conn.execute(text)
        conn.execute("ALTER TYPE competition_tier ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500'")
        report["upgrade_column"] = conn.execute(
            "SELECT count(*) FROM information_schema.columns WHERE table_name='acquisition_pending'"
        ).fetchone()[0] > 0
        from tests.abstention_helpers import insert_match
        match_id = insert_match(conn)
        deadline = datetime.now(UTC) + timedelta(hours=1)
        acquisition_pending.record_pending(
            conn, match_id=match_id, deadline=deadline, reason="PRICE_UNAVAILABLE")
        acquisition_pending.mark_captured(
            conn, match_id=match_id, deadline=deadline, evidence_sha256="c" * 64)
        down = (ROOT / "db/migrations/0032_acquisition_pending.down.sql").read_text(encoding="utf-8")
        try:
            conn.execute(down)
            report["downgrade_with_capture"] = "ALLOWED_BUG"
        except psycopg.errors.RaiseException:
            report["downgrade_with_capture"] = "REFUSED"
        conn.rollback()
        conn.execute("DELETE FROM acquisition_pending")
        conn.execute(down)
        report["downgrade_when_empty"] = conn.execute(
            "SELECT to_regclass('public.acquisition_pending') IS NULL").fetchone()[0]
        conn.execute((ROOT / "db/migrations/0032_acquisition_pending.up.sql").read_text())
        report["reupgrade"] = conn.execute(
            "SELECT to_regclass('public.acquisition_pending') IS NOT NULL").fetchone()[0]
    finally:
        conn.close()
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
            sql.Identifier(name)))
        admin.close()
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--workdir", required=True)
    args = parser.parse_args(argv)
    dsn = os.environ.get("REHEARSAL_DATABASE_URL")
    postgres_dsn = os.environ.get("TEST_POSTGRES_DSN")
    if not dsn or not postgres_dsn:
        parser.error("REHEARSAL_DATABASE_URL and TEST_POSTGRES_DSN are required")
    report = {"migration_0032": run_migration_check(postgres_dsn),
              "manifest_bound": run_manifest(dsn, Path(args.workdir))}
    Path(args.out_json).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8", newline="\n")
    print(json.dumps(report, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
