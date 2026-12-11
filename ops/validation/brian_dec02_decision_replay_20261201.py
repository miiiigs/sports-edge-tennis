"""Read-only 15-decision replay. Run against the isolated operational candidate, not live code.
No writes, provider calls, publication or deployment. Output must stay private pending rights.
"""
from __future__ import annotations
import argparse
from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime, UTC
import hashlib, importlib.util, json, os, sys
from pathlib import Path
import psycopg
from sports_edge_tennis.market.contracts import OddsSnapshotV1, SharpReferenceSpec
from sports_edge_tennis.market.evaluator import (evaluate_market_match, _canonical_decision_truth, _load_existing_market_decisions)
from sports_edge_tennis.market.persistence import load_manager_slate, load_market_policy_version
from sports_edge_tennis.market.inactive_book_guard import exact_feed, inactive_snapshot_ids, raw_suspension_snapshot_ids
DEPLOYED_SHA='a28af39b97ed529272d466d9d02e6cef603d6dd3'
DEPLOYED_EVALUATOR_BLOB='8f0786c0a13d6bd0577554548d96520150d2cd5f'

def load_deployed_evaluator(path):
    raw=path.read_bytes()
    blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\x00'+raw).hexdigest()
    if blob!=DEPLOYED_EVALUATOR_BLOB: raise ValueError('deployed evaluator blob mismatch')
    name='b365_deployed_evaluator_control'
    spec=importlib.util.spec_from_file_location(name,path)
    if spec is None or spec.loader is None: raise ValueError('invalid control module')
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module
    spec.loader.exec_module(module)
    return module.evaluate_market_match

FROZEN={11923:86477,17581:123986,17589:124017,17610:124078,17636:124158,17667:124222,17693:124278,44717:139588,46770:141402,46879:141570,46942:141740,50825:146157,51306:146623,51336:146627,51386:146635}
EXPECTED={11923:(131038,'BET'),17581:(132128,'NO_BET'),17610:(132128,'NO_BET'),17636:(132128,'NO_BET'),17667:(132128,'NO_BET'),17693:(132128,'NO_BET'),17589:(132140,'BET'),44717:(134052,'BET'),46770:(134172,'NO_BET'),46879:(134172,'NO_BET'),46942:(134172,'NO_BET'),50825:(134416,'BET'),51306:(134438,'BET'),51336:(134438,'BET'),51386:(134438,'BET')}
SQL='''SELECT o.odds_snapshot_id,o.match_id,o.source_system,o.bookmaker_code,o.market_type::text,o.selection_type::text,
 o.decimal_price,o.market_status::text,o.booksum,o.source_snapshot_id,o.source_observed_at,o.as_of,
 r.provider_code,r.payload_json,r.provider_event_id,r.provider_observation_key,r.observation_time,r.received_at,r.raw_odds_observation_id
 FROM odds_snapshots o JOIN raw_odds_observations r USING(raw_odds_observation_id)
 WHERE o.match_id=%s AND o.market_type='MATCH_WINNER' AND o.source_observed_at<=%s AND o.as_of<=%s
 AND o.ingested_at<=%s AND o.created_at<=%s AND r.received_at<=%s AND r.created_at<=%s
 ORDER BY o.odds_snapshot_id'''
REFERENCE_ROLES=('REFERENCE_PLAYER_1','REFERENCE_PLAYER_2')
def linked_price_evidence(truth, quotes):
    """Report the exact linked prices, not today's quote or fixture-level join."""
    by_id={q.odds_snapshot_id:q for q in quotes}
    return {role: {'snapshot_id':sid,
                   'price':by_id[sid].decimal_price if sid in by_id else None,
                   'bookmaker':by_id[sid].bookmaker_code if sid in by_id else None,
                   'source_system':by_id[sid].source_system if sid in by_id else None,
                   'selection':by_id[sid].selection_type if sid in by_id else None,
                   'observed_at':by_id[sid].source_observed_at if sid in by_id else None,
                   'as_of':by_id[sid].as_of if sid in by_id else None,
                   'available_by_cutoff':sid in by_id}
            for role,sid in truth.lineage}

ECONOMIC_FIELDS=('decision_status','reason_code','selection_side','market_decimal_price','price_source_system','price_bookmaker_code','sharp_reference_price','edge_pct','min_acceptable_odds','suggested_stake_fraction')
def evaluate_one(conn, did, affected, deployed_evaluate):
    result={'decision_id':did,'affected_snapshot_id':affected,'classification':'INDETERMINATE','expected_match_id':EXPECTED[did][0],'expected_original_status':EXPECTED[did][1]}
    row=conn.execute('SELECT prediction_run_id,match_id,as_of,manager_consensus_result_id,market_policy_version_id,published_at FROM decisions WHERE decision_id=%s',(did,)).fetchone()
    if not row: return {**result,'reason':'MISSING_ORIGINAL_DECISION'}
    rid,mid,cutoff,manager_id,policy_id,published=row
    result.update(match_id=mid,prediction_run_id=rid,decision_as_of=cutoff,published_at=published,market_policy_version_id=policy_id)
    if mid!=EXPECTED[did][0]: return {**result,'reason':'FROZEN_FIXTURE_MISMATCH'}
    if None in (rid,manager_id,policy_id): return {**result,'reason':'MISSING_ORIGINAL_LINKAGE'}
    truths=[r for r in _load_existing_market_decisions(conn,rid).values() if r.decision_id==did]
    if len(truths)!=1: return {**result,'reason':'STORED_DECISION_NOT_UNIQUE'}
    truth=truths[0]
    result.update(original=asdict(truth), original_status=truth.decision_status, original_bookmaker=truth.price_bookmaker_code, original_price=truth.market_decimal_price, counterfactual=None)
    if truth.decision_status!=EXPECTED[did][1]: return {**result,'reason':'FROZEN_ORIGINAL_STATUS_MISMATCH'}
    policy=load_market_policy_version(conn,market_policy_version_id=policy_id)
    result.update(original_policy=asdict(policy),original_selected_side=truth.selection_side)
    if ('OFFERED_SELECTION',affected) not in truth.lineage: return {**result,'reason':'FROZEN_AFFECTED_LINK_MISMATCH'}
    manager=[r for r in load_manager_slate(conn,prediction_run_id=rid) if r.manager_consensus_result_id==manager_id and r.match_id==mid]
    if len(manager)!=1: return {**result,'reason':'ORIGINAL_MANAGER_NOT_UNIQUE'}
    # Bind the original forecast to the decision's exact run, not merely its
    # fixture. Require the entire canonical forecast matrix to have existed
    # at decision cutoff, and report the exact original prediction IDs.
    run=conn.execute('''SELECT as_of,run_status::text,prediction_finalized_at
        FROM prediction_runs WHERE prediction_run_id=%s''',(rid,)).fetchone()
    if not run or run[1]!='COMPLETED' or run[0]>cutoff or run[2] is None or run[2]>cutoff:
        return {**result,'reason':'ORIGINAL_RUN_NOT_PROVEN_FINALIZED_BY_CUTOFF'}
    forecasts=conn.execute('''SELECT prediction_id,agent_code::text,as_of,
        prediction_locked_at,created_at FROM predictions
        WHERE prediction_run_id=%s AND match_id=%s ORDER BY agent_code''',(rid,mid)).fetchall()
    result['original_prediction_ids']=[r[0] for r in forecasts]
    result['original_prediction_clocks']=[{'prediction_id':r[0],'agent':r[1],'as_of':r[2],'locked_at':r[3],'created_at':r[4]} for r in forecasts]
    expected_agents={'AGENT_1_SURFACE_ELO','AGENT_2_HIERARCHICAL_MARKOV','AGENT_3_INTRANSITIVITY'}
    if len(forecasts)!=3 or {r[1] for r in forecasts}!=expected_agents:
        return {**result,'reason':'ORIGINAL_RUN_FORECAST_MATRIX_INCOMPLETE'}
    if any(any(v is None or v>cutoff for v in r[2:]) for r in forecasts):
        return {**result,'reason':'ORIGINAL_RUN_FORECAST_NOT_PROVEN_AVAILABLE_BY_CUTOFF'}
    clocks=conn.execute('''SELECT m.created_at,p.created_at FROM manager_consensus_results m CROSS JOIN market_policy_versions p WHERE m.manager_consensus_result_id=%s AND p.market_policy_version_id=%s''',(manager_id,policy_id)).fetchone()
    if not clocks or any(c is None or c>cutoff for c in clocks): return {**result,'reason':'MANAGER_OR_POLICY_NOT_PROVEN_AVAILABLE_BY_CUTOFF'}
    tier=conn.execute('''SELECT mv.competition_tier::text, p1.canonical_name,p2.canonical_name FROM match_versions mv JOIN players p1 ON p1.player_id=mv.player_1_id JOIN players p2 ON p2.player_id=mv.player_2_id WHERE mv.match_id=%s AND mv.as_of<=%s AND mv.source_observed_at<=%s AND mv.ingested_at<=%s AND mv.created_at<=%s ORDER BY mv.as_of DESC,mv.match_version_id DESC LIMIT 1''',(mid,cutoff,cutoff,cutoff,cutoff)).fetchone()
    if not tier: return {**result,'reason':'ORIGINAL_TIER_NOT_PROVEN_AVAILABLE'}
    result['original_selected_player']=tier[truth.selection_side] if truth.selection_side in (1,2) else None
    rows=conn.execute(SQL,(mid,*([cutoff]*6))).fetchall()
    quotes=[OddsSnapshotV1(*r[:12]) for r in rows]
    lineage=[(r[9],r[13],r[14],r[15],r[16],r[17],r[18],r[0]) for r in rows if r[12]=='ODDSPAPI']
    result['original_linked_prices']=linked_price_evidence(truth,quotes)
    missing=[role for role in (*REFERENCE_ROLES,'OFFERED_SELECTION')
             if not result['original_linked_prices'].get(role,{}).get('available_by_cutoff')]
    if missing:
        return {**result,'reason':'ORIGINAL_LINKED_PRICE_NOT_PROVEN_AVAILABLE_BY_CUTOFF',
                'missing_price_roles':missing}
    affected_lineage=[r for r in lineage if r[-1]==affected]
    if len(affected_lineage)!=1 or exact_feed(affected_lineage[0][1],affected_lineage[0][0],
             affected_lineage[0][2],affected_lineage[0][3],affected_lineage[0][4]) is None:
        return {**result,'reason':'AFFECTED_RAW_FEED_LINEAGE_UNVERIFIED'}
    blocked=inactive_snapshot_ids(lineage)
    if lineage:
        raw_rows=conn.execute('''SELECT payload_json,provider_event_id,received_at,raw_odds_observation_id
          FROM raw_odds_observations WHERE provider_code='ODDSPAPI'
          AND provider_event_id=ANY(%s) AND received_at >= %s
          AND observation_time<=%s AND received_at<=%s AND created_at<=%s''',
          (sorted({r[2] for r in lineage}),min(r[5] for r in lineage),cutoff,cutoff,cutoff)).fetchall()
        blocked.update(raw_suspension_snapshot_ids(lineage,raw_rows))
    result['original_affected_snapshot_blocked']=affected in blocked
    policy=load_market_policy_version(conn,market_policy_version_id=policy_id)
    kwargs=dict(manager_row=manager[0],policy=policy,competition_tier=tier[0],sharp_reference=SharpReferenceSpec('SHARP','PINNACLE'),decision_as_of=cutoff)
    baseline=_canonical_decision_truth(deployed_evaluate(odds_snapshots=quotes,**kwargs),decision_id=did)
    result.update(original_status=truth.decision_status,available_snapshot_count=len(quotes),excluded_snapshot_ids=sorted(blocked))
    if baseline!=truth:
        return {**result,'reason':'ORIGINAL_DECISION_REPLAY_MISMATCH','baseline_mismatched_fields':[k for k,v in asdict(truth).items() if asdict(baseline)[k]!=v]}
    alternative=_canonical_decision_truth(evaluate_market_match(odds_snapshots=[replace(q,market_status='SUSPENDED') if q.odds_snapshot_id in blocked else q for q in quotes],**kwargs),decision_id=did)
    changed=[k for k in ECONOMIC_FIELDS if getattr(truth,k)!=getattr(alternative,k)]
    result['corrected_linked_prices']=linked_price_evidence(alternative,quotes)
    result['decision_status_changed']=truth.decision_status!=alternative.decision_status
    result['offered_price_changed']=(truth.market_decimal_price,truth.price_bookmaker_code,truth.price_source_system)!=(alternative.market_decimal_price,alternative.price_bookmaker_code,alternative.price_source_system)
    if affected not in blocked:
        return {**result,'reason':'EXACT_INACTIVE_FLAG_NOT_REPRODUCED','computed_counterfactual_unverified':asdict(alternative)}
    return {**result,'classification':'CHANGED' if changed else 'UNCHANGED','reason':'EXACT_BASELINE_REPRODUCED', 'economic_fields_changed':changed,'lineage_changed':truth.lineage!=alternative.lineage,'original':asdict(truth),'counterfactual':asdict(alternative),'replayed_status':alternative.decision_status,'replayed_selected_side':alternative.selection_side,'replayed_selected_player':tier[alternative.selection_side] if alternative.selection_side in (1,2) else None,'replayed_bookmaker':alternative.price_bookmaker_code,'replayed_price':alternative.market_decimal_price}

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--output',type=Path,required=True);p.add_argument('--deployed-evaluator',type=Path,required=True,help='Exact evaluator.py from pinned deployed commit');a=p.parse_args()
    deployed_evaluate=load_deployed_evaluator(a.deployed_evaluator)
    with psycopg.connect(os.environ['TENNIS_DATABASE_URL'],autocommit=True,options='-c default_transaction_read_only=on',connect_timeout=10) as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            if conn.execute('SHOW transaction_read_only').fetchone()[0]!='on':raise RuntimeError('read-only required')
            rows=[]
            for did,sid in FROZEN.items():
                try:
                    with conn.transaction(): rows.append(evaluate_one(conn,did,sid,deployed_evaluate))
                except Exception as e: rows.append({'decision_id':did,'affected_snapshot_id':sid,'expected_match_id':EXPECTED[did][0],'expected_original_status':EXPECTED[did][1],'classification':'INDETERMINATE','reason':'REPLAY_ERROR_'+type(e).__name__})
    result={'measured_at':datetime.now(UTC),'counts':{status:sum(x['classification']==status for x in rows) for status in ('CHANGED','UNCHANGED','INDETERMINATE')},'rows':rows,'provider_calls':0,'database_writes':0,'deployed_control_commit':DEPLOYED_SHA,'deployed_evaluator_blob':DEPLOYED_EVALUATOR_BLOB,'limitations':['Control evaluator source is verified against the deployed Git blob; dependencies come from candidate checkout, not a historical binary. Exact stored decision parity is required. Raw-only explicit suspensions are now included for exact matched events. Missing raw lineage and unmatched events remain unproven.','Available clocks and stored lineage cannot prove absence of other missing historical observations.','CHANGED means status, reason, side, price/source, edge or suggested stake changed; lineage change reported separately. No causal profitability claim.']}
    with a.output.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2,default=str,allow_nan=False)
    print(json.dumps({'measured_at':str(result['measured_at']),'counts':result['counts']},sort_keys=True))
if __name__=='__main__':main()