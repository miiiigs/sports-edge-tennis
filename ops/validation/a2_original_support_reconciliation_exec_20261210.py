"""Read-only December 10 recovery and execution for the original A2 support audit.

Re-derives the published 466 A2-available settled cohort from stored original
first-issue rows, verifies the published 257/209 and 82/35 subsets and the
unchanged A2 control, then writes the strict reconciliation inputs consumed by
``sports_edge_tennis.validation.agent2_original_support_reconciliation``.

No database writes, no model changes, no provider calls, no promotion, no HALT
change.  Per-row output stays in the private output directory; stdout is
aggregate-only.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path

import psycopg

from sports_edge_tennis.validation.agent2_specialist_audit import (
    CATEGORIES, evaluate_category, minimum_supported, substantial_disagreement,
    well_supported,
)
from sports_edge_tennis.validation.agent2_paired_experiment import PairedFixture, evaluate
from sports_edge_tennis.validation.manager_c_identity_comparison import build_rows
from sports_edge_tennis.validation.manager_c_original_source import (
    HISTORICAL_AS_OF, TRAIN_START, VALIDATION_END, read, research_snapshot, select_cohorts,
)

VERSION = "A2_ORIGINAL_SUPPORT_RECONCILIATION_EXEC_V2"
A1 = "AGENT_1_SURFACE_ELO"
A2 = "AGENT_2_HIERARCHICAL_MARKOV"
EXPECTED = {
    "settled": 599, "a2_present": 466, "a2_absent": 133,
    "met_old_minimum": 257, "other": 209, "strong": 82,
    "strong_disagreement": 35, "disagreement_all": 253,
}
PUBLISHED_BRIER = {
    "WELL_SUPPORTED_BOTH": (82, 0.24400, 0.23412),
    "MINIMUM_SUPPORTED": (257, 0.23449, 0.23611),
    "SUBSTANTIAL_DISAGREEMENT": (253, 0.22018, 0.23590),
    "WELL_SUPPORTED_AND_DISAGREEMENT": (35, 0.25563, 0.23213),
}


def _dsn() -> str:
    direct = os.environ.get("TENNIS_DATABASE_URL")
    if not direct:
        raise SystemExit("authorized restricted TENNIS_DATABASE_URL required")
    return direct

def _sha256(data: bytes) -> str:
    return sha256(data).hexdigest()


def _json_bytes(value) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=1, default=str) + "\n").encode()


def _support_stats(conn, rows) -> dict[tuple[int, int], dict[str, int]]:
    values, params = [], []
    for row in rows:
        for player_id in (row["player_1_id"], row["player_2_id"]):
            values.append("(%s::bigint, %s::bigint, %s::timestamptz)")
            params.extend([row["match_id"], player_id, row["a1_as_of"]])
    if not values:
        return {}
    query = f"""
        WITH targets(match_id, player_id, cutoff) AS (VALUES {','.join(values)})
        SELECT t.match_id, t.player_id, count(*) AS matches,
               coalesce(sum(s.service_points_played),0) AS service_points,
               coalesce(sum(s.return_points_won),0) AS return_points_won
        FROM targets t
        JOIN match_stat_observations s
          ON s.player_id=t.player_id AND s.observation_kind='RAW_SOURCE'
         AND s.source_observed_at <= t.cutoff AND s.as_of <= t.cutoff
         AND s.ingested_at <= t.cutoff AND s.service_points_played > 0
        GROUP BY t.match_id, t.player_id
    """
    out = {}
    for match_id, player_id, matches, serve, returns in conn.execute(query, params):
        out[(int(match_id), int(player_id))] = {
            "matches": int(matches), "service_points": int(serve),
            "return_points": int(returns),
        }
    return out


def _anchor_evidence(conn, pairs):
    query = """
        WITH x(prediction_id, match_version_id) AS (
            SELECT * FROM unnest(%s::bigint[], %s::bigint[])
        )
        SELECT x.prediction_id, p.prediction_run_id, p.match_id,
               p.prediction_status::text, p.as_of, p.prediction_locked_at,
               p.created_at, p.model_version, p.feature_version,
               p.agent_config_version_id, acv.config_version,
               x.match_version_id, v.match_start_at,
               v.player_1_id, v.player_2_id,
               pr.prediction_finalized_at, pr.run_status,
               mvs.source_system, mvs.source_match_id, mvs.source_record_hash,
               res.winner_side, res.outcome_status, res.known_at
        FROM x
        JOIN predictions p ON p.prediction_id=x.prediction_id
        JOIN agent_config_versions acv
          ON acv.agent_config_version_id=p.agent_config_version_id
        JOIN match_versions v ON v.match_version_id=x.match_version_id
        JOIN prediction_runs pr ON pr.prediction_run_id=p.prediction_run_id
        LEFT JOIN LATERAL (
            SELECT source_system, source_match_id, source_record_hash
            FROM match_version_sources s
            WHERE s.match_version_id=x.match_version_id
            ORDER BY source_system, source_match_id, source_record_hash
            LIMIT 1
        ) mvs ON TRUE
        LEFT JOIN LATERAL (
            SELECT r.winner_side, r.outcome_status::text AS outcome_status,
                   GREATEST(r.as_of, r.source_observed_at, r.ingested_at) AS known_at
            FROM match_result_observations r
            WHERE r.match_id=p.match_id
              AND GREATEST(r.as_of, r.source_observed_at, r.ingested_at) <= %s
            ORDER BY GREATEST(r.as_of, r.source_observed_at, r.ingested_at) DESC,
                     r.match_result_observation_id DESC
            LIMIT 1
        ) res ON TRUE
        ORDER BY p.match_id
    """
    ids = [p[0] for p in pairs]
    versions = [p[1] for p in pairs]
    out = {}
    for row in conn.execute(query, (ids, versions, HISTORICAL_AS_OF)):
        keys = ("prediction_id", "prediction_run_id", "match_id", "prediction_status",
                "as_of", "prediction_locked_at", "created_at", "model_version",
                "feature_version", "agent_config_version_id", "config_version",
                "match_version_id", "match_start_at", "player_1_id", "player_2_id",
                "prediction_finalized_at", "run_status", "source_system",
                "source_match_id", "source_record_hash", "winner_side",
                "outcome_status", "known_at")
        out[int(row[0])] = dict(zip(keys, row))
    return out


def _metrics(rows, key):
    n = len(rows)
    if not n:
        return {"n": 0, "accuracy": None, "brier": None}
    return {
        "n": n,
        "accuracy": sum((r[key] > .5) == (r["winner"] == 1) for r in rows) / n,
        "brier": sum((r[key] - (1 if r["winner"] == 1 else 0)) ** 2 for r in rows) / n,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    outdir: Path = args.output_dir
    if outdir.exists() and any(outdir.iterdir()):
        parser.error("output directory must be new or empty")
    outdir.mkdir(parents=True, exist_ok=True)

    started = datetime.now(UTC)
    with psycopg.connect(_dsn(), autocommit=True, connect_timeout=30,
                         options="-c default_transaction_read_only=on") as conn, research_snapshot(conn, timeout_seconds=180):
        if conn.execute("SELECT current_user, session_user").fetchone() != ("tennis_research", "tennis_research"):
            raise SystemExit("dedicated restricted research login required")
        read_only = conn.execute("SHOW transaction_read_only").fetchone()[0]
        if read_only != "on":
            raise SystemExit("read-only transaction not established")
        server = conn.execute("SELECT current_user, current_database(), version()").fetchone()
        diagnostic_storage = {
            "prediction_feature_snapshots_table": conn.execute(
                "SELECT to_regclass('public.prediction_feature_snapshots')"
            ).fetchone()[0],
            "prediction_diagnostic_columns": conn.execute(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_schema='public' AND table_name IN "
                "('predictions','prediction_runs','prediction_run_targets') "
                "AND (column_name ILIKE '%diagnostic%' OR column_name ILIKE '%payload%')"
            ).fetchone()[0],
        }
        diagnostic_payloads_available = bool(
            diagnostic_storage["prediction_feature_snapshots_table"]) or \
            diagnostic_storage["prediction_diagnostic_columns"] > 0
        sentinel = {
            "role": "tennis_research",
            "select_predictions": conn.execute(
                "SELECT has_table_privilege('tennis_research','public.predictions','SELECT')"
            ).fetchone()[0],
            "insert_predictions": conn.execute(
                "SELECT has_table_privilege('tennis_research','public.predictions','INSERT')"
            ).fetchone()[0],
            "select_agent_config_versions": conn.execute(
                "SELECT has_table_privilege('tennis_research','public.agent_config_versions','SELECT')"
            ).fetchone()[0],
            "select_match_version_sources": conn.execute(
                "SELECT has_table_privilege('tennis_research','public.match_version_sources','SELECT')"
            ).fetchone()[0],
        }

        if not (sentinel["select_predictions"] and sentinel["select_agent_config_versions"]
                and sentinel["select_match_version_sources"]) or sentinel["insert_predictions"]:
            raise SystemExit("restricted research role lacks required read-only access")
        data = read(conn, start=TRAIN_START, end=VALIDATION_END, as_of=HISTORICAL_AS_OF)
        cohorts = select_cohorts(data)
        settled = [r for r in cohorts["later"] if r["winner"] in (1, 2)]
        a2_rows = [r for r in settled if A2 in data["agents"].get(r["match_id"], {})]
        if (len(settled), len(a2_rows), len(settled) - len(a2_rows)) != (
                EXPECTED["settled"], EXPECTED["a2_present"], EXPECTED["a2_absent"]):
            raise SystemExit("recovered settled/A2 counts do not match the archived cohort")

        built = build_rows(conn)
        by_id = {r["match_id"]: r for r in built["rows"]}
        targets = {t["match_id"]: t for t in built["targets"]}
        recovered = []
        for record in a2_rows:
            mid = record["match_id"]
            row, target = by_id[mid], targets[mid]
            preds = built["data"]["meta"][mid]["predictions"]
            recovered.append({
                "match_id": mid, "winner": int(record["winner"]),
                "tour": record.get("tour") or record.get("tour_scope"),
                "surface": target.get("surface") or "UNKNOWN",
                "player_1_id": int(target["player_1_id"]),
                "player_2_id": int(target["player_2_id"]),
                "a1_prediction_id": preds[A1]["prediction_id"],
                "a2_prediction_id": preds[A2]["prediction_id"],
                "a1_as_of": target["a1_as_of"].isoformat(),
                "match_version_id": int(built["data"]["meta"][mid]["fixture_version_id"]),
                "a1_p1": row["a1_bridged_replay_p1"],
                "a1_stored_p1": row.get("a1_stored_p1"),
                "a2_p1": (row.get("agents_p1") or {})[A2],
            })
        stats = _support_stats(conn, recovered)
        for row in recovered:
            s1 = stats.get((row["match_id"], row["player_1_id"]), {})
            s2 = stats.get((row["match_id"], row["player_2_id"]), {})
            row.update({
                "p1_matches": s1.get("matches", 0), "p2_matches": s2.get("matches", 0),
                "p1_service_points": s1.get("service_points", 0),
                "p2_service_points": s2.get("service_points", 0),
                "p1_return_points": s1.get("return_points", 0),
                "p2_return_points": s2.get("return_points", 0),
            })
            row["old_label"] = "MET_OLD_MINIMUM" if minimum_supported(row) else "OTHER"
            row["old_strong"] = bool(well_supported(row))
            row["old_strong_disagreement"] = bool(
                well_supported(row) and substantial_disagreement(row))

        labels = {
            "met_old_minimum": sum(r["old_label"] == "MET_OLD_MINIMUM" for r in recovered),
            "other": sum(r["old_label"] == "OTHER" for r in recovered),
            "strong": sum(r["old_strong"] for r in recovered),
            "strong_disagreement": sum(r["old_strong_disagreement"] for r in recovered),
            "disagreement_all": sum(substantial_disagreement(r) for r in recovered),
        }
        expected_labels = {
            "met_old_minimum": EXPECTED["met_old_minimum"], "other": EXPECTED["other"],
            "strong": EXPECTED["strong"], "strong_disagreement": EXPECTED["strong_disagreement"],
            "disagreement_all": EXPECTED["disagreement_all"],
        }
        if labels != expected_labels:
            raise SystemExit("recovered support labels do not match the published cohort")

        category_checks = {}
        for category in CATEGORIES:
            report = evaluate_category(recovered, category)
            n, a1_published, a2_published = PUBLISHED_BRIER[category.code]
            category_checks[category.code] = {
                "n": report["n"], "a1_brier": report["a1"]["brier"],
                "a2_brier": report["a2"]["brier"],
                "published": {"n": n, "a1_brier": a1_published,
                              "a2_brier": a2_published},
                "n_matches": report["n"] == n,
                "a1_brier_matches_1e5": abs(report["a1"]["brier"] - a1_published) < 1e-5,
                "a2_brier_matches_1e5": abs(report["a2"]["brier"] - a2_published) < 1e-5,
            }
        if not all(v["n_matches"] and v["a1_brier_matches_1e5"]
                   and v["a2_brier_matches_1e5"] for v in category_checks.values()):
            raise SystemExit("recovered categories do not reproduce published evidence")

        pairs = [(r["a2_prediction_id"], r["match_version_id"]) for r in recovered]
        evidence = _anchor_evidence(conn, pairs)
        missing_evidence = [r["match_id"] for r in recovered
                            if r["a2_prediction_id"] not in evidence]
        if missing_evidence:
            raise SystemExit("original prediction evidence missing for recovered fixtures")

        roster, private_rows, clocks = [], [], []
        for row in recovered:
            ev = evidence[row["a2_prediction_id"]]
            revision = f"mv:{ev['match_version_id']}"
            if ev["source_record_hash"]:
                revision += f";src:{ev['source_system']}:{ev['source_match_id']}"
            reference = (f"db://railway/predictions/{ev['prediction_id']}"
                         f"@railway/{ev['match_version_id']}")
            anchor = {
                "match_id": row["match_id"],
                "prediction_id": ev["prediction_id"],
                "prediction_run_id": ev["prediction_run_id"],
                "player_1_id": ev["player_1_id"],
                "player_2_id": ev["player_2_id"],
                "model_version": ev["model_version"],
                "feature_version": ev["feature_version"],
                "config_version": ev["config_version"],
                "cutoff": ev["as_of"].isoformat(),
                "fixture_revision": revision,
                # No original model-input digest is persisted anywhere.  The
                # strict run must not invent one.
                "input_digest": None,
                "old_label": row["old_label"],
                "tour": row["tour"],
                "source_reference": reference,
                "old_strong": row["old_strong"],
                "old_strong_disagreement": row["old_strong_disagreement"],
            }
            roster.append(anchor)
            clock = {
                "match_id": row["match_id"], "prediction_id": ev["prediction_id"],
                "prediction_run_id": ev["prediction_run_id"],
                "as_of": ev["as_of"].isoformat(),
                "prediction_locked_at": ev["prediction_locked_at"].isoformat(),
                "prediction_created_at": ev["created_at"].isoformat(),
                "run_finalized_at": ev["prediction_finalized_at"].isoformat()
                if ev["prediction_finalized_at"] else None,
                "match_start_at": ev["match_start_at"].isoformat()
                if ev["match_start_at"] else None,
                "status": ev["prediction_status"], "run_status": ev["run_status"],
            }
            clocks.append(clock)
            private_rows.append({
                **anchor, **row,
                "source_system": ev["source_system"],
                "source_match_id": ev["source_match_id"],
                "source_record_hash": ev["source_record_hash"],
                "prediction_status": ev["prediction_status"],
                "run_status": ev["run_status"],
                "result_outcome_status": ev["outcome_status"],
                "result_known_at": ev["known_at"].isoformat() if ev["known_at"] else None,
            })

        rules = [{
            "model_version": "agent2_hierarchical_markov_v1",
            "config_version": "agent2_hierarchical_markov_config_v1",
            "matches": 5, "service_points": 250, "return_points": 250,
            "source_reference": "db://railway/agent_config_versions/2",
        }]

        clock_counts = Counter()
        for clock in clocks:
            start = clock["match_start_at"]
            lock = clock["prediction_locked_at"]
            cutoff = clock["as_of"]
            if clock["status"] != "PREDICTED":
                clock_counts["not_predicted"] += 1
            if start is None:
                clock_counts["missing_start"] += 1
            elif lock >= start:
                clock_counts["locked_at_or_after_start"] += 1
            elif cutoff > lock:
                clock_counts["cutoff_after_lock"] += 1
            else:
                clock_counts["cutoff_before_lock_before_start"] += 1

        def control(rows):
            return {"a1_identity_bridged_replay": _metrics(rows, "a1_p1"), "a2_stored_control": _metrics(rows, "a2_p1")}

        minimum = [r for r in recovered if r["old_label"] == "MET_OLD_MINIMUM"]
        strong = [r for r in recovered if r["old_strong"]]
        result = {
            "version": VERSION,
            "executed_at_utc": started.isoformat(),
            "window": {"start": TRAIN_START.isoformat(), "end": VALIDATION_END.isoformat(),
                       "as_of": HISTORICAL_AS_OF.isoformat()},
            "connection": {
                "user": server[0], "database": server[1],
                "server_version": server[2].split(",")[0],
                "transaction_read_only": read_only,
                "restricted_role_sentinel": sentinel,
                "restricted_role_used_for_read": True,
                "transaction_isolation": conn.execute("SHOW transaction_isolation").fetchone()[0],
                "restricted_role_gap": None,
            },
            "counts": {"settled": len(settled), "a2_present": len(recovered),
                       "a2_absent": len(settled) - len(recovered), **labels},
            "published_comparison": category_checks,
            "membership": {
                "match_ids_sha256": _sha256(json.dumps(
                    sorted(r["match_id"] for r in roster), separators=(",", ":")).encode()),
                "prediction_ids_sha256": _sha256(json.dumps(
                    sorted(r["prediction_id"] for r in roster), separators=(",", ":")).encode()),
                "match_version_ids_sha256": _sha256(json.dumps(
                    sorted(r["match_version_id"] for r in recovered), separators=(",", ":")).encode()),
                "roster_sha256": None,
                "independent_membership_manifest_available": False,
            },
            "control_verification": {
                "full_466": control(recovered),
                "minimum_257": control(minimum),
                "strong_82": control(strong),
                "adjustment_applied": False,
                "published_a2_brier_reproduced": all(
                    v["a2_brier_matches_1e5"] for v in category_checks.values()),
            },
            "decision_clocks": dict(clock_counts),
            "irrecoverable": {
                "original_a2_diagnostic_payloads": 0 if diagnostic_payloads_available else len(recovered),
                "original_model_input_digests": sum(r["input_digest"] is None for r in roster),
                "reviewed_input_visibility_records": len(recovered),
                "lawful_original_opponent_context_records": len(recovered),
                "original_membership_manifest": 1,
            },
            "diagnostic_storage_probe": diagnostic_storage,
            "writes": {"database": False, "production": False, "migrations": False,
                       "provider_calls": False, "spending": False, "deployment": False,
                       "model_promotion": False, "halt_change": False},
            "classified_at": datetime.now(UTC).isoformat(),
        }

        # Attempt the preregistered five-arm evaluator on the full and reduced
        # fixture sets with no adjusted arm.  It must refuse support, not impute.
        def attempt(rows, name):
            fixtures = [PairedFixture(
                match_id=r["match_id"], tour=r["tour"] or "UNKNOWN",
                surface=r["surface"] or "UNKNOWN", winner=r["winner"],
                a1_p1=r["a1_p1"], a2_control_p1=r["a2_p1"],
                a2_adjusted_p1=None, evidence_status="PIT_UNVERIFIED",
                exclusion_reason="ORIGINAL_A2_DIAGNOSTICS_AND_REVIEWED_INPUTS_MISSING",
                uncertainty_block=None) for r in rows]
            report = evaluate(fixtures, expected_fixture_ids=[r["match_id"] for r in rows])
            return {"set": name, "eligible": report["eligible"],
                    "paired_settled": report["paired_settled"],
                    "exclusions": report["exclusions"],
                    "coverage": report["coverage"],
                    "result_available": report["paired_settled"] > 0}
        result["experiment_attempts"] = [attempt(recovered, "FULL_466"),
                                         attempt(minimum, "REDUCED_MINIMUM_257")]

        roster_bytes = _json_bytes(roster)
        result["membership"]["roster_sha256"] = _sha256(roster_bytes)
        (outdir / "roster.json").write_bytes(roster_bytes)
        (outdir / "diagnostics.json").write_bytes(_json_bytes([]))
        (outdir / "rules.json").write_bytes(_json_bytes(rules))
        (outdir / "private_rows.json").write_bytes(_json_bytes(private_rows))
        (outdir / "execution_evidence.json").write_bytes(_json_bytes(result))
        (outdir / "reconciled_private.json").unlink(missing_ok=True)

        print(json.dumps({
            "version": VERSION,
            "connection_read_only": read_only,
            "restricted_role_sentinel": sentinel,
            "counts": result["counts"],
            "published_comparison_ok": all(
                v["n_matches"] and v["a1_brier_matches_1e5"] and v["a2_brier_matches_1e5"]
                for v in category_checks.values()),
            "control_full_466": result["control_verification"]["full_466"],
            "decision_clocks": result["decision_clocks"],
            "irrecoverable": result["irrecoverable"],
            "experiment_attempts": result["experiment_attempts"],
            "roster_sha256": result["membership"]["roster_sha256"],
            "match_ids_sha256": result["membership"]["match_ids_sha256"],
            "prediction_ids_sha256": result["membership"]["prediction_ids_sha256"],
        }, indent=1, default=str))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
