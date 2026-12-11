from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import psycopg


SOURCE_SYSTEM = "SPORTS_EDGE_TENNIS"
DATASET_NAME = "LIVE_BATCH_RUNTIME"


@dataclass(frozen=True)
class LiveOperationalHealth:
    status: str
    freshness_state: str
    completed_runs: int
    target_count: int
    latest_finalized_at: datetime | None
    error_count: int
    notes: str


def evaluate_live_operational_health(
    conn: psycopg.Connection,
    *,
    cycle_started_at: datetime,
    live_status: int,
    failed_slates: int = 0,
    terminal_reason: str | None = None,
    prediction_run_ids: tuple[int, ...] | None = None,
    require_exact_attribution: bool = False,
) -> LiveOperationalHealth:
    if prediction_run_ids is not None and (not isinstance(prediction_run_ids, tuple)
            or any(type(i) is not int or i <= 0 for i in prediction_run_ids)
            or len(set(prediction_run_ids)) != len(prediction_run_ids)):
        raise ValueError("invalid reported run IDs")
    query = """
        WITH cycle_runs AS (
            SELECT prediction_run_id, prediction_finalized_at
            FROM prediction_runs
            WHERE experiment_id IS NULL
              AND run_status = 'COMPLETED'
              AND started_at >= %s
        )
        SELECT
            count(DISTINCT cr.prediction_run_id)::INTEGER,
            count(prt.match_id)::INTEGER,
            max(cr.prediction_finalized_at),
            (SELECT action::text FROM publication_control_events
             ORDER BY created_at DESC, publication_control_event_id DESC
             LIMIT 1),
            count(DISTINCT prt.match_id)::INTEGER
        FROM cycle_runs cr
        LEFT JOIN prediction_run_targets prt
          ON prt.prediction_run_id = cr.prediction_run_id
        """
    params = (cycle_started_at,)
    if prediction_run_ids is not None:
        query = query.replace("AND started_at >= %s", "AND prediction_run_id = ANY(%s::bigint[])")
        params = (list(prediction_run_ids),)
    row = conn.execute(query, params).fetchone()
    if row is None:
        raise RuntimeError("live operational health query returned no row")

    completed_runs = int(row[0])
    target_count = int(row[1])
    latest_finalized_at = row[2]
    publication_action = row[3]
    unique_fixtures = int(row[4])
    if not 0 <= unique_fixtures <= target_count:
        raise RuntimeError("invalid fixture accounting")
    fixture_note = (f"unique_fixtures={unique_fixtures} "
                    f"repeated_evaluations={target_count - unique_fixtures}")
    # A successful forecast cycle can encounter no BET and never reach the
    # publication guard. Read the authoritative control in the same snapshot
    # as health evidence; do not equate normal return with commercial readiness.
    publication_control = publication_action or "NO_EVENT"
    attribution = "EXACT_REPORTED_IDS" if prediction_run_ids is not None else "TIME_WINDOW_ONLY"
    mismatch = prediction_run_ids is not None and completed_runs != len(prediction_run_ids)
    if mismatch or (require_exact_attribution and prediction_run_ids is None):
        attribution = "RECONCILIATION_REQUIRED"
        if live_status == 0:
            terminal_reason = "RUN_ATTRIBUTION_UNVERIFIED"
    attribution_note = f"run_attribution={attribution} reported_run_ids={prediction_run_ids} {fixture_note}"

    # A downstream failure does not erase production runs committed earlier
    # in this cycle. Query persisted evidence for both success and failure.
    # If the query itself fails, let the caller report evidence unavailable
    # rather than manufacturing zero completed forecasts.
    if live_status != 0:
        return LiveOperationalHealth(
            status="ERROR",
            freshness_state="UNKNOWN",
            completed_runs=completed_runs,
            target_count=target_count,
            latest_finalized_at=latest_finalized_at,
            error_count=max(1, failed_slates),
            notes=(
                f"live_batch_status={live_status} "
                f"completed_runs={completed_runs} target_count={target_count} "
                f"failed_slates={failed_slates} terminal_reason={terminal_reason or 'LIVE_FAILURE'} "
                f"publication_control={publication_control} {attribution_note}"
            ),
        )

    if publication_action == "HALT" or terminal_reason in ("HALTED_RECOVERY_ONLY", "VALIDATION_ONLY",
                              "PENDING_REFRESH_UNAVAILABLE", "HALTED_PENDING_REFRESH_UNAVAILABLE", "RUN_ATTRIBUTION_UNVERIFIED"):
        return LiveOperationalHealth(
            status="WARNING",
            freshness_state="FRESH" if completed_runs else "UNKNOWN",
            completed_runs=completed_runs,
            target_count=target_count,
            latest_finalized_at=latest_finalized_at,
            error_count=failed_slates,
            notes=(f"terminal_reason={terminal_reason or 'NORMAL_RETURN'} "
                   f"publication_control={publication_control} completed_runs={completed_runs} "
                   f"target_count={target_count} failed_slates={failed_slates} {attribution_note}"),
        )

    if completed_runs == 0:
        return LiveOperationalHealth(
            status="WARNING",
            freshness_state="UNKNOWN",
            completed_runs=0,
            target_count=0,
            latest_finalized_at=None,
            error_count=0,
            notes=f"live_batch_status=0 but no completed production run was found in cycle {attribution_note}",
        )

    if failed_slates > 0:
        return LiveOperationalHealth(
            status="WARNING",
            freshness_state="FRESH",
            completed_runs=completed_runs,
            target_count=target_count,
            latest_finalized_at=latest_finalized_at,
            error_count=failed_slates,
            notes=(
                f"completed_runs={completed_runs} failed_slates={failed_slates} "
                f"partial_slate_failure=1 target_count={target_count} "
                f"zero_volume={int(target_count == 0)} {attribution_note}"
            ),
        )

    if target_count == 0:
        return LiveOperationalHealth(
            status="WARNING",
            freshness_state="FRESH",
            completed_runs=completed_runs,
            target_count=0,
            latest_finalized_at=latest_finalized_at,
            error_count=0,
            notes=f"completed_runs={completed_runs} target_count=0 zero_volume=1 {attribution_note}",
        )

    return LiveOperationalHealth(
        status="HEALTHY",
        freshness_state="FRESH",
        completed_runs=completed_runs,
        target_count=target_count,
        latest_finalized_at=latest_finalized_at,
        error_count=0,
        notes=(
            f"completed_runs={completed_runs} "
            f"target_count={target_count} zero_volume=0 {attribution_note}"
        ),
    )


def persist_live_operational_health(
    conn: psycopg.Connection,
    *,
    health: LiveOperationalHealth,
    checked_at: datetime,
) -> None:
    conn.execute(
        """
        INSERT INTO data_health_checks (
            source_system,
            dataset_name,
            checked_at,
            latest_observation_at,
            freshness_state,
            coverage_ratio,
            unmatched_count,
            error_count,
            status,
            notes
        )
        VALUES (%s, %s, %s, %s, %s, NULL, 0, %s, %s, %s)
        """,
        (
            SOURCE_SYSTEM,
            DATASET_NAME,
            checked_at,
            health.latest_finalized_at,
            health.freshness_state,
            health.error_count,
            health.status,
            health.notes,
        ),
    )
