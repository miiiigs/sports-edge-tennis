"""Brian's controlled price sequence, using real PostgreSQL and pricing paths.

Synthetic fixtures only; never a live provider request or production publication.
Runner files pinned to 7dd6cb4; dashboard files pinned to bf855d0.
"""
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from copy import deepcopy
import json
import importlib
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
from sports_edge_tennis.dashboard.app import _pick_payload
from sports_edge_tennis.dashboard.picks import build_today_picks
from sports_edge_tennis.dashboard.read_model import get_issued_day_state, get_issued_market_decisions, get_issued_bet_decisions
from sports_edge_tennis.market import ensure_market_policy_version_v1, evaluate_and_persist_market_slate
from sports_edge_tennis.market.persistence import load_match_winner_odds
from sports_edge_tennis.market.type_b import _best_offered, evaluate_type_b_match
from sports_edge_tennis.odds.normalizer import source_snapshot_id
from sports_edge_tennis.odds.providers.oddspapi_tennis import build_oddspapi_tennis_observation
from test_dashboard_issued_picks_postgres import _fv, _seed_match, _seed_configs, A1, A2, A3, SHARP
from sports_edge_tennis.agents.contracts import AGENT_PROBABILITY_REPRESENTATIONS

from test_oddspapi_tennis_provider import _event

def _seed_trace_run(conn, as_of, targets, configs):
    """targets: list of (match_id, a1_side, a1_prob, a2_side, a2_prob); A3 abstains."""
    run_id = _fv(conn, "INSERT INTO prediction_runs (run_status, as_of, started_at, prediction_contract_version) VALUES ('RUNNING',%s,%s,'predictive_agent_result_v1') RETURNING prediction_run_id", (as_of, as_of))
    with conn.transaction():
        conn.execute("SET CONSTRAINTS fk_predictions_prediction_run_finalization DEFERRED")
        for mid, a1s, a1p, a2s, a2p in targets:
            conn.execute("INSERT INTO prediction_run_targets (prediction_run_id, match_id) VALUES (%s,%s)", (run_id, mid))
            for code, side, prob in ((A1, a1s, a1p), (A2, a2s, a2p)):
                cfg = configs[code]
                conn.execute(
                    """
                    INSERT INTO predictions (match_id, prediction_run_id, agent_config_version_id, agent_code,
                        prediction_status, selection_side, win_probability, probability_representation,
                        model_version, feature_version, as_of, prediction_locked_at, created_at)
                    VALUES (%s,%s,%s,%s,'PREDICTED',%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (mid, run_id, cfg["id"], code, side, D(prob), AGENT_PROBABILITY_REPRESENTATIONS[code], cfg["model"], cfg["feature"], as_of, as_of, as_of),
                )
            cfg = configs[A3]
            conn.execute(
                """
                INSERT INTO predictions (match_id, prediction_run_id, agent_config_version_id, agent_code,
                    prediction_status, selection_side, win_probability, probability_representation,
                    model_version, feature_version, as_of, prediction_locked_at, created_at)
                VALUES (%s,%s,%s,%s,'ABSTAINED',NULL,NULL,NULL,%s,%s,%s,%s,%s)
                """,
                (mid, run_id, cfg["id"], A3, cfg["model"], cfg["feature"], as_of, as_of, as_of),
            )
        conn.execute("UPDATE prediction_runs SET run_status='COMPLETED', prediction_finalized_at=%s, ended_at=%s WHERE prediction_run_id=%s", (as_of, as_of, run_id))
    return run_id


def _seed_trace_manager(conn, run_id, match_id, as_of, *, status, side=None, prob=None, reason="NONE", spread="0.02"):
    policy_id = _fv(conn, "SELECT manager_policy_version_id FROM manager_policy_versions ORDER BY manager_policy_version_id LIMIT 1")
    conn.execute(
        """
        INSERT INTO manager_consensus_results (prediction_run_id, match_id, manager_policy_version_id,
            manager_status, selected_side, consensus_probability, active_agent_count,
            abstaining_agent_count, probability_spread, reason_code, as_of, created_at)
        VALUES (%s,%s,%s,%s,%s,%s,2,1,%s,%s,%s,%s)
        """,
        (run_id, match_id, policy_id, status, side, D(prob) if prob else None, D(spread), reason, as_of, as_of),
    )



def test_normal_runner_to_customer_trace_with_raw_only_suspension(db, monkeypatch):
    t0=(datetime.now(UTC)+timedelta(minutes=1)).replace(microsecond=0)
    # Avoid UTC midnight boundary in CI.
    if t0.hour==23 and t0.minute>50:
        t0=t0.replace(hour=0,minute=0)+timedelta(days=1)
    times=[t0+timedelta(minutes=i) for i in range(5)]
    mid=_seed_match(db,"Dec02Trace",t0+timedelta(hours=2),match_version_seen=t0)
    # Explicit synthetic provider-to-canonical binding for the positive control.
    p1,p2=db.execute("SELECT player_1_id,player_2_id FROM match_versions WHERE match_id=%s",(mid,)).fetchone()
    for external,canonical in (("101",p1),("202",p2)):
        db.execute("INSERT INTO player_source_ids (player_id,source_system,source_player_id) VALUES (%s,'ODDSPAPI',%s)",(canonical,external))
    configs=_seed_configs(db)
    policy=ensure_market_policy_version_v1(db)
    mapping=_fv(db,"""INSERT INTO provider_bookmaker_mappings
      (provider_code,provider_bookmaker_key,mapping_version,bookmaker_code,normalization_class,effective_from)
      VALUES ('ODDSPAPI','bet365',1,'BET365','OFFERED',%s)
      RETURNING provider_bookmaker_mapping_id""",(t0-timedelta(days=1),))
    ingest=_fv(db,"""INSERT INTO ingest_runs(source_system,source_dataset,started_at,finished_at,status)
      VALUES ('ODDSPAPI','synthetic-dec02',%s,%s,'COMPLETED') RETURNING ingest_run_id""",(t0,t0))
    trace=[]
    dashboard=importlib.import_module('sports_edge_tennis.dashboard.app')
    production=importlib.import_module('sports_edge_tennis.dashboard.production_app')
    monkeypatch.setenv('TENNIS_DASHBOARD_BASIC_AUTH_ENABLED','1')
    monkeypatch.setenv('TENNIS_DASHBOARD_BASIC_AUTH_USERNAME','trace')
    monkeypatch.setenv('TENNIS_DASHBOARD_BASIC_AUTH_PASSWORD','local-trace-password')
    monkeypatch.setattr(dashboard,'DEMO_MODE',False)
    monkeypatch.setattr(dashboard,'_load_guide_odds',lambda *args: {})
    monkeypatch.setattr(dashboard,'_load_issued_model_pick_results',lambda *args: {})
    monkeypatch.setattr(dashboard,'_load_aligned_day_summary',lambda *args: None)
    monkeypatch.setattr(dashboard,'_load_upcoming',lambda: [])
    monkeypatch.setattr(dashboard,'_load_live_health',lambda: None)
    monkeypatch.setattr(dashboard,'_latest_activity',lambda: None)
    client=TestClient(production.app)
    auth=('trace','local-trace-password')
    day=t0.date().isoformat()
    opened=None
    for index,(when,price) in enumerate(zip(times,("2.10","1.90","1.48","1.47",None))):
        event=deepcopy(_event())
        event["bookmakerOdds"]["bet365"]["bookmakerIsActive"]=price is not None
        event["bookmakerOdds"]["bet365"]["suspended"]=price is None
        if price is not None:
            event["bookmakerOdds"]["bet365"]["markets"]["121"]["outcomes"]["122"]["players"]["0"]["price"]=price
        if price is None:
            event["bookmakerOdds"]["bet365"]["markets"] = {}
        obs=build_oddspapi_tennis_observation(event_payload=event,received_at=when,
              response_id=f"dec02-{index}:BOOK:bet365",allowed_bookmakers=("bet365",))
        raw=_fv(db,"""INSERT INTO raw_odds_observations
          (ingest_run_id,provider_code,provider_event_id,provider_observation_key,
           received_at,observation_time,observation_time_basis,payload_hash,payload_json,
           adapter_version,normalizer_version)
          VALUES (%s,'ODDSPAPI',%s,%s,%s,%s,'RECEIVE_TIME',%s,%s,'test','test')
          RETURNING raw_odds_observation_id""",(ingest,obs.provider_event_id,obs.provider_observation_key,
          when,obs.observation_time,f"dec02-hash-{index}",Jsonb(obs.payload)))
        if price is not None:
            assert len(obs.markets)==1
            snap=source_snapshot_id(observation=obs,market=obs.markets[0])
            for side,value in (("PLAYER_1","1.83"),("PLAYER_2",price)):
                db.execute("""INSERT INTO odds_snapshots
                  (match_id,source_system,bookmaker_code,market_type,selection_type,decimal_price,
                   market_status,source_snapshot_id,source_observed_at,as_of,ingested_at,
                   raw_odds_observation_id,provider_bookmaker_mapping_id,odds_origin)
                  VALUES (%s,'OFFERED','BET365','MATCH_WINNER',%s,%s,'OPEN',%s,%s,%s,%s,%s,%s,'LIVE_PROVIDER')""",
                  (mid,side,D(value),snap,when,when,when,raw,mapping))
        else:
            assert not obs.markets
            assert db.execute("SELECT count(*) FROM odds_snapshots WHERE raw_odds_observation_id=%s",(raw,)).fetchone()[0]==0
        for side in ("PLAYER_1","PLAYER_2"):
            db.execute("""INSERT INTO odds_snapshots
              (match_id,source_system,bookmaker_code,market_type,selection_type,decimal_price,
               market_status,source_snapshot_id,source_record_hash,source_observed_at,as_of,ingested_at,odds_origin)
              VALUES (%s,'SHARP','PINNACLE','MATCH_WINNER',%s,2.00,'OPEN',%s,%s,%s,%s,%s,'HISTORICAL')""",
              (mid,side,f"sharp-{index}",f"sharp-{index}-{side}",when,when,when))
        run=_seed_trace_run(db,when,[(mid,2,"0.72",2,"0.70")],configs)
        _seed_trace_manager(db,run,mid,when,status="CONSENSUS",side=2,prob="0.71")
        evaluate_and_persist_market_slate(db,prediction_run_id=run,
            market_policy_version_id=policy.market_policy_version_id,decision_as_of=when,
            market_execution_now=when,sharp_reference=SHARP)
        decision=db.execute("""SELECT decision_status::text,market_decimal_price,published_at,
           min_acceptable_odds FROM decisions WHERE prediction_run_id=%s""",(run,)).fetchone()
        quotes=load_match_winner_odds(db,match_id=mid,decision_as_of=when)
        secondary=_best_offered(quotes,selection_side=2,decision_as_of=when,policy=policy,sharp_reference=SHARP)
        signals=evaluate_type_b_match(match_id=mid,policy=policy,competition_tier="ATP_250",
             sharp_reference=SHARP,odds_snapshots=quotes,decision_as_of=when)
        state=get_issued_day_state(db,t0.date())
        ledger=get_issued_market_decisions(db,t0.date(),current_at=when)
        card=build_today_picks(state.matches,ledger).picks[0]
        payload=_pick_payload(card)
        row={"utc":when.isoformat(),"raw_id":raw,"run_id":run,"raw_price":price,
             "decision":decision[0],"decision_price":str(decision[1]) if decision[1] is not None else None,
             "published_at":str(decision[2]) if decision[2] else None,
             "min_acceptable_odds":str(decision[3]) if decision[3] else None,
             "customer_player":payload["player"],"customer_current_price":payload["offered_price"],
             "actionable":payload["is_actionable_bet"],"issued_history_price":payload["issued_price"],
             "secondary_selected_price":str(secondary.decimal_price) if secondary else None,
             "secondary_signal_count":len(signals)}
        # Inject real PG state/ledger results into the actual authenticated HTTP
        # routes. No live DB, external network or graphical browser is used.
        monkeypatch.setattr(dashboard,'_load_state',lambda *args: state)
        monkeypatch.setattr(dashboard,'_load_issued_market_overlay',lambda *args: ledger)
        assert client.get('/today',params={'date':day}).status_code==401
        today=client.get('/today',params={'date':day},auth=auth)
        value=client.get('/value',params={'date':day},auth=auth)
        today_api=client.get('/api/dashboard/today',params={'date':day},auth=auth)
        value_api=client.get('/api/dashboard/value',params={'date':day},auth=auth)
        assert all(r.status_code==200 for r in (today,value,today_api,value_api))
        assert all('no-store' in r.headers.get('cache-control','') for r in (today,value,today_api,value_api))
        current=today_api.json()['picks'][0]
        values=value_api.json()['value_bets']
        assert current['player']==payload['player']
        assert current['offered_price']==payload['offered_price']
        assert current['stake']==payload['stake']
        if opened is None:
            opened=today.text
        assert '2.10' in opened  # saved response does not update; not a browser test
        row.update(today_http=today.status_code,value_http=value.status_code,
                   today_book=current['bookmaker'],today_stake=current['stake'],
                   value_count=len(values),old_response_retains_2_10=('2.10' in opened))
        trace.append(row)
        print('DEC02_PRICE_TRACE '+json.dumps(row),flush=True)
        if price is not None and D(price)>=D('1.478873'):
            assert decision[0]=='BET' and decision[1]==D(price) and decision[2]==when
            assert payload['is_actionable_bet'] and D(payload['offered_price'])==D(price)
            assert secondary and secondary.decimal_price==D(price)
            assert len(values)==1 and values[0]['bookmaker']=='BET365'
            assert D(values[0]['offered_price'])==D(price)
            assert current['stake'] and values[0]['stake']
            assert 'Offered odds' in value.text and 'BET365' in value.text
        else:
            assert decision[0]=='NO_BET' and decision[2] is None
            assert not payload['is_actionable_bet'] and payload['offered_price'] is None
            assert current['stake'] is None and not values
            assert 'No value bets today' in value.text
            assert 'Historical only, no current offer' in today.text
            assert D(payload['issued_price'])==D('1.48')
            if price is None:
                assert secondary is None
            else:
                assert secondary and secondary.decimal_price==D('1.47')
        if index == 0:
            # Reference changes alone must withdraw a still-current offered
            # pair. Test the real persisted read model, not a UI boolean mock.
            later = when + timedelta(seconds=10)
            db.execute("""INSERT INTO odds_snapshots
              (match_id,source_system,bookmaker_code,market_type,selection_type,decimal_price,
               market_status,source_snapshot_id,source_record_hash,source_observed_at,as_of,ingested_at,odds_origin)
              VALUES (%s,'SHARP','PINNACLE','MATCH_WINNER','PLAYER_1',2.00,'OPEN',
                'sharp-interim','sharp-interim-1',%s,%s,%s,'HISTORICAL')""",(mid,later,later,later))
            withheld = build_today_picks(state.matches,get_issued_market_decisions(db,t0.date(),current_at=later)).picks[0]
            hidden = _pick_payload(withheld)
            assert not hidden["is_actionable_bet"] and hidden["offered_price"] is None
            assert hidden["stake"] is None and D(hidden["issued_price"])==D("2.10")
    history=get_issued_bet_decisions(db,t0.date())
    assert history[mid].market_decimal_price==D("2.10")
    assert history[mid].published_at==times[0]
    assert db.execute("""SELECT count(*) FROM decisions WHERE match_id=%s
        AND published_at IS NOT NULL""",(mid,)).fetchone()[0]==3
