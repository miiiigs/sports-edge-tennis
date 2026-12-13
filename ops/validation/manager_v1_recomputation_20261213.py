"""Recompute Manager v1 decisions from persisted production agent rows (read-only).

Compares the persisted first Manager result per match with a recomputation from
the exact stored Agent 1/2/3 predictions under policy v1. No write, no replay of
model code, no provider call. Changed/unchanged/unknown are measured, not assumed.
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, r"C:\Users\Desktop 2\AppData\Local\Temp\opencode")
sys.path.insert(0, r"C:\dev\worktrees\dec13-a2-authority\src")
import prod_ro as db  # noqa: E402

from sports_edge_tennis.data.prediction_persistence import (  # noqa: E402
    PersistedPredictiveAgentPrediction,
)
from sports_edge_tennis.manager.consensus import evaluate_consensus  # noqa: E402
from sports_edge_tennis.manager.contracts import ManagerPolicyV1  # noqa: E402

EVID = Path(r"C:\dev\private-evidence\execution_20261213")


def _policy_from_db(conn) -> ManagerPolicyV1:
    row = conn.execute(
        "SELECT manager_policy_version_id, policy_key, policy_version,"
        " allow_agent3_abstention, three_agent_max_probability_spread,"
        " agent3_abstention_max_probability_spread, min_active_agent_probability"
        " FROM manager_policy_versions WHERE manager_policy_version_id = 1"
    ).fetchone()
    return ManagerPolicyV1(
        manager_policy_version_id=row[0], policy_key=row[1], policy_version=row[2],
        three_agent_max_probability_spread=Decimal(str(row[4])),
        agent3_abstention_max_probability_spread=Decimal(str(row[5])),
        min_active_agent_probability=Decimal(str(row[6])),
        allow_agent3_abstention=row[3],
    )


def _compare(conn, rows, policy):
    mismatches = []
    unknown = []
    idents = []
    for match_id, run_id, status, reason, side, policy_id, as_of in rows:
        if policy_id != 1:
            unknown.append({"match_id": match_id, "reason": "NON_V1_POLICY"})
            continue
        preds = conn.execute(
            """
            SELECT agent_code, prediction_status, selection_side, win_probability,
                   probability_representation, model_version, feature_version,
                   as_of, prediction_id
            FROM predictions
            WHERE match_id = %s AND prediction_run_id = %s
            """, (match_id, run_id)).fetchall()
        if len(preds) != 3 or len({p[0] for p in preds}) != 3:
            unknown.append({"match_id": match_id, "run": run_id,
                            "reason": "INCOMPLETE_AGENT_SET", "rows": len(preds)})
            continue
        try:
            objects = [
                PersistedPredictiveAgentPrediction(
                    prediction_id=int(p[8]), prediction_run_id=int(run_id),
                    match_id=int(match_id), agent_code=p[0],
                    prediction_status=p[1], selection_side=p[2],
                    win_probability=None if p[3] is None else Decimal(str(p[3])),
                    probability_representation=p[4],
                    model_version=p[5] or "", feature_version=p[6] or "",
                    config_version="", parameter_schema_version="",
                    agent_config_version_id=0, as_of=p[7])
                for p in preds
            ]
            result = evaluate_consensus(
                objects, match_id=int(match_id), prediction_run_id=int(run_id),
                policy=policy, as_of=as_of)
        except Exception as exc:  # noqa: BLE001
            unknown.append({"match_id": match_id, "run": run_id,
                            "reason": type(exc).__name__ + ": " + str(exc)[:120]})
            continue
        idents.append(match_id)
        if (result.manager_status, result.selected_side, result.reason_code) != (
                status, side, reason):
            mismatches.append({
                "match_id": match_id, "run": run_id,
                "stored": {"status": status, "side": side, "reason": reason},
                "recomputed": {"status": result.manager_status,
                               "side": result.selected_side,
                               "reason": result.reason_code},
            })
    return mismatches, unknown, idents


def main() -> None:
    conn = db.connect(timeout="900s")
    policy = _policy_from_db(conn)
    first = conn.execute(
        """
        SELECT DISTINCT ON (match_id)
               match_id, prediction_run_id, manager_status, reason_code,
               selected_side, manager_policy_version_id, as_of
        FROM manager_consensus_results
        ORDER BY match_id, prediction_run_id, created_at
        """).fetchall()
    mism, unknown, idents = _compare(conn, first, policy)

    run_2558 = conn.execute(
        """
        SELECT match_id, prediction_run_id, manager_status, reason_code,
               selected_side, manager_policy_version_id, as_of
        FROM manager_consensus_results WHERE prediction_run_id = 2558
        ORDER BY match_id
        """).fetchall()
    mism_2558, unknown_2558, idents_2558 = _compare(conn, run_2558, policy)

    out = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "source": "production railway, read-only owner session",
        "policy": {"id": 1, "version": "v1", "min_active_probability": str(policy.min_active_agent_probability), "agent3_abstention_spread": str(policy.agent3_abstention_max_probability_spread),
                   "mode": "UNANIMOUS_ACTIVE_AGENTS", "spread": "0.08"},
        "correction_state": (
            "No production fixture carries source_stat_contest rows in this schema "
            "state; the authority writer is not deployed. Realised correction "
            "impact on historical decisions is therefore zero by construction and "
            "reported as not exposed, not as a measured improvement."
        ),
        "first_manager_result_per_match": {
            "matches": len(first),
            "recomputed": len(idents),
            "changed": len(mism),
            "unchanged": len(idents) - len(mism),
            "unknown": len(unknown),
            "changed_examples": mism[:25],
            "unknown_examples": unknown[:25],
        },
        "run_2558": {
            "matches": len(run_2558),
            "recomputed": len(idents_2558),
            "changed": len(mism_2558),
            "unchanged": len(idents_2558) - len(mism_2558),
            "unknown": len(unknown_2558),
            "changed_examples": mism_2558,
            "unknown_examples": unknown_2558,
        },
    }
    EVID.mkdir(parents=True, exist_ok=True)
    (EVID / "manager_v1_recomputation_20261213.json").write_text(
        json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: (v if not isinstance(v, dict)
                          else {kk: vv for kk, vv in v.items() if not kk.endswith("_examples")})
                      for k, v in out.items() if k != "policy"}, indent=1, default=str))


if __name__ == "__main__":
    main()
