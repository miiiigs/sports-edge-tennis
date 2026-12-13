"""Private operational journey: forecast -> Manager -> price -> publication ->
dashboard -> isolated delivery -> settlement -> reporting.

Runs one connected synthetic journey against an isolated loopback PostgreSQL
database. Refuses any non-local DSN. No provider, no supplier traffic, no public
publication, no production connection.

It composes the real application paths rather than re-implementing them:
``run_full_slate`` (forecast + Manager), ``select_offer``/``prepublication_gate``
(two-sided price admissibility), ``publish_new_bet_decision`` (containment),
``get_issued_market_decisions`` (dashboard read), the isolated delivery sink, and
``settle_type_a_match_winner_decisions``.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "ops" / "validation"))

import ao_integrated_acceptance_20261213 as ao  # noqa: E402

from sports_edge_tennis.agents.agent1_surface_elo import DEFAULT_CONFIG as A1_CONFIG  # noqa: E402
from sports_edge_tennis.agents.agent2_hierarchical_markov import (  # noqa: E402
    DEFAULT_CONFIG as A2_CONFIG,
)
from sports_edge_tennis.agents.agent3_intransitivity import DEFAULT_CONFIG as A3_CONFIG  # noqa: E402
from sports_edge_tennis.dashboard.read_model import (  # noqa: E402
    get_issued_market_decisions,
    load_run_matches,
)
from sports_edge_tennis.data.sources.api_tennis_live import (  # noqa: E402
    ingest_api_tennis_source_a_fixtures,
)
from sports_edge_tennis.manager.persistence import ensure_manager_policy_version_v1  # noqa: E402
from sports_edge_tennis.odds.offer_lifecycle import (  # noqa: E402
    load_match_quotes,
    prepublication_gate,
    select_offer,
)
from sports_edge_tennis.publication import (  # noqa: E402
    PublicationError,
    PublicationHalted,
    publish_new_bet_decision,
)
from sports_edge_tennis.runner.contracts import (  # noqa: E402
    AGENT_1,
    AGENT_2,
    AGENT_3,
    AgentConfigRefV1,
    FullSlateRunRequestV1,
)
from sports_edge_tennis.runner.full_slate import run_full_slate  # noqa: E402
from sports_edge_tennis.settlement import settle_type_a_match_winner_decisions  # noqa: E402
from sports_edge_tennis.validation.isolated_delivery_sink import (  # noqa: E402
    IsolatedDeliverySink,
)

TTL_MINUTES = 30
BOOK = "JOURNEY_BOOK"


def _assert_local(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires a loopback database, got host={host!r}")


def _scalar(conn, sql: str, params=()):
    return conn.execute(sql, params).fetchone()[0]


def _build_schema(dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as setup:
        setup.execute("DROP SCHEMA IF EXISTS public CASCADE")
        setup.execute("CREATE SCHEMA IF NOT EXISTS public AUTHORIZATION current_user")
        setup.execute("SET search_path TO public")
        manifest = json.loads(ao.MANIFEST.read_text(encoding="utf-8"))
        for entry in manifest["migrations"]:
            migration_sql = (ao.ROOT / entry["up"]).read_text(encoding="utf-8")
            migration_sql = migration_sql.replace(
                "ALTER TYPE competition_tier\n"
                "    ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500';\n", "")
            setup.execute(migration_sql)
        # The manifest migration adding this enum value runs inside an explicit
        # transaction, which PostgreSQL rejects for ALTER TYPE ... ADD VALUE when
        # the value is used later in the same session. Apply it in autocommit
        # instead; it is idempotent and part of the same migration version.
        setup.execute(
            "ALTER TYPE competition_tier ADD VALUE IF NOT EXISTS 'ATP_TOUR' BEFORE 'ATP_500'")
        from sports_edge_tennis.runner.live_model_cache import (
            ensure_live_model_checkpoint_table,
        )
        ensure_live_model_checkpoint_table(setup)


AO_DAY = date(2027, 1, 18)
FIXTURE_TIME = datetime(2026, 11, 25, 0, 0, tzinfo=UTC)


def _fixture() -> dict:
    return {
        "event_key": "journey-ao-2027-1",
        "tournament_key": "ao-journey",
        "first_player_key": "journey-p1",
        "second_player_key": "journey-p2",
        "event_first_player": "Journey One",
        "event_second_player": "Journey Two",
        "tournament_name": "Australian Open",
        "event_type_type": "ATP Singles",
        "event_status": "Not Started",
        "event_date": AO_DAY.isoformat(),
        "event_time": "10:00",
        "surface": "Hard",
        "round": "R128",
    }


def _offer(conn, match_id: int, *, observed: datetime, side: int, price: str) -> tuple[int, int]:
    """Persist one compatible two-sided observation; return both snapshot ids."""
    ids = []
    for selection, value in (("PLAYER_1", price if side == 1 else "1.90"),
                             ("PLAYER_2", "1.90" if side == 1 else price)):
        ids.append(_scalar(
            conn,
            """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                      market_type, selection_type, decimal_price, market_status,
                      source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
               VALUES (%s, 'ODDSPAPI', %s, 'MATCH_WINNER', %s, %s, 'OPEN',
                       'journey-offer', %s, %s, %s, 'SYNTHETIC')
               RETURNING odds_snapshot_id""",
            (match_id, BOOK, selection, Decimal(value), observed, observed, observed)))
    return ids[0], ids[1]


def _deliver_with_retry(sink, *, payload: bytes, identifiers: dict, fail_first: bool) -> dict:
    """Retry only when the outcome is knowably absent; never blind-retry a send."""
    attempts = 0
    failure = None
    while attempts < 2:
        attempts += 1
        try:
            if fail_first and attempts == 1:
                raise ConnectionError("simulated transport failure before any byte was written")
            receipt = sink.deliver(payload=payload, identifiers=identifiers)
            return {"receipt": receipt, "attempts": attempts, "failure": failure,
                    "send_count": len(sink.receipts())}
        except ConnectionError as exc:
            failure = type(exc).__name__
            delivered = [r for r in sink.receipts()
                         if r["identifiers"]["decision_id"] == identifiers["decision_id"]]
            if delivered:  # uncertain outcome: reconcile, never re-send
                return {"receipt": delivered[0], "attempts": attempts,
                        "failure": failure, "send_count": len(sink.receipts()),
                        "reconciled": True}
    raise RuntimeError("delivery did not succeed within the retry budget")


def run(dsn: str, *, sink_dir: Path, now: datetime | None = None) -> dict:
    _assert_local(dsn)
    now = now or datetime.now(UTC)
    fixture_time = FIXTURE_TIME
    _build_schema(dsn)

    report: dict = {"schema": "private_operational_journey_v1",
                    "fixture_day": AO_DAY.isoformat()}
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        for agent, config in ((AGENT_1, A1_CONFIG), (AGENT_2, A2_CONFIG), (AGENT_3, A3_CONFIG)):
            ao._seed_agent_config(conn, agent, config)
        conn.execute(
            """INSERT INTO publication_control_events (action, source, actor, reason, created_at)
               VALUES ('ENABLE', 'OPERATOR', 'isolated-journey', 'private journey rehearsal', %s)""",
            (fixture_time,))

        ingest = ingest_api_tennis_source_a_fixtures(conn, [_fixture()],
                                                    received_at=fixture_time)
        assert ingest.status == "COMPLETED", ingest
        match_id = ingest.matches[0].match_id
        players = conn.execute(
            """SELECT player_1_id, player_2_id FROM match_versions
               WHERE match_id=%s ORDER BY as_of DESC LIMIT 1""", (match_id,)).fetchone()
        ao._seed_history(conn, player_a=players[0], player_b=players[1],
                         profile=ao.PROFILES["consensus"])

        # The run clock must follow the seeded historical evidence: the loader
        # only admits observations whose as_of is at or before the run cutoff.
        run_as_of = datetime.now(UTC)
        report["run_as_of"] = run_as_of.isoformat()
        request = FullSlateRunRequestV1(
            match_ids=(match_id,), as_of=run_as_of,
            agent_config_refs=(
                AgentConfigRefV1(AGENT_1, A1_CONFIG.config_version),
                AgentConfigRefV1(AGENT_2, A2_CONFIG.config_version),
                AgentConfigRefV1(AGENT_3, A3_CONFIG.config_version),
            ),
            manager_policy_version_id=ensure_manager_policy_version_v1(
                conn).manager_policy_version_id,
        )
        slate = run_full_slate(conn, request)
        assert slate.runner_status == "COMPLETED", slate
        report["forecast"] = {"prediction_run_id": slate.prediction_run_id,
                              "runner_status": slate.runner_status}

        manager = conn.execute(
            """SELECT manager_status::text, reason_code::text, selected_side,
                      consensus_probability, active_agent_count, abstaining_agent_count,
                      manager_consensus_result_id
               FROM manager_consensus_results WHERE prediction_run_id=%s AND match_id=%s""",
            (slate.prediction_run_id, match_id)).fetchone()
        assert manager[0] == "CONSENSUS", manager
        side = manager[2]
        report["manager"] = {"status": manager[0], "reason": manager[1], "selected_side": side,
                             "consensus_probability": str(manager[3]),
                             "active_agents": manager[4], "abstaining": manager[5]}

        observed = fixture_time + timedelta(minutes=30)
        offered_snapshot, _ = _offer(conn, match_id, observed=observed, side=side, price="2.05")
        # The sharp reference pair is part of the commercial evidence the real
        # publication path validates. It lives on its own book so the offered
        # selection can never be confused with the reference.
        reference_ids = []
        for selection_type, price in (("PLAYER_1", "1.80"), ("PLAYER_2", "2.10")):
            reference_ids.append(_scalar(
                conn,
                """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                          market_type, selection_type, decimal_price, market_status,
                          source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
                   VALUES (%s, 'REHEARSAL_REF', 'PINNACLE', 'MATCH_WINNER', %s, %s, 'OPEN',
                           'journey-reference', %s, %s, %s, 'SYNTHETIC')
                   RETURNING odds_snapshot_id""",
                (match_id, selection_type, Decimal(price), observed, observed, observed)))
        quotes = [q for q in load_match_quotes(conn, match_id)
                  if q.source_system == "ODDSPAPI" and q.bookmaker_code == BOOK]
        selection = select_offer(quotes, match_id=match_id, selected_side=side,
                                 decision_as_of=observed + timedelta(minutes=5),
                                 max_staleness_minutes=TTL_MINUTES)
        assert selection.admissible, selection
        gate = prepublication_gate(selection, publication_at=observed + timedelta(minutes=10),
                                   max_staleness_minutes=TTL_MINUTES)
        assert gate.allowed, gate
        report["pricing"] = {"status": selection.status, "decimal_price": str(selection.decimal_price),
                             "bookmaker": selection.pair.bookmaker_code,
                             "booksum": str(selection.pair.booksum),
                             "publication_gate": gate.reason}

        market_policy_id = _scalar(
            conn,
            """INSERT INTO market_policy_versions (policy_key, policy_version,
                      atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
                      long_price_min_edge_pct, default_devig_method,
                      sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled,
                      odds_two_sided_required)
               VALUES ('JOURNEY', 'v1', 0.02, 0.03, 3.0, 0.04, 'POWER', 'PINNACLE', %s, FALSE, TRUE)
               RETURNING market_policy_version_id""", (TTL_MINUTES,))
        decision_as_of = observed + timedelta(minutes=5)
        decision_id = _scalar(
            conn,
            """INSERT INTO decisions (match_id, signal_type, decision_status, reason_code,
                      market_type, selection_type, selection_side, consensus_probability,
                      consensus_fair_odds, market_decimal_price, sharp_reference_price,
                      min_acceptable_odds, price_source_system, price_bookmaker_code,
                      devig_method, devig_fair_odds, edge_pct, active_agent_count,
                      abstaining_agent_count, directional_disagreement, model_version,
                      feature_version, as_of, prediction_locked_at, prediction_run_id,
                      manager_consensus_result_id, market_policy_version_id,
                      snapshot_lineage_hash)
               VALUES (%s, 'TYPE_A_MODEL_EDGE', 'BET', 'NONE', 'MATCH_WINNER', %s, %s, %s,
                       1.900000, %s, 2.000000, 1.900000, 'ODDSPAPI', %s, 'POWER',
                       1.850000, 0.050000, %s, %s, FALSE, 'JOURNEY_V1', 'JOURNEY_FEATURES_V1',
                       %s, %s, %s, %s, %s, 'journey-lineage')
               RETURNING decision_id""",
            (match_id, "PLAYER_1" if side == 1 else "PLAYER_2", side, manager[3],
             selection.decimal_price, BOOK, manager[4], manager[5], decision_as_of,
             decision_as_of, slate.prediction_run_id, manager[6], market_policy_id))
        conn.execute(
            """INSERT INTO decision_odds_snapshots (decision_id, odds_snapshot_id, snapshot_role)
               VALUES (%s, %s, 'OFFERED_SELECTION')""", (decision_id, offered_snapshot))
        for role, snapshot in zip(("REFERENCE_PLAYER_1", "REFERENCE_PLAYER_2"), reference_ids):
            conn.execute(
                """INSERT INTO decision_odds_snapshots (decision_id, odds_snapshot_id, snapshot_role)
                   VALUES (%s, %s, %s)""", (decision_id, snapshot, role))

        published_at = publish_new_bet_decision(conn, decision_id=decision_id,
                                                published_at=observed + timedelta(minutes=10))
        second = publish_new_bet_decision(conn, decision_id=decision_id,
                                          published_at=observed + timedelta(minutes=20))
        rows = _scalar(conn, "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL")
        report["publication"] = {"decision_id": decision_id, "published_at": published_at.isoformat(),
                                 "second_publish_same_timestamp": second == published_at,
                                 "published_rows": rows}

        # Dashboard leg: the issued pick must be the same fixture/decision/price.
        picks = get_issued_market_decisions(conn, AO_DAY)
        dashboard = picks.get(match_id)
        assert dashboard is not None, "dashboard did not surface the issued decision"
        matches = {view.match_id: view for view in load_run_matches(conn, slate.prediction_run_id)}
        assert match_id in matches, "dashboard run view missing the fixture"
        report["dashboard"] = {
            "match_id": match_id,
            "selected_side": dashboard.selected_side,
            "decimal_price": str(dashboard.market_decimal_price),
            "bookmaker": dashboard.price_bookmaker_code,
            "published_at": dashboard.published_at.isoformat() if dashboard.published_at else None,
            "run_view_tier": matches[match_id].competition_tier,
        }
        assert dashboard.selected_side == side
        assert dashboard.market_decimal_price == selection.decimal_price
        assert dashboard.price_bookmaker_code == selection.pair.bookmaker_code

        payload = json.dumps({
            "canonical_match_id": match_id,
            "decision_id": decision_id,
            "selection_side": side,
            "decimal_price": str(selection.decimal_price),
            "bookmaker": selection.pair.bookmaker_code,
            "published_at": published_at.isoformat(),
        }, sort_keys=True, separators=(",", ":")).encode()
        identifiers = {"fixture_id": str(match_id), "decision_id": str(decision_id),
                       "offer_id": f"{BOOK}:{match_id}:MATCH_WINNER:{side}"}
        sink = IsolatedDeliverySink(sink_dir)
        delivery = _deliver_with_retry(sink, payload=payload, identifiers=identifiers,
                                       fail_first=True)
        retry = sink.deliver(payload=payload, identifiers=identifiers)
        report["delivery"] = {
            "message_id": delivery["receipt"]["message_id"],
            "attempts": delivery["attempts"],
            "simulated_failure": delivery["failure"],
            "messages_after_delivery": delivery["send_count"],
            "idempotent_retry_same_id": retry["message_id"] == delivery["receipt"]["message_id"],
            "duplicate_message_ids": sink.duplicate_message_ids(),
            "identifiers": delivery["receipt"]["identifiers"],
        }
        assert report["delivery"]["messages_after_delivery"] == 1
        assert report["delivery"]["duplicate_message_ids"] == []

        result_observed = datetime(2027, 1, 18, 15, 0, tzinfo=UTC)
        conn.execute(
            """INSERT INTO match_result_observations (match_id, outcome_status, winner_side,
                      sets_won_player_1, sets_won_player_2, games_won_player_1,
                      games_won_player_2, scoreline_text, source_observed_at, as_of, ingested_at)
               VALUES (%s, 'COMPLETED', %s, 2, 0, 12, 7, '6-3 6-4', %s, %s, %s)""",
            (match_id, side, result_observed, result_observed, result_observed))
        first = settle_type_a_match_winner_decisions(conn, settled_at=result_observed + timedelta(hours=1))
        second_settle = settle_type_a_match_winner_decisions(conn, settled_at=result_observed + timedelta(hours=2))
        settlement = conn.execute(
            """SELECT settlement_status::text FROM decision_settlements WHERE decision_id=%s""",
            (decision_id,)).fetchone()[0]
        report["settlement"] = {"status": settlement, "first_inserted": first.inserted,
                                "second_inserted": second_settle.inserted}

        performance = conn.execute(
            """SELECT count(*), count(s.decision_id),
                      sum(CASE WHEN s.settlement_status='WON' THEN 1 ELSE 0 END)
               FROM decisions d LEFT JOIN decision_settlements s USING (decision_id)
               WHERE d.prediction_run_id=%s""", (slate.prediction_run_id,)).fetchone()
        report["reporting"] = {"decisions": performance[0], "settled": performance[1],
                               "won": int(performance[2] or 0),
                               "settlement_rate": (round(performance[1] / performance[0], 6)
                                                   if performance[0] else None)}
        assert performance[0] == 1 and performance[1] == 1 and int(performance[2]) == 1

        # --- Negative proofs through the same real publication path ----------
        # Both cases pass every legacy publication check: the selected side is
        # OPEN, the price equals the decision price and the quote is inside the
        # staleness window. Only the two-sided requirement can refuse them, which
        # makes this a bypass test rather than a unit test of the helper.
        negatives: dict[str, dict] = {}

        def _negative(label: str, *, book: str, selected_side: int,
                      selected_price: str, other_price: str | None,
                      other_status: str = "OPEN") -> None:
            selected_type = "PLAYER_1" if selected_side == 1 else "PLAYER_2"
            other_type = "PLAYER_2" if selected_side == 1 else "PLAYER_1"
            snapshot = _scalar(
                conn,
                """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                          market_type, selection_type, decimal_price, market_status,
                          source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
                   VALUES (%s, 'ODDSPAPI', %s, 'MATCH_WINNER', %s, %s, 'OPEN',
                           %s, %s, %s, %s, 'SYNTHETIC') RETURNING odds_snapshot_id""",
                (match_id, book, selected_type, Decimal(selected_price), f"neg-{label}",
                 observed, observed, observed))
            if other_price is not None:
                _scalar(
                    conn,
                    """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                              market_type, selection_type, decimal_price, market_status,
                              source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
                       VALUES (%s, 'ODDSPAPI', %s, 'MATCH_WINNER', %s, %s, %s,
                               %s, %s, %s, %s, 'SYNTHETIC') RETURNING odds_snapshot_id""",
                    (match_id, book, other_type, Decimal(other_price), other_status,
                     f"neg-{label}", observed, observed, observed))
            decision = _scalar(
                conn,
                """INSERT INTO decisions (match_id, signal_type, decision_status, reason_code,
                          market_type, selection_type, selection_side, consensus_probability,
                          consensus_fair_odds, market_decimal_price, sharp_reference_price,
                          min_acceptable_odds, price_source_system, price_bookmaker_code,
                          devig_method, devig_fair_odds, edge_pct, active_agent_count,
                          abstaining_agent_count, directional_disagreement, model_version,
                          feature_version, as_of, prediction_locked_at, prediction_run_id,
                          manager_consensus_result_id, market_policy_version_id,
                          snapshot_lineage_hash)
                   VALUES (%s, 'TYPE_A_MODEL_EDGE', 'BET', 'NONE', 'MATCH_WINNER', %s, %s, %s,
                           1.900000, %s, 2.000000, 1.900000, 'ODDSPAPI', %s, 'POWER',
                           1.850000, 0.050000, %s, %s, FALSE, 'JOURNEY_V1', 'JOURNEY_FEATURES_V1',
                           %s, %s, %s, %s, %s, %s) RETURNING decision_id""",
                (match_id, selected_type, selected_side, manager[3], Decimal(selected_price),
                 book, manager[4], manager[5], decision_as_of, decision_as_of,
                 slate.prediction_run_id, manager[6], market_policy_id, f"neg-{label}-lineage"))
            conn.execute(
                """INSERT INTO decision_odds_snapshots (decision_id, odds_snapshot_id, snapshot_role)
                   VALUES (%s, %s, 'OFFERED_SELECTION')""", (decision, snapshot))
            for role, ref in zip(("REFERENCE_PLAYER_1", "REFERENCE_PLAYER_2"), reference_ids):
                conn.execute(
                    """INSERT INTO decision_odds_snapshots
                           (decision_id, odds_snapshot_id, snapshot_role)
                       VALUES (%s, %s, %s)""", (decision, ref, role))
            try:
                publish_new_bet_decision(conn, decision_id=decision,
                                         published_at=observed + timedelta(minutes=10))
                refused = None
            except PublicationError as exc:
                refused = str(exc)
            negatives[label] = {"refused": refused is not None, "reason": refused}

        _negative("one_sided", book="SINGLE_BOOK", selected_side=side,
                  selected_price="2.00", other_price=None)
        _negative("other_side_suspended", book="PARTIAL_BOOK", selected_side=side,
                  selected_price="2.00", other_price="1.90", other_status="SUSPENDED")
        # Expiry containment: a complete pair that was fresh at the decision but
        # aged past the policy lifetime before publication must be refused.
        expired_observed = observed - timedelta(minutes=TTL_MINUTES + 15)
        expired_snapshot = _scalar(
            conn,
            """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                      market_type, selection_type, decimal_price, market_status,
                      source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
               VALUES (%s, 'ODDSPAPI', 'EXPIRED_BOOK', 'MATCH_WINNER', %s, 2.00, 'OPEN',
                       'neg-expired', %s, %s, %s, 'SYNTHETIC')
               RETURNING odds_snapshot_id""",
            (match_id, "PLAYER_1" if side == 1 else "PLAYER_2", expired_observed,
             expired_observed, expired_observed))
        expired_decision = _scalar(
            conn,
            """INSERT INTO decisions (match_id, signal_type, decision_status, reason_code,
                      market_type, selection_type, selection_side, consensus_probability,
                      consensus_fair_odds, market_decimal_price, sharp_reference_price,
                      min_acceptable_odds, price_source_system, price_bookmaker_code,
                      devig_method, devig_fair_odds, edge_pct, active_agent_count,
                      abstaining_agent_count, directional_disagreement, model_version,
                      feature_version, as_of, prediction_locked_at, prediction_run_id,
                      manager_consensus_result_id, market_policy_version_id,
                      snapshot_lineage_hash)
               VALUES (%s, 'TYPE_A_MODEL_EDGE', 'BET', 'NONE', 'MATCH_WINNER', %s, %s, %s,
                       1.900000, 2.000000, 2.000000, 1.900000, 'ODDSPAPI', 'EXPIRED_BOOK',
                       'POWER', 1.850000, 0.050000, %s, %s, FALSE, 'JOURNEY_V1',
                       'JOURNEY_FEATURES_V1', %s, %s, %s, %s, %s, 'neg-expired-lineage')
               RETURNING decision_id""",
            (match_id, "PLAYER_1" if side == 1 else "PLAYER_2", side, manager[3],
             manager[4], manager[5], expired_observed, expired_observed,
             slate.prediction_run_id, manager[6], market_policy_id))
        conn.execute(
            """INSERT INTO decision_odds_snapshots (decision_id, odds_snapshot_id, snapshot_role)
               VALUES (%s, %s, 'OFFERED_SELECTION')""", (expired_decision, expired_snapshot))
        for role, ref in zip(("REFERENCE_PLAYER_1", "REFERENCE_PLAYER_2"), reference_ids):
            conn.execute(
                """INSERT INTO decision_odds_snapshots (decision_id, odds_snapshot_id, snapshot_role)
                   VALUES (%s, %s, %s)""", (expired_decision, ref, role))
        try:
            publish_new_bet_decision(conn, decision_id=expired_decision,
                                     published_at=observed)
            expired_reason = None
        except PublicationError as exc:
            expired_reason = str(exc)

        # HALT containment: with HALT recorded, a structurally complete decision
        # must still be refused at the publication boundary.
        conn.execute(
            """INSERT INTO publication_control_events (action, source, actor, reason, created_at)
               VALUES ('HALT', 'OPERATOR', 'isolated-journey', 'journey halt check', %s)""",
            (observed + timedelta(minutes=20),))
        halt_decision = _scalar(
            conn,
            """INSERT INTO decisions (match_id, signal_type, decision_status, reason_code,
                      market_type, selection_type, selection_side, consensus_probability,
                      consensus_fair_odds, market_decimal_price, sharp_reference_price,
                      min_acceptable_odds, price_source_system, price_bookmaker_code,
                      devig_method, devig_fair_odds, edge_pct, active_agent_count,
                      abstaining_agent_count, directional_disagreement, model_version,
                      feature_version, as_of, prediction_locked_at, prediction_run_id,
                      manager_consensus_result_id, market_policy_version_id,
                      snapshot_lineage_hash)
               VALUES (%s, 'TYPE_A_MODEL_EDGE', 'BET', 'NONE', 'MATCH_WINNER', %s, %s, %s,
                       1.900000, 2.050000, 2.000000, 1.900000, 'ODDSPAPI', 'JOURNEY_BOOK',
                       'POWER', 1.850000, 0.050000, %s, %s, FALSE, 'JOURNEY_V1',
                       'JOURNEY_FEATURES_V1', %s, %s, %s, %s, %s, 'neg-halt-lineage')
               RETURNING decision_id""",
            (match_id, "PLAYER_1" if side == 1 else "PLAYER_2", side, manager[3],
             manager[4], manager[5], decision_as_of, decision_as_of,
             slate.prediction_run_id, manager[6], market_policy_id))
        conn.execute(
            """INSERT INTO decision_odds_snapshots (decision_id, odds_snapshot_id, snapshot_role)
               VALUES (%s, %s, 'OFFERED_SELECTION')""", (halt_decision, offered_snapshot))
        for role, ref in zip(("REFERENCE_PLAYER_1", "REFERENCE_PLAYER_2"), reference_ids):
            conn.execute(
                """INSERT INTO decision_odds_snapshots (decision_id, odds_snapshot_id, snapshot_role)
                   VALUES (%s, %s, %s)""", (halt_decision, ref, role))
        try:
            publish_new_bet_decision(conn, decision_id=halt_decision,
                                     published_at=observed + timedelta(minutes=10))
            halted = False
        except PublicationHalted:
            halted = True

        report["publication_containment"] = negatives
        report["publication_containment"]["expired_offer"] = {
            "refused": expired_reason is not None, "reason": expired_reason}
        report["publication_containment"]["halt"] = {"refused": halted}
        assert negatives["one_sided"]["refused"]
        assert "INCOMPLETE_PAIR" in negatives["one_sided"]["reason"]
        assert negatives["other_side_suspended"]["refused"]
        assert "MARKET_SUSPENDED" in negatives["other_side_suspended"]["reason"]
        assert report["publication_containment"]["expired_offer"]["refused"]
        assert report["publication_containment"]["halt"]["refused"]
        still_published = _scalar(
            conn, "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL")
        report["publication_containment"]["published_rows_after_negatives"] = still_published
        assert still_published == 1

    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--sink-dir", required=True)
    args = parser.parse_args(argv)
    import os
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
