"""Bounded read-only replay of an explicitly authorized historical export.

Use the actual issue cutoff for BOTH results and identity resolution. Do not
reuse a history mapped at investigation time. This is still retrospective and
cannot establish actual competitive start times or independent issuance.
No writes, provider calls, or promotion. Source/config authorization is external.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from hashlib import sha256
import json

from sports_edge_tennis.agents.agent1_surface_elo import (
    DEFAULT_CONFIG, PredictionRequest, replay_history, predict_from_replay,
)
from sports_edge_tennis.data.agent1_history import load_agent1_history
from sports_edge_tennis.data.model_identity import (
    identity_version_tables_available, resolve_model_player_ids_with_provenance,
)
from sports_edge_tennis.data.identity_provenance import reference_fingerprint


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),
                             default=str,allow_nan=False).encode()).hexdigest()


def chronology_filter(history, *, cutoff, target_ids):
    accepted=[]
    rejected=Counter()
    for obs in history:
        if obs.match_id in target_ids:
            reason="TARGET_RESULT"
        elif max(obs.as_of,obs.source_observed_at)>cutoff:
            reason="FUTURE_RESULT"
        elif obs.match_start_at is None:
            reason="MISSING_START"
        elif obs.match_start_at>=obs.source_observed_at:
            reason="RESULT_NOT_AFTER_LISTED_START"
        else:
            accepted.append(obs)
            continue
        rejected[reason]+=1
    return accepted,dict(rejected)


def _at(value):
    v=datetime.fromisoformat(value.replace("Z","+00:00"))
    if v.utcoffset() is None:
        raise ValueError("timezone required")
    return v


def replay_cutoff(conn, rows):
    """One bounded transaction and one history replay for a single issue cutoff.

    Caller must execute in a read-only repeatable-read transaction. Stored
    original and retrospective probabilities are retained from the supplied
    immutable export. Historical source chronology is checked conservatively;
    listed dates still do not establish true start precision.
    """
    if not rows:
        raise ValueError("empty cutoff group")
    cutoffs={_at(r["as_of"]) for r in rows}
    if len(cutoffs)!=1:
        raise ValueError("one exact issue cutoff required")
    cutoff=cutoffs.pop()
    mids={int(r["match_id"]) for r in rows}
    if len(mids)!=len(rows):
        raise ValueError("duplicate fixture")
    if not identity_version_tables_available(conn):
        raise ValueError("versioned identity tables unavailable; refuse strict replay")
    history=load_agent1_history(conn,cutoff=cutoff,ingested_by=cutoff)
    kept,rejected=chronology_filter(history,cutoff=cutoff,target_ids=mids)
    target_rows=[]
    excluded=[]
    for r in rows:
        mid=int(r["match_id"])
        start=_at(r["match_start_at"])
        created=_at(r["prediction_created_at"])
        if not cutoff<=created<=start-timedelta(minutes=30):
            excluded.append({"match_id":mid,"reason":"ISSUANCE_LEAD_UNVERIFIED"})
            continue
        # Bind to the actual persisted original prediction, not an arbitrary
        # caller-supplied probability or revised participant pair.
        v=conn.execute(
            """SELECT mv.player_1_id,mv.player_2_id,mv.surface::text,mv.tour_scope::text,
                      mv.competition_tier::text,mv.best_of_sets,mv.qualifying_flag,
                      mv.match_start_at,p.selection_side,p.win_probability,
                      p.prediction_locked_at,p.model_version,p.feature_version,
                      p.prediction_run_id
               FROM match_versions mv
               JOIN predictions p ON p.match_id=mv.match_id
               JOIN prediction_runs pr USING(prediction_run_id)
               WHERE mv.match_version_id=%s AND mv.match_id=%s
                 AND p.prediction_id=%s AND p.as_of=%s
                 AND p.agent_code='AGENT_1_SURFACE_ELO'
                 AND p.experiment_id IS NULL AND pr.experiment_id IS NULL
                 AND p.prediction_status='PREDICTED'
                 AND pr.run_status='COMPLETED'
                 AND mv.as_of<=%s AND mv.source_observed_at<=%s AND mv.ingested_at<=%s""",
            (int(r["match_version_id"]),mid,int(r["prediction_id"]),cutoff,
             cutoff,cutoff,cutoff)).fetchone()
        if (v is None or v[7]!=start or v[10] is None or
                not cutoff<=v[10]<=start-timedelta(minutes=30) or
                v[11]!=DEFAULT_CONFIG.model_version or v[12]!=DEFAULT_CONFIG.feature_version
                or v[13]!=int(r["prediction_run_id"])):
            excluded.append({"match_id":mid,"reason":"ORIGINAL_RUNTIME_LINEAGE_UNVERIFIED"})
            continue
        stored_p1=float(v[9]) if v[8]==1 else 1-float(v[9])
        if v[8]!=int(r["stored_side"]) or abs(stored_p1-float(r["stored_probability"]))>1e-6:
            excluded.append({"match_id":mid,"reason":"ORIGINAL_EXPORT_MISMATCH"})
            continue
        target_rows.append((r,v))
    ids={p for h in kept for p in (h.player_1_id,h.player_2_id)}
    ids.update(p for _,v in target_rows for p in v[:2])
    resolution=resolve_model_player_ids_with_provenance(conn,player_ids=ids,as_of=cutoff,
                                                       reference_policy="strict")
    if set(resolution)!=ids:
        raise ValueError("incomplete resolution inventory")
    reference=reference_fingerprint(conn,player_ids=ids,as_of=cutoff)
    mapped={i:r.resolved_player_id for i,r in resolution.items()}
    corrected=[]
    for h in kept:
        p1,p2=mapped[h.player_1_id],mapped[h.player_2_id]
        if p1==p2:
            rejected["HISTORY_IDENTITY_COLLISION"]=rejected.get("HISTORY_IDENTITY_COLLISION",0)+1
            continue
        corrected.append(replace(h,player_1_id=p1,player_2_id=p2))
    state=replay_history(corrected,cutoff,DEFAULT_CONFIG)
    result=[]
    for r,v in target_rows:
        p1,p2=mapped[v[0]],mapped[v[1]]
        if p1==p2:
            excluded.append({"match_id":int(r["match_id"]),"reason":"TARGET_IDENTITY_COLLISION"})
            continue
        req=PredictionRequest(p1,p2,*v[2:7],cutoff)
        forecast=predict_from_replay(req,state,DEFAULT_CONFIG)
        result.append({
            "match_id":int(r["match_id"]),"prediction_id":int(r["prediction_id"]),
            "cutoff":cutoff.isoformat(),"scheduled_start":v[7].isoformat(),
            "stored_p1":float(r["stored_probability"]),
            "unbridged_retrospective_p1":float(r["p1_original"]),
            "corrected_retrospective_p1":float(r["p1_corrected"]),
            "cutoff_bounded_corrected_p1":str(forecast.player_1_probability),
            "cutoff_bounded_side":forecast.selection_side,
            "winner_side_export":int(r["winner_side"]),
            "target_mapping_methods":[resolution[i].method for i in v[:2]],
        })
    return {"classification":"RETROSPECTIVE_INGESTION_AND_REFERENCE_BOUNDED",
            "cutoff":cutoff.isoformat(),"requested":len(rows),
            "history_loaded":len(history),"history_retained":len(corrected),
            "history_excluded":rejected,"history_sha256":digest([asdict(h) for h in corrected]),
            "identity_reference_sha256":reference.sha256,
            "identity_methods":dict(Counter(r.method for r in resolution.values())),
            "config_sha256":digest(DEFAULT_CONFIG.to_payload()),
            "rows":result,"excluded_targets":excluded,
            "actual_start_precision_verified":False,
            "independent_settlement_verified":False,
            "independent_original_receipt":False,"can_promote":False}
