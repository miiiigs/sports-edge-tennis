"""Multi-fixture private operational rehearsal through the real entry points.

Three fixtures in one slate, exercised end to end on an isolated database:

* fixture A - valid two-sided price, published, delivered, settled.
* fixture B - price changes between evaluation and publication: publication must
  refuse and require a fresh decision.
* fixture C - the receipt arrives after the decision clock: the decision cannot use
  it; after a simulated process restart the durable observation is used by a fresh
  decision and publishes.

Also verified: duplicate publication / delivery / settlement prevention, dashboard
reconciliation across the slate, HALT applied and re-read after a restart, and
reporting totals.

No provider, no network, no production connection.
"""
from __future__ import annotations

import argparse
import json
import os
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
import private_operational_journey_20261214 as journey  # noqa: E402

from sports_edge_tennis.agents.agent1_surface_elo import DEFAULT_CONFIG as A1_CONFIG  # noqa: E402
from sports_edge_tennis.agents.agent2_hierarchical_markov import (  # noqa: E402
    DEFAULT_CONFIG as A2_CONFIG,
)
from sports_edge_tennis.agents.agent3_intransitivity import DEFAULT_CONFIG as A3_CONFIG  # noqa: E402
from sports_edge_tennis.dashboard.read_model import get_issued_market_decisions  # noqa: E402
from sports_edge_tennis.data.sources.api_tennis_live import (  # noqa: E402
    ingest_api_tennis_source_a_fixtures,
)
from sports_edge_tennis.manager.persistence import ensure_manager_policy_version_v1  # noqa: E402
from sports_edge_tennis.odds.offer_lifecycle import (  # noqa: E402
    delayed_receipt_candidates,
    load_match_quotes,
    select_offer,
)
from sports_edge_tennis.publication import (  # noqa: E402
    PublicationError,
    PublicationHalted,
    publish_new_bet_decision,
)
from sports_edge_tennis.publication_control import load_publication_control_state  # noqa: E402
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

TTL = 30
AO_DAY = date(2027, 1, 18)
FIXTURE_TIME = datetime(2026, 11, 25, 0, 0, tzinfo=UTC)
BOOK = "MULTI_BOOK"


def _scalar(conn, sql, params=()):
    return conn.execute(sql, params).fetchone()[0]


def _fixture(index: int) -> dict:
    return {
        "event_key": f"multi-ao-{index}",
        "tournament_key": "multi-ao",
        "first_player_key": f"multi-p{index}a",
        "second_player_key": f"multi-p{index}b",
        "event_first_player": f"Multi {index}A",
        "event_second_player": f"Multi {index}B",
        "tournament_name": "Australian Open",
        "event_type_type": "ATP Singles",
        "event_status": "Not Started",
        "event_date": AO_DAY.isoformat(),
        "event_time": "10:00",
        "surface": "Hard",
        "round": "R128",
    }


def _snapshot(conn, match_id, *, side, price, observed, as_of, status="OPEN",
              book=BOOK, snapshot, system="ODDSPAPI"):
    return _scalar(
        conn,
        """INSERT INTO odds_snapshots (match_id, source_system, bookmaker_code,
                  market_type, selection_type, decimal_price, market_status,
                  source_snapshot_id, source_observed_at, as_of, ingested_at, odds_origin)
           VALUES (%s, %s, %s, 'MATCH_WINNER', %s, %s, %s, %s, %s, %s, %s, 'SYNTHETIC')
           RETURNING odds_snapshot_id""",
        (match_id, system, book, side, Decimal(str(price)), status, snapshot,
         observed, as_of, as_of))


def _pair(conn, match_id, *, observed, as_of, p1, p2, book=BOOK, snapshot,
          status="OPEN", system="ODDSPAPI"):
    return (
        _snapshot(conn, match_id, side="PLAYER_1", price=p1, observed=observed,
                  as_of=as_of, book=book, snapshot=snapshot, system=system, status=status),
        _snapshot(conn, match_id, side="PLAYER_2", price=p2, observed=observed,
                  as_of=as_of, book=book, snapshot=snapshot, system=system, status=status),
    )


def _reference(conn, match_id, observed):
    return _pair(conn, match_id, observed=observed, as_of=observed, p1="1.80", p2="2.10",
                 book="PINNACLE", snapshot="multi-reference", system="REHEARSAL_REF")


def _decision(conn, *, match_id, manager, policy_id, run_id, side, price, book,
              as_of, lineage) -> int:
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
                   1.850000, 0.050000, %s, %s, FALSE, 'MULTI_V1', 'MULTI_FEATURES_V1',
                   %s, %s, %s, %s, %s, %s) RETURNING decision_id""",
        (match_id, "PLAYER_1" if side == 1 else "PLAYER_2", side, manager[3],
         Decimal(str(price)), book, manager[4], manager[5], as_of, as_of, run_id,
         manager[6], policy_id, lineage))
    return decision_id


def _link(conn, decision_id, offered_snapshot, reference_ids):
    conn.execute(
        """INSERT INTO decision_odds_snapshots (decision_id, odds_snapshot_id, snapshot_role)
           VALUES (%s, %s, 'OFFERED_SELECTION')""", (decision_id, offered_snapshot))
    for role, ref in zip(("REFERENCE_PLAYER_1", "REFERENCE_PLAYER_2"), reference_ids):
        conn.execute(
            """INSERT INTO decision_odds_snapshots (decision_id, odds_snapshot_id, snapshot_role)
               VALUES (%s, %s, %s)""", (decision_id, ref, role))


def _publish(conn, decision_id, at):
    try:
        return {"published_at": publish_new_bet_decision(
            conn, decision_id=decision_id, published_at=at).isoformat()}
    except PublicationHalted as exc:
        return {"halted": True, "reason": str(exc)}
    except PublicationError as exc:
        return {"refused": True, "reason": str(exc)}


def run(dsn: str, *, sink_dir: Path) -> dict:
    if (urlsplit(dsn).hostname or "").lower() not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("requires a loopback database")
    journey._build_schema(dsn)
    report: dict = {"schema": "multi_fixture_operational_rehearsal_v1",
                    "fixture_day": AO_DAY.isoformat(), "fixtures": {}}

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        for agent, config in ((AGENT_1, A1_CONFIG), (AGENT_2, A2_CONFIG), (AGENT_3, A3_CONFIG)):
            ao._seed_agent_config(conn, agent, config)
        conn.execute(
            """INSERT INTO publication_control_events (action, source, actor, reason, created_at)
               VALUES ('ENABLE', 'OPERATOR', 'multi-rehearsal', 'private multi-fixture rehearsal', %s)""",
            (FIXTURE_TIME,))

        ingest = ingest_api_tennis_source_a_fixtures(
            conn, [_fixture(i) for i in (1, 2, 3)], received_at=FIXTURE_TIME)
        assert ingest.status == "COMPLETED", ingest
        match_ids = [m.match_id for m in ingest.matches]
        assert len(match_ids) == 3, match_ids
        report["slate"] = {"match_ids": match_ids}

        for match_id in match_ids:
            players = conn.execute(
                """SELECT player_1_id, player_2_id FROM match_versions
                   WHERE match_id=%s ORDER BY as_of DESC LIMIT 1""", (match_id,)).fetchone()
            ao._seed_history(conn, player_a=players[0], player_b=players[1],
                             profile=ao.PROFILES["consensus"])

        run_as_of = datetime.now(UTC)
        request = FullSlateRunRequestV1(
            match_ids=tuple(match_ids), as_of=run_as_of,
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
        report["run"] = {"prediction_run_id": slate.prediction_run_id,
                         "run_as_of": run_as_of.isoformat()}

        managers = {}
        for match_id in match_ids:
            row = conn.execute(
                """SELECT manager_status::text, reason_code::text, selected_side,
                          consensus_probability, active_agent_count, abstaining_agent_count,
                          manager_consensus_result_id
                   FROM manager_consensus_results
                   WHERE prediction_run_id=%s AND match_id=%s""",
                (slate.prediction_run_id, match_id)).fetchone()
            assert row is not None and row[0] == "CONSENSUS", (match_id, row)
            managers[match_id] = row
        report["manager_consensus_count"] = len(managers)

        policy_id = _scalar(
            conn,
            """INSERT INTO market_policy_versions (policy_key, policy_version,
                      atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
                      long_price_min_edge_pct, default_devig_method,
                      sharp_reference_policy_code, odds_max_staleness_minutes, type_b_enabled,
                      odds_two_sided_required)
               VALUES ('MULTI', 'v1', 0.02, 0.03, 3.0, 0.04, 'POWER', 'PINNACLE', %s, FALSE, TRUE)
               RETURNING market_policy_version_id""", (TTL,))
        observed = FIXTURE_TIME + timedelta(minutes=30)
        decision_as_of = observed + timedelta(minutes=5)
        sink = IsolatedDeliverySink(sink_dir)

        match_a, match_b, match_c = match_ids
        references = {m: _reference(conn, m, observed) for m in match_ids}

        # ---- fixture A: valid pair, publish, deliver, settle ----------------
        pair_a = _pair(conn, match_a, observed=observed, as_of=observed,
                       p1="2.05", p2="1.90", snapshot="multi-a")
        selection_a = select_offer(
            [q for q in load_match_quotes(conn, match_a)
             if q.source_system == "ODDSPAPI" and q.bookmaker_code == BOOK],
            match_id=match_a, selected_side=managers[match_a][2],
            decision_as_of=decision_as_of, max_staleness_minutes=TTL)
        assert selection_a.admissible, selection_a
        decision_a = _decision(
            conn, match_id=match_a, manager=managers[match_a], policy_id=policy_id,
            run_id=slate.prediction_run_id, side=managers[match_a][2],
            price=selection_a.decimal_price, book=BOOK, as_of=decision_as_of,
            lineage="multi-a-lineage")
        _link(conn, decision_a, pair_a[0], references[match_a])
        first = _publish(conn, decision_a, observed + timedelta(minutes=10))
        second = _publish(conn, decision_a, observed + timedelta(minutes=15))
        report["fixtures"]["A_valid_price"] = {
            "manager_side": managers[match_a][2],
            "price": str(selection_a.decimal_price),
            "publication": first,
            "duplicate_publication_same_timestamp": first.get("published_at") == second.get("published_at"),
        }
        assert "published_at" in first and first == second or first["published_at"] == second["published_at"]

        payload = json.dumps({"match_id": match_a, "decision_id": decision_a,
                              "price": str(selection_a.decimal_price)},
                             sort_keys=True).encode()
        identifiers_a = {"fixture_id": str(match_a), "decision_id": str(decision_a),
                         "offer_id": f"{BOOK}:{match_a}:MATCH_WINNER:{managers[match_a][2]}"}
        delivery = journey._deliver_with_retry(sink, payload=payload,
                                               identifiers=identifiers_a, fail_first=True)
        repeated = sink.deliver(payload=payload, identifiers=identifiers_a)
        report["fixtures"]["A_valid_price"]["delivery"] = {
            "attempts": delivery["attempts"],
            "simulated_failure": delivery["failure"],
            "messages": delivery["send_count"],
            "idempotent": repeated["message_id"] == delivery["receipt"]["message_id"],
            "duplicates": sink.duplicate_message_ids(),
        }
        assert delivery["send_count"] == 1 and not sink.duplicate_message_ids()

        # ---- fixture B: price changes before publication --------------------
        pair_b_open = _pair(conn, match_b, observed=observed, as_of=observed,
                            p1="2.05", p2="1.90", snapshot="multi-b-1")
        decision_b = _decision(
            conn, match_id=match_b, manager=managers[match_b], policy_id=policy_id,
            run_id=slate.prediction_run_id, side=managers[match_b][2],
            price="2.05" if managers[match_b][2] == 1 else "1.90", book=BOOK,
            as_of=decision_as_of, lineage="multi-b-lineage")
        _link(conn, decision_b, pair_b_open[0], references[match_b])
        _pair(conn, match_b, observed=observed + timedelta(minutes=6),
              as_of=observed + timedelta(minutes=6), p1="1.95", p2="2.00",
              snapshot="multi-b-2")
        publication_b = _publish(conn, decision_b, observed + timedelta(minutes=10))
        report["fixtures"]["B_price_changed"] = {"publication": publication_b}
        assert publication_b.get("refused"), publication_b

        # ---- fixture C: receipt after the decision clock, then restart ------
        late_observed = observed
        late_as_of = decision_as_of + timedelta(minutes=5)
        _pair(conn, match_c, observed=late_observed, as_of=late_as_of,
              p1="2.10", p2="1.85", snapshot="multi-c-late")
        quotes_c = [q for q in load_match_quotes(conn, match_c)
                    if q.source_system == "ODDSPAPI" and q.bookmaker_code == BOOK]
        at_decision = select_offer(quotes_c, match_id=match_c,
                                   selected_side=managers[match_c][2],
                                   decision_as_of=decision_as_of,
                                   max_staleness_minutes=TTL)
        delayed = delayed_receipt_candidates(quotes_c, match_id=match_c,
                                             decision_as_of=decision_as_of,
                                             max_staleness_minutes=TTL)
        report["fixtures"]["C_delayed_receipt"] = {
            "admissible_at_decision": at_decision.admissible,
            "delayed_candidates": len(delayed),
        }
        assert not at_decision.admissible and delayed

        # No decision is persisted from the delayed receipt: it was not visible to
        # the decision clock, and the correct behaviour is to withhold, not to
        # create a BET that could later be settled as if it had been issued.

    # ---- simulated process restart: reopen the database --------------------
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        quotes_c = [q for q in load_match_quotes(conn, match_c)
                    if q.source_system == "ODDSPAPI" and q.bookmaker_code == BOOK]
        selection_c = select_offer(quotes_c, match_id=match_c,
                                   selected_side=managers[match_c][2],
                                   decision_as_of=late_as_of,
                                   max_staleness_minutes=TTL)
        assert selection_c.admissible, selection_c
        decision_c2 = _decision(
            conn, match_id=match_c, manager=managers[match_c], policy_id=policy_id,
            run_id=slate.prediction_run_id, side=managers[match_c][2],
            price=selection_c.decimal_price, book=BOOK, as_of=late_as_of,
            lineage="multi-c-lineage-2")
        _link(conn, decision_c2,
              selection_c.pair.player_1.odds_snapshot_id if managers[match_c][2] == 1
              else selection_c.pair.player_2.odds_snapshot_id, references[match_c])
        published_c = _publish(conn, decision_c2, late_as_of + timedelta(minutes=1))
        assert "published_at" in published_c, published_c
        report["fixtures"]["C_delayed_receipt"]["published_after_restart"] = published_c

        # ---- settlement: A and C, each exactly once ------------------------
        result_observed = datetime(2027, 1, 18, 15, 0, tzinfo=UTC)
        for match_id, side in ((match_a, managers[match_a][2]),
                               (match_c, managers[match_c][2])):
            conn.execute(
                """INSERT INTO match_result_observations (match_id, outcome_status, winner_side,
                          sets_won_player_1, sets_won_player_2, games_won_player_1,
                          games_won_player_2, scoreline_text, source_observed_at, as_of, ingested_at)
                   VALUES (%s, 'COMPLETED', %s, 2, 0, 12, 7, '6-3 6-4', %s, %s, %s)""",
                (match_id, side, result_observed, result_observed, result_observed))
        first_settle = settle_type_a_match_winner_decisions(conn, settled_at=result_observed + timedelta(hours=1))
        second_settle = settle_type_a_match_winner_decisions(conn, settled_at=result_observed + timedelta(hours=2))
        settlements = conn.execute(
            "SELECT settlement_status::text, count(*) FROM decision_settlements GROUP BY 1").fetchall()
        report["settlement"] = {"first_inserted": first_settle.inserted,
                                "second_inserted": second_settle.inserted,
                                "by_status": dict(settlements)}
        assert first_settle.inserted == 2 and second_settle.inserted == 0

        # ---- dashboard reconciliation across the slate ---------------------
        # The Value overlay is the decision-time ledger: it surfaces every BET
        # decision, including one refused at publication, and exposes
        # ``published_at`` so the delivery view can filter. Asserted as documented
        # behaviour plus an explicit published/unpublished split, rather than
        # silently changing product semantics here.
        picks = get_issued_market_decisions(conn, AO_DAY)
        issued = sorted(picks)
        published = sorted(m for m in issued if picks[m].published_at is not None)
        report["dashboard"] = {
            "issued_match_ids": issued,
            "published_match_ids": published,
            "prices": {str(m): str(picks[m].market_decimal_price) for m in issued},
            "observation": ("the Value overlay lists decision-time BET rows; "
                            "unpublished decisions carry published_at = null and must be "
                            "filtered by any delivery or customer view"),
        }
        assert issued == sorted(match_ids), issued
        assert published == sorted([match_a, match_c]), published
        assert picks[match_a].market_decimal_price == selection_a.decimal_price
        assert picks[match_c].market_decimal_price == selection_c.decimal_price
        assert picks[match_b].published_at is None

        # ---- HALT, then restart and re-read ---------------------------------
        conn.execute(
            """INSERT INTO publication_control_events (action, source, actor, reason, created_at)
               VALUES ('HALT', 'OPERATOR', 'multi-rehearsal', 'rehearsal halt', %s)""",
            (observed + timedelta(hours=1),))

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SET search_path TO public")
        state = load_publication_control_state(conn)
        halt_decision = _decision(
            conn, match_id=match_b, manager=managers[match_b], policy_id=policy_id,
            run_id=slate.prediction_run_id, side=managers[match_b][2],
            price="2.05" if managers[match_b][2] == 1 else "1.90", book=BOOK,
            as_of=decision_as_of, lineage="multi-halt-lineage")
        _link(conn, halt_decision, pair_b_open[0], references[match_b])
        halted = _publish(conn, halt_decision, observed + timedelta(minutes=10))
        published_rows = _scalar(
            conn, "SELECT count(*) FROM decisions WHERE published_at IS NOT NULL")
        report["halt"] = {"state_enabled_after_restart": state.enabled,
                          "publication": halted, "published_rows": published_rows}
        assert state.enabled is False and halted.get("halted") is True
        assert published_rows == 2

        performance = conn.execute(
            """SELECT count(*) FILTER (WHERE d.decision_status='BET'),
                      count(s.decision_id),
                      count(*) FILTER (WHERE s.settlement_status='WON')
               FROM decisions d LEFT JOIN decision_settlements s USING (decision_id)
               WHERE d.prediction_run_id=%s""", (slate.prediction_run_id,)).fetchone()
        report["reporting"] = {"bet_decisions": performance[0],
                               "settled": performance[1], "won": performance[2]}
        assert performance[1] == 2 and performance[2] == 2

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
