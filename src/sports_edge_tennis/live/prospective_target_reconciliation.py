"""Read-only denominator audit for explicit completed-run targets.

Separate from frozen policy evaluation. No change to capture eligibility,
prediction targeting, publication, or storage. One bounded row per target.
"""
from collections import Counter
from datetime import timedelta

SQL = """
SELECT t.match_id, pr.prediction_run_id, pr.prediction_finalized_at,
       v.match_start_at, v.tour_scope::text, m.tournament_edition_id,
       first_run.prediction_run_id
FROM prediction_run_targets t
JOIN prediction_runs pr ON pr.prediction_run_id=t.prediction_run_id
JOIN matches m ON m.match_id=t.match_id
LEFT JOIN LATERAL (
    SELECT mv.match_start_at,mv.tour_scope
    FROM match_versions mv
    WHERE mv.match_id=t.match_id
      AND mv.as_of <= pr.prediction_finalized_at
      AND mv.source_observed_at <= pr.prediction_finalized_at
      AND mv.ingested_at <= pr.prediction_finalized_at
      AND mv.created_at <= pr.prediction_finalized_at
    ORDER BY mv.as_of DESC,mv.source_observed_at DESC,mv.match_version_id DESC
    LIMIT 1
) v ON TRUE
LEFT JOIN LATERAL (
    SELECT p.prediction_run_id
    FROM prediction_run_targets pt
    JOIN prediction_runs p ON p.prediction_run_id=pt.prediction_run_id
    WHERE pt.match_id=t.match_id AND p.run_status='COMPLETED'
      AND p.experiment_id IS NULL
      AND p.prediction_contract_version='predictive_agent_result_v1'
      AND p.prediction_finalized_at <= %(capture)s
    ORDER BY p.prediction_finalized_at,p.prediction_run_id
    LIMIT 1
) first_run ON TRUE
WHERE pr.prediction_run_id = ANY(%(run_ids)s)
  AND pr.run_status='COMPLETED' AND pr.experiment_id IS NULL
  AND pr.prediction_contract_version='predictive_agent_result_v1'
ORDER BY t.match_id,pr.prediction_run_id
"""


def classify_targets(rows, *, captured_at, end, observed_keys):
    counts = Counter()
    records = []
    seen = set()
    contradictory = []
    for match_id, run_id, issued, start, tour, edition, first_id in rows:
        key = (match_id, run_id)
        if key in seen:
            raise ValueError("duplicate target identity")
        seen.add(key)
        deadline = start - timedelta(minutes=30) if start is not None else None
        if issued is None or issued > captured_at:
            reason = "FINALIZATION_NOT_AVAILABLE_AT_CAPTURE"
        elif first_id is None:
            reason = "FIRST_RUN_UNRESOLVED"
        elif first_id != run_id:
            reason = "SUBSEQUENT_RUN"
        elif start is None or edition is None:
            reason = "INCOMPLETE_ORIGINAL_MATCH_EVIDENCE"
        elif tour is None or tour == "UNKNOWN":
            reason = "TOUR_SCOPE_UNRESOLVED"
        elif tour not in ("ATP_MAIN", "CHALLENGER"):
            reason = "OUT_OF_SCOPE"
        elif issued > deadline:
            reason = "FINALIZED_AFTER_DEADLINE"
        elif captured_at > deadline:
            reason = "OBSERVATION_AFTER_DEADLINE"
        elif start >= end:
            reason = "BEYOND_OBSERVATION_HORIZON"
        elif key in observed_keys:
            reason = "OBSERVED"
        else:
            reason = "NOT_OBSERVED_OTHER_REASON"
        # An observed record is not proof that its original timing and
        # first-run identity reconcile. Preserve the exclusion reason.
        if key in observed_keys and reason != "OBSERVED":
            contradictory.append({"match_id": match_id, "run_id": run_id, "reason": reason})
        counts[reason] += 1
        records.append({
            "match_id":match_id,"run_id":run_id,"reason":reason,
            "first_run_id":first_id,
            "finalized_at":issued.isoformat() if issued else None,
            "scheduled_start":start.isoformat() if start else None,
            "deadline":deadline.isoformat() if deadline else None,
        })
    unmatched = observed_keys - seen
    unresolved = {"FINALIZATION_NOT_AVAILABLE_AT_CAPTURE","FIRST_RUN_UNRESOLVED",
                  "INCOMPLETE_ORIGINAL_MATCH_EVIDENCE","TOUR_SCOPE_UNRESOLVED",
                  "NOT_OBSERVED_OTHER_REASON"}
    unresolved_count = sum(counts[k] for k in unresolved)
    return {
        "status":"RECONCILED" if not unmatched and not unresolved_count and not contradictory else "INCOMPLETE",
        "contradictory_observed_count":len(contradictory),
        "contradictory_observed_records":contradictory,
        "unresolved_target_count":unresolved_count,
        "completed_run_targets":len(records),
        "counts":dict(sorted(counts.items())),
        "records":records,
        "unmatched_observed_keys":[list(k) for k in sorted(unmatched)],
        "independent_archive_verified":False,
    }


def reconcile_targets(conn, *, run_ids, captured_at, end, observed_keys):
    # Explicit run scope avoids a new full historical output. This query is
    # additional evidence only; caller records unavailable on database failure.
    rows = conn.execute(SQL, {"run_ids":sorted(run_ids),"capture":captured_at}).fetchall()
    return classify_targets(rows,captured_at=captured_at,end=end,observed_keys=observed_keys)
