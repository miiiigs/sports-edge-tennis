from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Iterable, Sequence

import psycopg

from sports_edge_tennis.agents.abstain_reasons import (
    canonical_reason_for_agent,
)
from sports_edge_tennis.agents.contracts import (
    PREDICTIVE_AGENT_CODES,
    PredictiveAgentContractError,
    PredictiveAgentResultV1,
)
from sports_edge_tennis.data.feature_snapshots import (
    Agent1FeatureContext,
    PredictionFeatureSnapshot,
    persist_feature_snapshot,
)
from sports_edge_tennis.data.identity_runtime import (
    CAPTURE_SOURCE_LIVE,
    IdentityResolutionObservation,
    persist_identity_resolutions,
)


@dataclass(frozen=True)
class PersistedPredictiveAgentPrediction:
    prediction_id: int
    prediction_run_id: int
    match_id: int
    agent_code: str
    prediction_status: str
    selection_side: int | None
    win_probability: Decimal | None
    probability_representation: str | None
    model_version: str
    feature_version: str
    config_version: str
    parameter_schema_version: str
    agent_config_version_id: int
    as_of: datetime
    abstain_reason_code: str | None = None


@dataclass(frozen=True)
class PredictiveAgentMatrixPrediction:
    match_id: int
    agent_config_version_id: int
    result: PredictiveAgentResultV1
    experiment_id: str | None = None
    walk_forward_fold: int | None = None
    variant_id: str | None = None
    #: Match version that produced the target's player orientation.
    match_version_id: int | None = None
    #: Exact request-time Agent 1 rating state, when the caller has it. Written
    #: in the same transaction as the prediction so neither can commit alone.
    agent1_features: Agent1FeatureContext | None = None
    # Opt-in private reference capture, exact request/result bytes.
    agent2_input_evidence: bytes | None = None


def insert_prediction_run_targets(
    conn: psycopg.Connection,
    *,
    prediction_run_id: int,
    match_ids: Iterable[int],
) -> None:
    rows = [(prediction_run_id, match_id) for match_id in match_ids]
    if not rows:
        return
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO prediction_run_targets (prediction_run_id, match_id)
            VALUES (%s, %s)
            """,
            rows,
        )


def persist_predictive_agent_result(
    conn: psycopg.Connection,
    *,
    prediction_run_id: int,
    match_id: int,
    agent_config_version_id: int,
    result: PredictiveAgentResultV1,
    prediction_locked_at: datetime,
    experiment_id: str | None = None,
    walk_forward_fold: int | None = None,
    variant_id: str | None = None,
) -> int:
    if result.agent_code not in PREDICTIVE_AGENT_CODES:
        raise PredictiveAgentContractError("result.agent_code must be a predictive agent")
    abstain_reason_code = _validated_abstain_reason_code(result)
    return conn.execute(
        """
        INSERT INTO predictions (
            match_id,
            prediction_run_id,
            agent_config_version_id,
            agent_code,
            prediction_status,
            selection_side,
            win_probability,
            probability_representation,
            model_version,
            feature_version,
            experiment_id,
            walk_forward_fold,
            variant_id,
            as_of,
            prediction_locked_at,
            abstain_reason_code
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s::numeric, %s, %s, %s,
            %s, %s, %s, %s, %s, %s
        )
        RETURNING prediction_id
        """,
        (
            match_id,
            prediction_run_id,
            agent_config_version_id,
            result.agent_code,
            result.prediction_status,
            result.selected_side,
            result.db_probability,
            result.probability_representation,
            result.model_version,
            result.feature_version,
            experiment_id,
            walk_forward_fold,
            variant_id,
            result.as_of,
            prediction_locked_at,
            abstain_reason_code,
        ),
    ).fetchone()[0]


def _validated_abstain_reason_code(result: PredictiveAgentResultV1) -> str | None:
    """Fail closed if an abstained result carries a non-canonical reason.

    Predicted rows must never persist a reason. Abstained rows must carry the
    stable canonical code for their agent; this mirrors the DB check constraints
    added in ``0017_prediction_abstention_reasons``.
    """
    if result.prediction_status != "ABSTAINED":
        return None
    reason = result.abstain_reason
    if not canonical_reason_for_agent(result.agent_code, reason):
        raise PredictiveAgentContractError(
            f"ABSTAINED result for {result.agent_code} must carry a canonical abstain_reason"
        )
    return reason


def _snapshot_in_fixture_orientation(
    conn: psycopg.Connection,
    snapshot: PredictionFeatureSnapshot,
    observations: Sequence[IdentityResolutionObservation],
) -> PredictionFeatureSnapshot:
    """Bind model-side rating values to the same ordered original fixture slots.

    Never change the prediction, swap features, or infer an identity mapping.
    The original IDs satisfy the immutable match-version FK; exact model IDs
    are retained in the run/match/version-linked identity provenance, committed
    atomically with this snapshot. Without provenance the existing FK still
    rejects mismatches.
    """
    if not observations:
        return snapshot
    original = conn.execute(
        "SELECT player_1_id, player_2_id FROM match_versions "
        "WHERE match_version_id = %s AND match_id = %s",
        (snapshot.match_version_id, snapshot.match_id),
    ).fetchone()
    if original is None:
        raise PredictiveAgentContractError("snapshot fixture version does not belong to match")
    if any(
        o.prediction_run_id != snapshot.prediction_run_id
        or o.match_id != snapshot.match_id
        or o.match_version_id != snapshot.match_version_id
        or o.predicted_at != snapshot.as_of
        or o.capture_source != CAPTURE_SOURCE_LIVE
        for o in observations
    ):
        raise PredictiveAgentContractError("snapshot identity provenance lineage mismatch")
    mapping = {o.original_player_id: o.model_player_id for o in observations}
    if len(observations) != 2 or set(mapping) != set(original):
        raise PredictiveAgentContractError("snapshot requires both ordered fixture identity mappings")
    if tuple(mapping[pid] for pid in original) != (snapshot.player_1_id, snapshot.player_2_id):
        raise PredictiveAgentContractError("snapshot model-player orientation differs from provenance")
    return replace(snapshot, player_1_id=int(original[0]), player_2_id=int(original[1]))


def persist_and_finalize_prediction_matrix(
    conn: psycopg.Connection,
    *,
    prediction_run_id: int,
    rows: Sequence[PredictiveAgentMatrixPrediction],
    prediction_finalized_at: datetime,
    ended_at: datetime,
    require_agent1_features: bool = False,
    identity_resolution_observations: Sequence[IdentityResolutionObservation] = (),
) -> list[int]:
    """Persist a finalized prediction matrix.

    ``identity_resolution_observations`` is opt-in. When supplied, the exact
    run-time player-resolution decisions are written inside the same transaction as
    the predictions, so neither can commit without the other. The default is empty,
    which preserves the live runner's current behaviour byte-for-byte.
    """
    inserted_ids: list[int] = []
    by_match: dict[int, list[IdentityResolutionObservation]] = {}
    for observation in identity_resolution_observations:
        if observation.prediction_run_id != prediction_run_id:
            raise PredictiveAgentContractError("identity provenance belongs to another run")
        by_match.setdefault(observation.match_id, []).append(observation)
    with conn.transaction():
        conn.execute("SET CONSTRAINTS fk_predictions_prediction_run_finalization DEFERRED")
        parent = conn.execute(
            """
            SELECT run_status, prediction_finalized_at, prediction_contract_version
            FROM prediction_runs
            WHERE prediction_run_id = %s
            FOR UPDATE
            """,
            (prediction_run_id,),
        ).fetchone()
        if parent is None:
            raise PredictiveAgentContractError("prediction_run_id must reference an existing run")
        run_status, existing_finalized_at, contract_version = parent
        if (
            run_status != "RUNNING"
            or existing_finalized_at is not None
            or contract_version != "predictive_agent_result_v1"
        ):
            raise PredictiveAgentContractError(
                "predictive_agent_result_v1 matrix persistence requires a RUNNING, unfinalized run"
            )

        for row in rows:
            if (
                require_agent1_features
                and row.result.agent_code == "AGENT_1_SURFACE_ELO"
                and row.agent1_features is None
            ):
                raise PredictiveAgentContractError(
                    "AGENT_1_SURFACE_ELO requires request-time feature evidence"
                )
            if row.agent1_features is not None:
                if row.result.agent_code != "AGENT_1_SURFACE_ELO":
                    raise PredictiveAgentContractError(
                        "agent1_features may only be attached to AGENT_1_SURFACE_ELO results"
                    )
                if row.match_version_id is None:
                    raise PredictiveAgentContractError(
                        "agent1_features requires the bound match_version_id"
                    )
            prediction_id = persist_predictive_agent_result(
                conn,
                prediction_run_id=prediction_run_id,
                match_id=row.match_id,
                agent_config_version_id=row.agent_config_version_id,
                result=row.result,
                prediction_locked_at=prediction_finalized_at,
                experiment_id=row.experiment_id,
                walk_forward_fold=row.walk_forward_fold,
                variant_id=row.variant_id,
            )
            inserted_ids.append(prediction_id)
            if row.agent2_input_evidence is not None:
                if row.result.agent_code != "AGENT_2_HIERARCHICAL_MARKOV" or row.match_version_id is None:
                    raise PredictiveAgentContractError("Agent 2 evidence requires a bound Agent 2 prediction")
                from sports_edge_tennis.data.agent2_input_evidence import persist_agent2_input
                persist_agent2_input(
                    conn, prediction_id=prediction_id,
                    match_version_id=row.match_version_id,
                    payload=row.agent2_input_evidence,
                )
            if row.agent1_features is not None:
                snapshot = row.agent1_features.to_snapshot(
                    prediction_id=prediction_id,
                    prediction_run_id=prediction_run_id,
                    match_id=row.match_id,
                    match_version_id=row.match_version_id,
                    agent_config_version_id=row.agent_config_version_id,
                    prediction_locked_at=prediction_finalized_at,
                )
                persist_feature_snapshot(conn, _snapshot_in_fixture_orientation(
                    conn, snapshot, by_match.get(row.match_id, ()),
                ))

        if identity_resolution_observations:
            persist_identity_resolutions(conn, identity_resolution_observations)

        conn.execute(
            """
            UPDATE prediction_runs
            SET run_status = 'COMPLETED',
                prediction_finalized_at = %s,
                ended_at = %s
            WHERE prediction_run_id = %s
            """,
            (prediction_finalized_at, ended_at, prediction_run_id),
        )
    return inserted_ids


def load_finalized_predictive_agent_predictions(
    conn: psycopg.Connection,
    *,
    prediction_run_id: int,
    include_legacy: bool = False,
) -> list[PersistedPredictiveAgentPrediction]:
    contract_filter = (
        "pr.prediction_contract_version IN ('predictive_agent_result_v1', 'legacy_prediction_ledger_v1')"
        if include_legacy
        else "pr.prediction_contract_version = 'predictive_agent_result_v1'"
    )
    rows = conn.execute(
        f"""
        SELECT
            p.prediction_id,
            p.prediction_run_id,
            p.match_id,
            p.agent_code::text,
            p.prediction_status::text,
            p.selection_side,
            p.win_probability,
            p.probability_representation,
            p.model_version,
            p.feature_version,
            acv.config_version,
            acv.parameter_schema_version,
            p.agent_config_version_id,
            p.as_of,
            p.abstain_reason_code
        FROM predictions p
        JOIN prediction_runs pr
          ON pr.prediction_run_id = p.prediction_run_id
        JOIN agent_config_versions acv
          ON acv.agent_config_version_id = p.agent_config_version_id
        WHERE p.prediction_run_id = %s
          AND pr.run_status = 'COMPLETED'
          AND pr.prediction_finalized_at IS NOT NULL
          AND {contract_filter}
        ORDER BY p.match_id, p.agent_code
        """,
        (prediction_run_id,),
    ).fetchall()
    return [PersistedPredictiveAgentPrediction(*row) for row in rows]
