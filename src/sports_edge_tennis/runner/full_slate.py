from __future__ import annotations

from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from time import perf_counter_ns

import psycopg

from sports_edge_tennis.agents.adapters import (
    adapt_agent1_result,
    adapt_agent2_result,
    adapt_agent3_result,
)
from sports_edge_tennis.agents.agent1_surface_elo import (
    DEFAULT_CONFIG as AGENT1_DEFAULT_CONFIG,
    predict_from_replay as predict_agent1,
    replay_history as replay_agent1_history,
    resolved_player_states as agent1_resolved_player_states,
)
from sports_edge_tennis.agents.agent2_hierarchical_markov import (
    DEFAULT_CONFIG as AGENT2_DEFAULT_CONFIG,
    predict as predict_agent2,
)
from sports_edge_tennis.agents.agent3_intransitivity import (
    DEFAULT_CONFIG as AGENT3_DEFAULT_CONFIG,
    predict as predict_agent3,
)
from sports_edge_tennis.data.a3_support_diagnostics import (
    build_a3_support_diagnostic,
    record_a3_support_diagnostic,
)
from sports_edge_tennis.data.feature_snapshots import Agent1FeatureContext
from sports_edge_tennis.data.identity_runtime import (
    CAPTURE_SOURCE_LIVE,
    IdentityResolutionObservation,
)
from sports_edge_tennis.data.prediction_persistence import (
    PredictiveAgentMatrixPrediction,
    persist_and_finalize_prediction_matrix,
)
from sports_edge_tennis.manager.contracts import (
    MANAGER_POLICY_KEY,
    SUPPORTED_MANAGER_POLICY_VERSIONS,
)
from sports_edge_tennis.manager.persistence import (
    evaluate_and_persist_manager_consensus,
    load_manager_policy_version,
)
from sports_edge_tennis.runner.contracts import (
    AGENT_1,
    AGENT_2,
    AGENT_3,
    FullSlateRunOutcomeV1,
    FullSlateRunRequestV1,
    ResolvedAgentConfigV1,
    ResolvedTargetV1,
    RunnerExecutionError,
    RunnerLifecycleError,
    RunnerRequestError,
)
from sports_edge_tennis.runner.inputs import (
    build_agent1_request,
    build_agent2_history_snapshot,
    build_agent2_request,
    build_agent3_history_snapshot,
    build_agent3_request,
    load_agent1_history_observations,
)
from sports_edge_tennis.runner.persistence import (
    create_prediction_run,
    is_completed_state,
    is_started_run_failure_state,
    mark_prediction_run_failed,
    persisted_counts,
    resolve_agent_config,
)
from sports_edge_tennis.runner.targets import (
    resolve_target_with_identity_provenance,
    resolve_targets,
)


DEFAULT_CONFIGS = {
    AGENT_1: AGENT1_DEFAULT_CONFIG,
    AGENT_2: AGENT2_DEFAULT_CONFIG,
    AGENT_3: AGENT3_DEFAULT_CONFIG,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _identity_resolution_observations(
    *,
    prediction_run_id: int,
    as_of: datetime,
    provenance: dict[int, tuple[ResolvedTargetV1, dict]],
) -> list[IdentityResolutionObservation]:
    """Build exact runtime observations from the opt-in provenance pass."""
    observations: list[IdentityResolutionObservation] = []
    for match_id in sorted(provenance):
        target, resolved = provenance[match_id]
        for live_player_id, resolved_identity in sorted(resolved.items()):
            resolution = resolved_identity.resolution
            observations.append(
                IdentityResolutionObservation(
                    prediction_run_id=prediction_run_id,
                    match_id=match_id,
                    match_version_id=target.match_version_id,
                    predicted_at=as_of,
                    original_player_id=int(live_player_id),
                    model_player_id=int(resolution.resolved_player_id),
                    method=resolution.method,
                    evidence=resolution.evidence,
                    name_source=resolution.name_source,
                    candidate_count=int(resolution.candidate_count),
                    matched_alias=resolution.matched_alias,
                    bridge_event_id=resolution.bridge_event_id,
                    visible_from=resolution.visible_from,
                    reference_policy=resolved_identity.reference.policy_version,
                    reference_sha256=resolved_identity.reference.sha256,
                    capture_source=CAPTURE_SOURCE_LIVE,
                )
            )
    return observations


def _diagnostic_value(result, key: str) -> str:
    payload = result.diagnostics_payload or {}
    value = payload.get(key)
    return "-" if value is None else str(value)


def _status_reason(result) -> str:
    return f"{result.prediction_status}:{result.abstain_reason or 'NONE'}"


def _log_target_diagnostics(match_id: int, agent1, agent2, agent3) -> None:
    """Emit one bounded line explaining model-history eligibility for a live target."""
    print(
        "AGENT_DIAGNOSTIC "
        f"match_id={match_id} "
        f"a1={_status_reason(agent1)} "
        f"a1_overall={_diagnostic_value(agent1, 'player_1_overall_matches')}/"
        f"{_diagnostic_value(agent1, 'player_2_overall_matches')} "
        f"a1_surface={_diagnostic_value(agent1, 'player_1_surface_matches')}/"
        f"{_diagnostic_value(agent1, 'player_2_surface_matches')} "
        f"a2={_status_reason(agent2)} "
        f"a2_usable={_diagnostic_value(agent2, 'player_1_prior_usable_matches')}/"
        f"{_diagnostic_value(agent2, 'player_2_prior_usable_matches')} "
        f"a2_serve={_diagnostic_value(agent2, 'player_1_overall_serve_points')}/"
        f"{_diagnostic_value(agent2, 'player_2_overall_serve_points')} "
        f"a2_return={_diagnostic_value(agent2, 'player_1_overall_return_points')}/"
        f"{_diagnostic_value(agent2, 'player_2_overall_return_points')} "
        f"a2_surface_serve={_diagnostic_value(agent2, 'player_1_surface_serve_points')}/"
        f"{_diagnostic_value(agent2, 'player_2_surface_serve_points')} "
        f"a2_surface_return={_diagnostic_value(agent2, 'player_1_surface_return_points')}/"
        f"{_diagnostic_value(agent2, 'player_2_surface_return_points')} "
        f"a3={_status_reason(agent3)} "
        f"a3_direct_all={_diagnostic_value(agent3, 'direct_raw_count_all')} "
        f"a3_direct_surface={_diagnostic_value(agent3, 'direct_raw_count_surface')} "
        f"a3_shared_all={_diagnostic_value(agent3, 'network_shared_opponents_all')} "
        f"a3_q_all={_diagnostic_value(agent3, 'network_q_all')} "
        f"a3_shared_surface={_diagnostic_value(agent3, 'network_shared_opponents_surface')} "
        f"a3_q_surface={_diagnostic_value(agent3, 'network_q_surface')} "
        f"a3_mode={_diagnostic_value(agent3, 'activation_mode')}",
        flush=True,
    )


def run_full_slate(
    conn: psycopg.Connection,
    request: FullSlateRunRequestV1,
    *,
    clock: callable | None = None,
    reference_recovery_epoch: str | None = None,
    agent2_evidence_revision: str | None = None,
    reference_guard: str = "content",
) -> FullSlateRunOutcomeV1:
    clock = clock or _utc_now
    execution_now = clock()

    if reference_guard not in ("content", "revision"):
        raise RunnerRequestError("reference_guard must be 'content' or 'revision'")

    # Isolated/private reference mode only: full source-content checks and
    # table locks are intentionally expensive. Default runtime is unchanged.
    # The caller owns independent recovery-epoch witnessing and authorization.
    if agent2_evidence_revision is not None and reference_recovery_epoch is None:
        raise RunnerRequestError("private Agent 2 input capture requires reference mode")
    guard = nullcontext
    if reference_recovery_epoch is not None:
        if reference_guard == "revision":
            # Production path: row-level revision counters (migration 0029).
            # Same contract as the full-relation oracle, without the scan.
            from sports_edge_tennis.validation import (
                reference_generation_revision as guard_module,
            )
        else:
            from sports_edge_tennis.validation import (
                reference_generation_guard as guard_module,
            )
        token = guard_module.capture_reference_generation(
            conn, recovery_epoch=reference_recovery_epoch,
        )
        def guard():
            return guard_module.guarded_reference_write(
                conn, token, recovery_epoch=reference_recovery_epoch,
            )

    with guard():
        targets, configs, identity_provenance = _preflight(conn, request, execution_now)

    run_id = create_prediction_run(conn, request=request, started_at=execution_now)

    try:
        with guard():
            if reference_recovery_epoch is None:
                matrix = _execute_matrix(conn, targets, configs, request.as_of, prediction_run_id=run_id)
            else:
                matrix = _execute_matrix(
                    conn, targets, configs, request.as_of, prediction_run_id=run_id,
                    reference_cold_history=True,
                    agent2_evidence_revision=agent2_evidence_revision,
                )
        # Preserve research provenance on every agent row. Live requests keep
        # experiment_id=None, with no change to their forecasting methodology.
        if request.experiment_id is not None:
            matrix = [replace(row, experiment_id=request.experiment_id) for row in matrix]
    except Exception as exc:
        return _fail_run(conn, run_id, request.as_of, clock, "AGENT_EXECUTION", exc)

    finalized_at = clock()
    ended_at = clock()
    if finalized_at < execution_now or finalized_at < request.as_of:
        raise RunnerLifecycleError("prediction_finalized_at violates timestamp ordering")
    if ended_at < finalized_at:
        raise RunnerLifecycleError("ended_at must be >= prediction_finalized_at")

    try:
        with guard():
            persist_and_finalize_prediction_matrix(
                conn,
                prediction_run_id=run_id,
                rows=matrix,
                prediction_finalized_at=finalized_at,
                ended_at=ended_at,
                require_agent1_features=True,
                identity_resolution_observations=_identity_resolution_observations(
                    prediction_run_id=run_id,
                    as_of=request.as_of,
                    provenance=identity_provenance,
                ),
            )
    except Exception as exc:
        try:
            if is_started_run_failure_state(conn, prediction_run_id=run_id):
                return _fail_run(conn, run_id, request.as_of, clock, "PREDICTION_PERSISTENCE", exc)
            if is_completed_state(conn, prediction_run_id=run_id):
                pass
            else:
                raise RunnerLifecycleError(
                    "prediction-run state is inconsistent after finalization failure"
                )
        except RunnerLifecycleError:
            raise
        except Exception as read_exc:
            raise RunnerLifecycleError(
                "unable to determine authoritative prediction-run state after finalization failure"
            ) from read_exc

    if reference_recovery_epoch is None:
        return _manager_handoff(conn, run_id, request, targets)
    try:
        with guard():
            return _manager_handoff(conn, run_id, request, targets)
    except Exception as exc:
        counts = persisted_counts(conn, prediction_run_id=run_id)
        return FullSlateRunOutcomeV1(
            prediction_run_id=run_id, runner_status="MANAGER_FAILED",
            target_count=counts.target_count,
            prediction_result_count=counts.prediction_count,
            manager_result_count=counts.manager_count, as_of=request.as_of,
            failure_stage="MANAGER", failure_reason=_reason(exc),
        )


def _preflight(
    conn: psycopg.Connection,
    request: FullSlateRunRequestV1,
    execution_now: datetime,
) -> tuple[
    list[ResolvedTargetV1],
    dict[str, ResolvedAgentConfigV1],
    dict[int, tuple[ResolvedTargetV1, dict]],
]:
    if not isinstance(request.as_of, datetime) or request.as_of.tzinfo is None:
        raise RunnerRequestError("request.as_of must be timezone-aware")
    if request.as_of > execution_now:
        raise RunnerRequestError("request.as_of must not be in the future")

    if len(set(request.match_ids)) != len(request.match_ids):
        raise RunnerRequestError("request.match_ids must not contain duplicates")

    if (request.parent_prediction_run_id is None) != (request.parent_relation_type is None):
        raise RunnerRequestError("parent lineage fields must both be set or both be None")

    codes = [ref.agent_code for ref in request.agent_config_refs]
    if len(codes) != 3 or set(codes) != {AGENT_1, AGENT_2, AGENT_3}:
        raise RunnerRequestError(
            "request must supply exactly one config ref for each canonical agent"
        )

    targets = resolve_targets(conn, match_ids=request.match_ids, as_of=request.as_of)
    identity_provenance: dict[int, tuple[ResolvedTargetV1, dict]] = {}
    # Snapshots use the original fixture orientation while forecasts use model
    # identities. A bridged target therefore always needs exact runtime mapping
    # evidence, even when capture of unbridged identities is not requested.
    if targets:
        orientation_rows = conn.execute(
            "SELECT match_version_id, match_id, player_1_id, player_2_id "
            "FROM match_versions WHERE match_version_id = ANY(%s)",
            ([target.match_version_id for target in targets],),
        ).fetchall()
        orientations = {int(row[0]): tuple(map(int, row[1:])) for row in orientation_rows}
        for target in targets:
            original = orientations.get(target.match_version_id)
            if original is None or original[0] != target.match_id:
                raise RunnerRequestError("target fixture orientation is missing or mismatched")
            bridged = original[1:] != (target.player_1_id, target.player_2_id)
            if request.persist_identity_resolutions or bridged:
                _, resolved = resolve_target_with_identity_provenance(
                    conn, match_id=target.match_id, as_of=request.as_of, target=target,
                )
                identity_provenance[target.match_id] = (target, resolved)

    configs: dict[str, ResolvedAgentConfigV1] = {}
    for ref in request.agent_config_refs:
        configs[ref.agent_code] = resolve_agent_config(
            conn,
            agent_code=ref.agent_code,
            config_version=ref.config_version,
            default_config=DEFAULT_CONFIGS[ref.agent_code],
        )

    try:
        policy = load_manager_policy_version(
            conn,
            manager_policy_version_id=request.manager_policy_version_id,
        )
    except Exception as exc:
        raise RunnerRequestError(f"invalid manager policy reference: {exc}") from exc
    if policy.policy_key != MANAGER_POLICY_KEY or policy.policy_version not in SUPPORTED_MANAGER_POLICY_VERSIONS:
        raise RunnerRequestError(
            "manager policy must be a supported tennis_manager_consensus version"
        )

    _validate_lineage(conn, request)

    return targets, configs, identity_provenance


def _validate_lineage(conn: psycopg.Connection, request: FullSlateRunRequestV1) -> None:
    if request.parent_prediction_run_id is None:
        return
    if request.parent_relation_type not in ("RETRY", "RECALCULATION"):
        raise RunnerRequestError("parent_relation_type must be RETRY or RECALCULATION")
    parent = conn.execute(
        "SELECT run_status FROM prediction_runs WHERE prediction_run_id = %s",
        (request.parent_prediction_run_id,),
    ).fetchone()
    if parent is None:
        raise RunnerRequestError("parent_prediction_run_id must reference an existing run")
    parent_status = parent[0]
    if request.parent_relation_type == "RETRY":
        if parent_status not in ("FAILED", "CANCELLED"):
            raise RunnerRequestError("RETRY parent must be FAILED or CANCELLED")
    else:
        if parent_status not in ("COMPLETED", "FAILED", "CANCELLED"):
            raise RunnerRequestError("RECALCULATION parent must be a terminal run")


def _execute_matrix(
    conn: psycopg.Connection,
    targets: list[ResolvedTargetV1],
    configs: dict[str, ResolvedAgentConfigV1],
    as_of: datetime,
    *,
    prediction_run_id: int | None = None,
    reference_cold_history: bool = False,
    agent2_evidence_revision: str | None = None,
) -> list[PredictiveAgentMatrixPrediction]:
    agent1_history = load_agent1_history_observations(conn, as_of)
    agent1_replay = replay_agent1_history(agent1_history, as_of, AGENT1_DEFAULT_CONFIG)
    if reference_cold_history:
        # Never certify an old checkpoint merely because its source tables
        # are unchanged during this run. Rebuild from the locked source view.
        from sports_edge_tennis.runner.inputs import _agent2_full_snapshot, _agent3_bootstrap_snapshot
        agent2_snapshot, _ = _agent2_full_snapshot(conn, as_of)
        agent3_snapshot, _ = _agent3_bootstrap_snapshot(conn, as_of)
    else:
        agent2_snapshot = build_agent2_history_snapshot(conn, as_of)
        agent3_snapshot = build_agent3_history_snapshot(conn, as_of)

    matrix: list[PredictiveAgentMatrixPrediction] = []
    shadow_counts = {"attempted": 0, "captured": 0, "failed": 0, "observer_elapsed_ns": 0}
    for target in targets:
        agent1 = _run_agent1(target, agent1_replay, configs[AGENT_1], as_of)
        if agent2_evidence_revision is None:
            agent2 = _run_agent2(target, agent2_snapshot, configs[AGENT_2], as_of)
        else:
            agent2 = _run_agent2(target, agent2_snapshot, configs[AGENT_2], as_of,
                                 evidence_revision=agent2_evidence_revision)
        agent3 = _run_agent3(
            target, agent3_snapshot, configs[AGENT_3], as_of, conn=conn,
            prediction_run_id=prediction_run_id, shadow_counts=shadow_counts,
        )
        matrix.extend((agent1, agent2, agent3))
        _log_target_diagnostics(
            target.match_id,
            agent1.result,
            agent2.result,
            agent3.result,
        )
    if os.environ.get("TENNIS_A3_SOFT_SHADOW_CAPTURE") == "1":
        _emit_a3_shadow_event("TENNIS_A3_SOFT_SHADOW_HEARTBEAT", {
            "prediction_run_id": prediction_run_id, **shadow_counts,
            "target_count": len(targets), "stage": "MATRIX_COMPUTED_NOT_FINALIZED",
        })
    return matrix


def _run_agent1(target, replay, config, as_of) -> PredictiveAgentMatrixPrediction:
    request = build_agent1_request(target, as_of)
    # Bind the evidence to the states this request resolves, before anything can
    # advance the replay to a later boundary.
    player_1_state, player_2_state = agent1_resolved_player_states(
        request, replay, AGENT1_DEFAULT_CONFIG
    )
    features = Agent1FeatureContext(
        player_1=player_1_state,
        player_2=player_2_state,
        surface=target.surface,
        qualifying_flag=target.qualifying_flag,
        model_version=config.model_version,
        feature_version=config.feature_version,
        as_of=as_of,
    )
    result = predict_agent1(request, replay, config=AGENT1_DEFAULT_CONFIG)
    adapted = adapt_agent1_result(result, config=AGENT1_DEFAULT_CONFIG)
    _validate_result(adapted, AGENT_1, config, as_of)
    return PredictiveAgentMatrixPrediction(
        match_id=target.match_id,
        agent_config_version_id=config.agent_config_version_id,
        result=adapted,
        match_version_id=target.match_version_id,
        agent1_features=features,
    )


def _run_agent2(target, snapshot, config, as_of, *, evidence_revision=None) -> PredictiveAgentMatrixPrediction:
    request = build_agent2_request(target, snapshot, as_of)
    result = predict_agent2(request, config=AGENT2_DEFAULT_CONFIG)
    adapted = adapt_agent2_result(result)
    _validate_result(adapted, AGENT_2, config, as_of)
    evidence = None
    if evidence_revision is not None:
        from sports_edge_tennis.data.agent2_input_evidence import capture_agent2_input
        evidence = capture_agent2_input(
            target=target, request=request, config=AGENT2_DEFAULT_CONFIG,
            result=result, code_revision=evidence_revision,
        )
    return PredictiveAgentMatrixPrediction(
        match_id=target.match_id,
        agent_config_version_id=config.agent_config_version_id,
        result=adapted,
        match_version_id=target.match_version_id,
        agent2_input_evidence=evidence,
    )


def _run_agent3(
    target,
    snapshot,
    config,
    as_of,
    *,
    conn: psycopg.Connection | None = None,
    prediction_run_id: int | None = None,
    shadow_counts: dict[str, int] | None = None,
) -> PredictiveAgentMatrixPrediction:
    request = build_agent3_request(target, snapshot, as_of)
    result = predict_agent3(request, config=AGENT3_DEFAULT_CONFIG)
    adapted = adapt_agent3_result(result)
    _validate_result(adapted, AGENT_3, config, as_of)
    if conn is not None:
        record_a3_support_diagnostic(
            conn,
            build_a3_support_diagnostic(
                target=target, snapshot=snapshot, result=result, as_of=as_of
            ),
        )
    if (conn is not None and
        os.environ.get("TENNIS_A3_SOFT_SHADOW_CAPTURE") == "1" and
        target.tour_scope in ("ATP_MAIN", "CHALLENGER") and
        target.qualifying_flag is False):
        observer_started = perf_counter_ns()
        captured = _observe_a3_soft_shadow(
            conn, target=target, request=request, original_result=result,
            as_of=as_of, prediction_run_id=prediction_run_id,
        )
        if shadow_counts is not None:
            shadow_counts["observer_elapsed_ns"] += perf_counter_ns() - observer_started
            shadow_counts["attempted"] += 1
            shadow_counts["captured" if captured else "failed"] += 1
    return PredictiveAgentMatrixPrediction(
        match_id=target.match_id,
        agent_config_version_id=config.agent_config_version_id,
        result=adapted,
        match_version_id=target.match_version_id,
    )


def _emit_a3_shadow_event(event: str, payload: dict) -> bool:
    """Research telemetry must not turn a logging failure into a live failure."""
    try:
        print(event + " " + json.dumps(payload, sort_keys=True), flush=True)
        return True
    except Exception:
        return False


def _observe_a3_soft_shadow(conn, *, target, request, original_result,
                            as_of, prediction_run_id=None) -> bool:
    """Recover optional SQL errors before returning to production SQL."""
    try:
        # psycopg nests a savepoint inside an existing transaction and owns
        # a short transaction otherwise. Never roll back the caller's work.
        with conn.transaction():
            # SET LOCAL survives a successful nested savepoint release, so
            # explicitly restore the caller's settings on success. On error,
            # the savepoint rollback restores them before the handler runs.
            # Never relax a stricter existing timeout.
            previous = dict(conn.execute(
                "SELECT name, setting FROM pg_settings "
                "WHERE name IN ('statement_timeout', 'lock_timeout')"
            ).fetchall())
            statement_ms = int(previous["statement_timeout"])
            lock_ms = int(previous["lock_timeout"])
            conn.execute(
                "SELECT set_config('statement_timeout', %s, true), "
                "set_config('lock_timeout', %s, true)",
                (f"{min(statement_ms, 250) if statement_ms else 250}ms",
                 f"{min(lock_ms, 100) if lock_ms else 100}ms"),
            )
            record = _capture_optional_a3_soft_shadow(
                conn, target=target, request=request, original_result=original_result,
                as_of=as_of, prediction_run_id=prediction_run_id,
            )
            conn.execute(
                "SELECT set_config('statement_timeout', %s, true), "
                "set_config('lock_timeout', %s, true)",
                (f"{statement_ms}ms", f"{lock_ms}ms"),
            )
        # Log only after the optional transaction/savepoint exits successfully.
        if not _emit_a3_shadow_event("TENNIS_A3_SOFT_PROSPECTIVE_SHADOW", record):
            raise OSError("research log emission failed")
        return True
    except Exception as exc:
        _emit_a3_shadow_event("TENNIS_A3_SOFT_SHADOW_UNAVAILABLE", {
            "match_id": target.match_id,
            "match_version_id": target.match_version_id,
            "prediction_run_id": prediction_run_id,
            "exception_type": type(exc).__name__,
            "sqlstate": getattr(exc, "sqlstate", None),
            "original_forecast_unchanged": True,
        })
        return False


def _capture_optional_a3_soft_shadow(conn, *, target, request,
                                     original_result, as_of, prediction_run_id=None) -> dict:
    """Original in-memory source snapshot, genuinely before target start.

    This cannot verify every underlying provider's ingestion provenance and
    must never be counted as a validated original first published forecast
    without later first-run matching against the immutable run ledger.
    """
    from sports_edge_tennis.validation.a3_soft_common_opponent_ess_shadow import (
        capture_provisional_live_shadow,
    )
    start=conn.execute("""
        SELECT match_start_at FROM match_versions
        WHERE match_version_id=%s AND match_id=%s
          AND match_status='SCHEDULED'
          AND as_of<=%s AND source_observed_at<=%s AND ingested_at<=%s
        LIMIT 1
    """,(target.match_version_id,target.match_id,as_of,as_of,as_of)).fetchone()
    if start is None or start[0] is None:
        raise ValueError("original PIT match version missing scheduled start")
    return capture_provisional_live_shadow(
        request,canonical_match_id=target.match_id,
        capture_at=_utc_now(),match_start_at=start[0],
        original_result=original_result,
        production_commit=os.environ.get("RAILWAY_GIT_COMMIT_SHA") or None,
        prediction_run_id=prediction_run_id,
        match_version_id=target.match_version_id,
        tour_scope=getattr(target, "tour_scope", None),
        completion_clock=_utc_now,
    )


def _validate_result(
    result,
    agent_code: str,
    config: ResolvedAgentConfigV1,
    as_of: datetime,
) -> None:
    if result.agent_code != agent_code:
        raise RunnerExecutionError(
            f"adapted result agent_code {result.agent_code!r} != expected {agent_code!r}"
        )
    if result.as_of != as_of:
        raise RunnerExecutionError("adapted result as_of does not match the prediction run as_of")
    if result.config_version != config.config_version:
        raise RunnerExecutionError("adapted result config_version does not match resolved config")
    if result.model_version != config.model_version:
        raise RunnerExecutionError("adapted result model_version does not match resolved config")
    if result.feature_version != config.feature_version:
        raise RunnerExecutionError("adapted result feature_version does not match resolved config")
    if result.parameter_schema_version != config.parameter_schema_version:
        raise RunnerExecutionError(
            "adapted result parameter_schema_version does not match resolved config"
        )


def _fail_run(
    conn: psycopg.Connection,
    run_id: int,
    as_of: datetime,
    clock: callable,
    stage: str,
    exc: Exception,
) -> FullSlateRunOutcomeV1:
    if is_started_run_failure_state(conn, prediction_run_id=run_id):
        mark_prediction_run_failed(conn, prediction_run_id=run_id, ended_at=clock())
    counts = persisted_counts(conn, prediction_run_id=run_id)
    return FullSlateRunOutcomeV1(
        prediction_run_id=run_id,
        runner_status="PREDICTION_FAILED",
        target_count=counts.target_count,
        prediction_result_count=counts.prediction_count,
        manager_result_count=counts.manager_count,
        as_of=as_of,
        failure_stage=stage,
        failure_reason=_reason(exc),
    )


def _manager_handoff(
    conn: psycopg.Connection,
    run_id: int,
    request: FullSlateRunRequestV1,
    targets: list[ResolvedTargetV1],
) -> FullSlateRunOutcomeV1:
    try:
        evaluate_and_persist_manager_consensus(
            conn,
            prediction_run_id=run_id,
            manager_policy_version_id=request.manager_policy_version_id,
        )
    except Exception as exc:
        counts = persisted_counts(conn, prediction_run_id=run_id)
        return FullSlateRunOutcomeV1(
            prediction_run_id=run_id,
            runner_status="MANAGER_FAILED",
            target_count=counts.target_count,
            prediction_result_count=counts.prediction_count,
            manager_result_count=counts.manager_count,
            as_of=request.as_of,
            failure_stage="MANAGER",
            failure_reason=_reason(exc),
        )

    counts = persisted_counts(conn, prediction_run_id=run_id)

    if targets:
        if counts.prediction_count != counts.target_count * 3:
            raise RunnerLifecycleError("prediction count does not reconcile with target count")
        if counts.manager_count != counts.target_count:
            raise RunnerLifecycleError("manager result count does not reconcile with target count")

    status = "EMPTY_SLATE" if not targets else "COMPLETED"
    return FullSlateRunOutcomeV1(
        prediction_run_id=run_id,
        runner_status=status,
        target_count=counts.target_count,
        prediction_result_count=counts.prediction_count,
        manager_result_count=counts.manager_count,
        as_of=request.as_of,
    )


def _reason(exc: Exception) -> str:
    return str(exc) or type(exc).__name__
