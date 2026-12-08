"""Offline, hash-bound entrypoint for the preregistered five-arm A2 experiment.

This is an evaluator, not a source-data reconstruction or rights attestation.
Never publish the private input manifest; stdout contains aggregates only.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import fields
from datetime import datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path

from sports_edge_tennis.agents.agent2_hierarchical_markov import (
    AbstainReason, PlayerServeReturnState, PopulationPriorState,
    PredictionRequest, ScoringRuleVersion,
)
from sports_edge_tennis.validation.agent2_opponent_context_shadow import OpponentHistory
from sports_edge_tennis.validation.agent2_original_a1_binding import OriginalA1, run_bound
from sports_edge_tennis.validation.agent2_reviewed_manifest_batch import FrozenTarget, ReviewedInput

VERSION = "A2_REVIEWED_EXPERIMENT_MANIFEST_V1"


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _no_constant(value):
    raise ValueError("nonfinite JSON value")


def _clock(value):
    if not isinstance(value, str):
        raise ValueError("clock must be ISO 8601")
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("clock must include timezone")
    return dt


def _decimal(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("invalid decimal value")
    result = Decimal(value)
    if not result.is_finite():
        raise ValueError("nonfinite decimal")
    return result


def _optional_decimal(value):
    return None if value is None else _decimal(value)


def _integer(value):
    if type(value) is not int:
        raise ValueError("integer field required")
    return value


def _integer_list(values):
    if not isinstance(values, list):
        raise ValueError("list required")
    return tuple(_integer(value) for value in values)


def _object(cls, value, conversions=None):
    if not isinstance(value, dict):
        raise ValueError("object required")
    allowed = {f.name for f in fields(cls)}
    if set(value) - allowed:
        raise ValueError("unknown manifest field")
    data = dict(value)
    for key, convert in (conversions or {}).items():
        if key in data:
            data[key] = convert(data[key])
    return cls(**data)


def _counts(cls, value):
    return _object(cls, value, {f.name: _integer for f in fields(cls)})


def _request(value):
    return _object(PredictionRequest, value, {
        "player_1_id": _integer, "player_2_id": _integer, "best_of_sets": _integer,
        "as_of": _clock,
        "player_1_state": lambda x: _counts(PlayerServeReturnState, x),
        "player_2_state": lambda x: _counts(PlayerServeReturnState, x),
        "population_prior_state": lambda x: _counts(PopulationPriorState, x),
        "scoring_rule_version": lambda x: None if x is None else ScoringRuleVersion(x),
        "resolver_abstain_reason": lambda x: None if x is None else AbstainReason(x),
    })


def _history(values):
    if not isinstance(values, list):
        raise ValueError("history array required")
    conversions = {key: _clock for key in
                   ("match_start", "strength_as_of", "strength_available_at", "stats_available_at")}
    conversions.update({key: _integer for key in
                        ("match_id", "player_id", "opponent_id", "serve_won", "serve_played",
                         "return_won", "return_played")})
    conversions.update({key: lambda x: float(_decimal(x)) for key in
                        ("opponent_serve", "opponent_return", "context_serve")})
    return tuple(_object(OpponentHistory, item, conversions) for item in values)


def _target(value):
    conversions = {key: _integer for key in
                   ("match_id", "prediction_id", "prediction_run_id", "player_1_id", "player_2_id")}
    conversions.update({key: _clock for key in ("cutoff", "original_created_at", "match_start")})
    conversions.update(a1_p1=lambda x: None if x is None else float(_decimal(x)),
                       original_a2_p1=_optional_decimal,
                       winner_side=lambda x: None if x is None else _integer(x))
    return _object(FrozenTarget, value, conversions)


def _original(value):
    conversions = {key: _integer for key in
                   ("match_id", "prediction_id", "prediction_run_id", "player_1_id", "player_2_id")}
    conversions.update(cutoff=_clock, created_at=_clock, p1=_decimal)
    return _object(OriginalA1, value, conversions)


def _reviewed(value):
    return _object(ReviewedInput, value, {
        "prediction_id": _integer, "prediction_run_id": _integer,
        "request": _request, "history_1_ids": _integer_list, "history_2_ids": _integer_list,
        "history_1": _history, "history_2": _history,
    })


def _index(values, build, attribute):
    if not isinstance(values, list):
        raise ValueError("manifest array required")
    result = {}
    for value in values:
        item = build(value)
        key = getattr(item, attribute)
        if key in result:
            raise ValueError("duplicate manifest record")
        result[key] = item
    return result


def evaluate_manifest(raw: bytes, *, expected_sha256: str, expected_membership_sha256: str):
    digest = sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise ValueError("manifest digest mismatch")
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                     parse_float=Decimal, parse_constant=_no_constant)
    required = {"version", "expected_fixture_ids", "freeze_reference",
                "targets", "original_a1", "reviewed_inputs"}
    if not isinstance(doc, dict) or set(doc) != required or doc["version"] != VERSION:
        raise ValueError("invalid manifest envelope")
    if not isinstance(doc["targets"], list):
        raise ValueError("target array required")
    result = run_bound(
        [_target(value) for value in doc["targets"]],
        _index(doc["reviewed_inputs"], _reviewed, "prediction_id"),
        _index(doc["original_a1"], _original, "match_id"),
        expected_fixture_ids=_integer_list(doc["expected_fixture_ids"]),
        expected_membership_sha256=expected_membership_sha256,
        freeze_reference=doc["freeze_reference"],
    )
    # No row-level fixture IDs, review references, or private input fields on stdout.
    result["original_a2_participation"].pop("fixture_status", None)
    result.pop("freeze_reference", None)
    result.update(manifest_sha256=digest, manifest_version=VERSION,
                  database_accessed=False, supplier_calls=0,
                  source_rights_verified=False, feature_visibility_verified=False,
                  independent_validation_verified=False, production_promotion=False)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--sha256", required=True, help="Expected exact reviewed input bytes digest")
    parser.add_argument("--membership-sha256", required=True, help="External frozen fixture register digest")
    args = parser.parse_args(argv)
    try:
        result = evaluate_manifest(args.manifest.read_bytes(), expected_sha256=args.sha256,
                                   expected_membership_sha256=args.membership_sha256)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, InvalidOperation):
        parser.error("reviewed manifest rejected; inspect private input locally")
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
