"""Private Agent 2 request-time evidence, not a reconstruction from current rows."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
import re

from sports_edge_tennis.agents import agent2_hierarchical_markov as a2


def _json_default(value):
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("non-finite model input")
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("model clock must be timezone-aware")
        return value.isoformat()
    raise TypeError(f"unsupported evidence value {type(value).__name__}")


def _bytes(value):
    return json.dumps(value, default=_json_default, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def capture_agent2_input(*, target, request, config, result, code_revision):
    """Call with the actual objects consumed and returned by predict."""
    if not re.fullmatch(r"[0-9a-f]{40}", code_revision):
        raise ValueError("full code revision required")
    if (target.player_1_id, target.player_2_id) != (request.player_1_id, request.player_2_id):
        raise ValueError("ordered target identity differs from request")
    return _bytes({
        "contract": "private_agent2_input_v1",
        "code_revision_asserted": code_revision,
        "target": asdict(target),
        "request": asdict(request),
        "config": asdict(config),
        "result": asdict(result),
        # Aggregate inputs are exact. Source-receipt provenance is a distinct
        # requirement and must not be inferred from totals or current tables.
        "source_receipt_lineage": "UNKNOWN",
    })


def replay_agent2_input(payload, digest):
    """Recompute from retained bytes only; no database or source calls."""
    if sha256(payload).hexdigest() != digest:
        raise ValueError("input evidence digest mismatch")
    data = json.loads(payload)
    if data["contract"] != "private_agent2_input_v1":
        raise ValueError("unsupported input evidence contract")
    raw = dict(data["request"])
    for key in ("player_1_state", "player_2_state"):
        raw[key] = a2.PlayerServeReturnState(**raw[key])
    raw["population_prior_state"] = a2.PopulationPriorState(**raw["population_prior_state"])
    raw["as_of"] = datetime.fromisoformat(raw["as_of"])
    if raw["scoring_rule_version"] is not None:
        raw["scoring_rule_version"] = a2.ScoringRuleVersion(raw["scoring_rule_version"])
    if raw["resolver_abstain_reason"] is not None:
        raw["resolver_abstain_reason"] = a2.AbstainReason(raw["resolver_abstain_reason"])
    config = a2.Agent2Config(**data["config"])
    result = a2.predict(a2.PredictionRequest(**raw), config=config)
    if _bytes(asdict(result)) != _bytes(data["result"]):
        raise ValueError("replay differs from retained result")
    return result


def persist_agent2_input(conn, *, prediction_id, match_version_id, payload):
    """Called inside prediction finalization transaction. No DDL or overwrite."""
    data = json.loads(payload)
    target = data["target"]
    if target["match_version_id"] != match_version_id:
        raise ValueError("input evidence match version mismatch")
    digest = sha256(payload).hexdigest()
    replay_agent2_input(payload, digest)
    cursor = conn.execute(
        """
        INSERT INTO private_agent2_input_evidence
          (prediction_id, match_version_id, payload, payload_sha256)
        SELECT p.prediction_id, mv.match_version_id, %s, %s
        FROM predictions p
        JOIN match_versions mv ON mv.match_id = p.match_id
        WHERE p.prediction_id=%s AND mv.match_version_id=%s
          AND p.match_id=%s
          AND p.agent_code='AGENT_2_HIERARCHICAL_MARKOV'
          AND p.as_of=%s AND p.model_version=%s AND p.feature_version=%s
          AND p.prediction_status::text=%s
          AND p.selection_side IS NOT DISTINCT FROM %s::smallint
          AND p.win_probability IS NOT DISTINCT FROM %s::numeric
        """,
        (payload, digest, prediction_id, match_version_id, target["match_id"],
         datetime.fromisoformat(data["request"]["as_of"]),
         data["result"]["model_version"], data["result"]["feature_version"],
         data["result"]["prediction_status"], data["result"]["selection_side"],
         data["result"]["win_probability"]),
    )
    if cursor.rowcount != 1:
        raise ValueError("input evidence does not bind to persisted prediction")
