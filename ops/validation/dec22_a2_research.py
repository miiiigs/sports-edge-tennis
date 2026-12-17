"""December 22 Agent 2 availability experiment on the retained P06 cohort.

Reads the loopback retained PostgreSQL snapshot only; never writes, calls a
provider, promotes a model or changes production thresholds.  Reconstructs
point-in-time Agent 2 requests for the P06 fixtures from retained match/stat
history and evaluates clearly labelled retrospective research availability
alternatives against the original P06 issued predictions.

The reconstruction is retrospective and structurally bound to retained snapshot
history; it is not an original production request archive and any mismatch
against the original stored ballots is reported explicitly.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg

from dec17_integrated_selection_scorecard import (
    A1, A2, A3, EXPECTED, POLICY, SPLIT,
    load_bound, p_one, present_grade, stored_pick, ts, vote,
)
from sports_edge_tennis.agents import agent2_hierarchical_markov as a2
from sports_edge_tennis.data import agent2_history as a2h
from sports_edge_tennis.data.model_identity import resolve_model_player_ids
from sports_edge_tennis.manager.consensus import evaluate_consensus
from sports_edge_tennis.manager.contracts import ManagerPolicyV1
from sports_edge_tennis.validation.agent2_research_availability import (
    DEFAULT_SPARSE_MIN_MATCHES, DEFAULT_SPARSE_MIN_RETURN_POINTS,
    DEFAULT_SPARSE_MIN_SERVICE_POINTS, VERSION as A2_RESEARCH_VERSION,
    predict_combined_research_fallback, predict_sparse_history_fallback,
    predict_unknown_surface_overall_fallback,
)
from sports_edge_tennis.validation.manager_research_candidate import (
    FROZEN_CONFIG as MANAGER_CANDIDATE, select_candidate,
)

SCHEMA = "DEC22_A2_RESEARCH_AVAILABILITY_EXPERIMENT_V1"
SPARSE_GRID = (
    (1, 20, 20), (1, 50, 50), (1, 100, 100),
    (2, 50, 50), (2, 100, 100), (3, 100, 100),
)


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires a loopback snapshot database, got host={host!r}")


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _quant_conf(p1: Decimal, side: int) -> Decimal:
    return p1 if side == 1 else Decimal(1) - p1


def _prob_metrics(rows: list[dict], p1_key: str) -> dict[str, Any]:
    issued = [row for row in rows if row.get(p1_key) is not None]
    graded = [row for row in issued if row["winner"] in (1, 2)]
    if not graded:
        return {"eligible": len(rows), "issued": len(issued), "abstained": len(rows) - len(issued),
                "graded": 0, "correct": 0, "accuracy": None, "brier": None, "log_loss": None,
                "calibration": []}
    correct = 0
    brier = log_loss = 0.0
    for row in graded:
        p = float(row[p1_key])
        y = 1 if row["winner"] == 1 else 0
        if (p > 0.5) == bool(y):
            correct += 1
        brier += (p - y) ** 2
        safe = min(max(p, 1e-15), 1 - 1e-15)
        log_loss -= y * math.log(safe) + (1 - y) * math.log1p(-safe)
    bins = []
    for low, high in ((0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)):
        members = []
        for row in graded:
            p = float(row[p1_key])
            conf = max(p, 1 - p)
            if low <= conf < high:
                side = 1 if p > 0.5 else 2
                members.append((conf, int(side == row["winner"])))
        if members:
            mean_conf = sum(c for c, _ in members) / len(members)
            rate = sum(w for _, w in members) / len(members)
            bins.append({"bin": f"{low}-{high}", "n": len(members),
                         "mean_confidence": round(mean_conf, 6),
                         "observed_win_rate": round(rate, 6),
                         "gap": round(mean_conf - rate, 6)})
    return {
        "eligible": len(rows), "issued": len(issued), "abstained": len(rows) - len(issued),
        "graded": len(graded), "correct": correct, "incorrect": len(graded) - correct,
        "accuracy": correct / len(graded), "brier": brier / len(graded),
        "log_loss": log_loss / len(graded), "calibration": bins,
    }


def _load_p06(p06_dir: Path) -> tuple[dict, dict, dict]:
    return (load_bound(p06_dir / "roster.jsonl"),
            load_bound(p06_dir / "issues.jsonl"),
            load_bound(p06_dir / "grades.jsonl"))


def _manager_policy_v1() -> ManagerPolicyV1:
    return ManagerPolicyV1(
        manager_policy_version_id=1, policy_key="tennis_manager_consensus",
        policy_version="v1",
        three_agent_max_probability_spread=Decimal("0.080000"),
        agent3_abstention_max_probability_spread=Decimal("0.060000"),
        min_active_agent_probability=Decimal("0.500000"),
        allow_agent3_abstention=True,
    )


class _FrozenVote:
    def __init__(self, agent_code: str, status: str, side: int | None,
                 confidence: Decimal | None):
        from sports_edge_tennis.agents.contracts import AGENT_PROBABILITY_REPRESENTATIONS
        self.agent_code = agent_code
        self.prediction_status = status
        self.selection_side = side
        self.win_probability = confidence
        self.probability_representation = (
            AGENT_PROBABILITY_REPRESENTATIONS[agent_code]
            if status == "PREDICTED" and confidence is not None else None)


def _manager_result(a1_p1: Decimal | None, a1_side: int | None,
                    a2_p1: Decimal | None, a2_side: int | None,
                    fixture_id: int, run_id: int, as_of: datetime) -> dict[str, Any]:
    policy = _manager_policy_v1()
    def frozen(agent: str, p1: Decimal | None, side: int | None):
        if p1 is None or side is None:
            return _FrozenVote(agent, "ABSTAINED", None, None)
        confidence = p1 if side == 1 else Decimal(1) - p1
        return _FrozenVote(agent, "PREDICTED", side, confidence)
    votes = (
        frozen(A1, a1_p1, a1_side),
        frozen(A2, a2_p1, a2_side),
        _FrozenVote(A3, "ABSTAINED", None, None),
    )
    result = evaluate_consensus(votes, match_id=fixture_id, prediction_run_id=run_id,
                                policy=policy, as_of=as_of)
    side = result.selected_side if result.manager_status == "CONSENSUS" else None
    p1 = None
    if side in (1, 2) and result.consensus_probability is not None:
        confidence = result.consensus_probability
        p1 = confidence if side == 1 else Decimal(1) - confidence
    return {
        "status": result.manager_status, "reason": result.reason_code,
        "side": side, "p1": p1,
    }


def _reconstruct_requests(conn: psycopg.Connection, issues: dict[int, dict]):
    conn.execute("SET default_transaction_read_only=on")
    max_cutoff = max(_parse_time(issue["as_of"]) for issue in issues.values())
    observations = a2h.load_agent2_history(conn, cutoff=max_cutoff)
    fids = list(issues)
    cutoffs = [_parse_time(issues[fid]["as_of"]) for fid in fids]
    meta_rows = conn.execute("""
        WITH q(fid, cutoff) AS (
            SELECT * FROM unnest(%s::bigint[], %s::timestamptz[])
        )
        SELECT q.fid, mv.match_version_id, mv.match_start_at, mv.surface::text,
               te.surface::text, mv.tour_scope::text, mv.competition_tier::text,
               mv.round_code, mv.best_of_sets, mv.qualifying_flag,
               mv.player_1_id, mv.player_2_id, t.tournament_id, t.canonical_name,
               te.season_year, mv.source_observed_at, mv.as_of
        FROM q
        JOIN matches m ON m.match_id = q.fid
        JOIN tournament_editions te ON te.tournament_edition_id = m.tournament_edition_id
        JOIN tournaments t ON t.tournament_id = te.tournament_id
        JOIN LATERAL (
            SELECT * FROM match_versions mv
            WHERE mv.match_id = q.fid AND mv.as_of <= q.cutoff
              AND mv.source_observed_at <= q.cutoff AND mv.ingested_at <= q.cutoff
            ORDER BY mv.as_of DESC, mv.source_observed_at DESC, mv.match_version_id DESC
            LIMIT 1
        ) mv ON TRUE
        ORDER BY q.cutoff, q.fid
    """, (fids, cutoffs)).fetchall()
    meta = {row[0]: row for row in meta_rows}
    by_cutoff: dict[datetime, set[int]] = {}
    for row in meta_rows:
        by_cutoff.setdefault(_parse_time(issues[row[0]]["as_of"]), set()).update((row[10], row[11]))
    mappings = {cutoff: resolve_model_player_ids(conn, player_ids=ids, as_of=cutoff)
                for cutoff, ids in by_cutoff.items()}

    def obs_available(observation) -> datetime:
        times = [_utc(observation.result_source_observed_at),
                 _utc(observation.result_as_of),
                 _utc(observation.version_source_observed_at),
                 _utc(observation.version_as_of)]
        for stat in observation.stat_rows:
            times.extend([_utc(stat.source_observed_at), _utc(stat.as_of)])
        return max(times)

    observations_sorted = sorted(observations, key=lambda o: (obs_available(o), o.match_id))
    players: dict[int, a2h._MutablePlayerAccumulator] = {}
    population = a2h._MutablePopulationAccumulator()
    index = 0
    requests = {}
    surfaces = {}
    mapped_players = {}
    targets = sorted(meta.values(), key=lambda r: (_parse_time(issues[r[0]]["as_of"]), r[0]))
    for row in targets:
        fid = row[0]
        cutoff = _parse_time(issues[fid]["as_of"])
        while index < len(observations_sorted) and obs_available(observations_sorted[index]) < cutoff:
            a2h.apply_historical_match_in_place(players, population, observations_sorted[index])
            index += 1
        (_, mv_id, start, surface_mv, surface_te, tour, tier, round_code,
         best_of, qualifying, raw_p1, raw_p2, tournament_id, tournament_name,
         season, version_observed, version_as_of) = row
        surface = surface_mv or surface_te
        mapping = mappings[cutoff]
        p1 = mapping.get(raw_p1, raw_p1)
        p2 = mapping.get(raw_p2, raw_p2)
        mapped_players[fid] = (p1, p2)
        surfaces[fid] = {"match_version": surface_mv, "tournament_snapshot": surface_te,
                         "research_surface_used": surface}
        target = a2h.Agent2HistoricalMatch(
            match_id=fid, player_1_id=p1, player_2_id=p2, match_start_at=start,
            surface=surface, tour_scope=tour, competition_tier=tier, round_code=round_code,
            best_of_sets=best_of, qualifying_flag=qualifying, tournament_id=tournament_id,
            canonical_tournament_name=tournament_name,
            normalized_tournament_alias=a2h.normalize_tournament_alias(tournament_name),
            season_year=season, outcome_status="SCHEDULED", winner_side=None,
            result_source_observed_at=cutoff, result_as_of=cutoff,
            version_source_observed_at=version_observed, version_as_of=version_as_of,
            stat_rows=())
        snap_players = {}
        for pid in (p1, p2):
            acc = players.get(pid)
            if acc is not None:
                snap_players[pid] = a2h.PlayerHistorySnapshot(
                    player_id=acc.player_id, prior_usable_matches=acc.prior_usable_matches,
                    overall_serve_points_won=acc.overall_serve_points_won,
                    overall_serve_points_played=acc.overall_serve_points_played,
                    overall_return_points_won=acc.overall_return_points_won,
                    overall_return_points_played=acc.overall_return_points_played,
                    surface_points={
                        s: a2h.SurfacePointSnapshot(
                            serve_points_won=v.serve_points_won,
                            serve_points_played=v.serve_points_played,
                            return_points_won=v.return_points_won,
                            return_points_played=v.return_points_played)
                        for s, v in acc.surface_points.items()})
        snapshot = a2h.Agent2HistorySnapshot(
            players=snap_players, population=a2h._snapshot_population(population))
        request = a2h.build_prediction_request_from_snapshot(
            target, snapshot, prediction_as_of=cutoff)
        requests[fid] = request
    return requests, surfaces, mapped_players, len(observations), len(meta_rows)


def analyze(conn: psycopg.Connection, p06_dir: Path) -> dict[str, Any]:
    roster, issues, grades = _load_p06(p06_dir)
    requests, surfaces, mapped_players, observation_count, meta_count = _reconstruct_requests(
        conn, issues)
    rows = []
    for fid, fixture in sorted(roster.items()):
        issue, grade = issues[fid], grades.get(fid)
        lock, asof, start = ts(issue["locked_at"]), ts(issue["as_of"]), ts(fixture["scheduled_start"])
        eligible = lock <= start - timedelta(minutes=30)
        winner = present_grade(grade, lock) if eligible else None
        votes = {agent: vote(agent, body) for agent, body in issue["votes"].items()}
        orig_a1 = p_one(votes[A1])
        orig_a2 = p_one(votes[A2])
        orig_a1_side = votes[A1].selection_side if votes[A1].prediction_status == "PREDICTED" else None
        orig_a2_side = votes[A2].selection_side if votes[A2].prediction_status == "PREDICTED" else None
        manager = stored_pick(issue["stored_manager"])
        rows.append({
            "fixture_id": fid, "tour": fixture["tour"], "eligible": eligible,
            "period": "earlier" if lock < SPLIT else "later", "lock": lock,
            "winner": winner, "run_id": issue["run_id"], "as_of": asof,
            "orig_a1": orig_a1, "orig_a1_side": orig_a1_side,
            "orig_a2": orig_a2, "orig_a2_side": orig_a2_side,
            "orig_a2_status": votes[A2].prediction_status,
            "orig_a2_reason": issue["votes"][A2].get("reason"),
            "manager_side": manager.side if manager else None,
            "manager_status": issue["stored_manager"]["status"],
            "manager_reason": issue["stored_manager"]["reason"],
        })
    # Standard reconstruction comparison (explicitly retrospective).
    standard = {}
    for row in rows:
        request = requests[row["fixture_id"]]
        result = a2.predict(request)
        standard[row["fixture_id"]] = {
            "status": result.prediction_status,
            "side": result.selection_side,
            "p1": result.player_1_probability,
            "win_probability": result.win_probability,
            "reason": (getattr(result.diagnostics.abstain_reason, "value", result.diagnostics.abstain_reason)
                       if result.diagnostics.abstain_reason else None),
        }
    status_mismatch = Counter()
    exact_matches = 0
    predicted_comparable = 0
    abs_diffs = []
    for row in rows:
        fid = row["fixture_id"]
        recon = standard[fid]
        if row["orig_a2_status"] != recon["status"] or (
                row["orig_a2_status"] == "ABSTAINED" and row["orig_a2_reason"] != recon["reason"]):
            status_mismatch[(row["orig_a2_status"], row["orig_a2_reason"],
                             recon["status"], recon["reason"])] += 1
        elif row["orig_a2_status"] == "PREDICTED":
            predicted_comparable += 1
            original_conf = _quant_conf(row["orig_a2"], row["orig_a2_side"])
            diff = abs(float(original_conf) - float(recon["win_probability"]))
            abs_diffs.append(diff)
            if diff <= 1e-6:
                exact_matches += 1
    # Evaluate research variants. Original P06 A2 is the before arm.
    sparse_results: dict[tuple[int, int, int], dict[int, dict]] = {}
    for min_matches, min_service, min_return in SPARSE_GRID:
        sparse_results[(min_matches, min_service, min_return)] = {
            fid: predict_sparse_history_fallback(
                requests[fid], min_matches=min_matches,
                min_service_points=min_service, min_return_points=min_return,
                allow_unknown_surface=False).__dict__
            for fid in requests
        }
    surface_fallback = {
        fid: predict_unknown_surface_overall_fallback(requests[fid]).__dict__
        for fid in requests
    }
    combined = {
        fid: predict_combined_research_fallback(
            requests[fid], min_matches=DEFAULT_SPARSE_MIN_MATCHES,
            min_service_points=DEFAULT_SPARSE_MIN_SERVICE_POINTS,
            min_return_points=DEFAULT_SPARSE_MIN_RETURN_POINTS).__dict__
        for fid in requests
    }
    def apply_variant(variant_results: dict[int, dict], *, only_original_abstain=True) -> list[dict]:
        augmented = []
        for row in rows:
            fid = row["fixture_id"]
            result = variant_results[fid]
            use_research = (result["status"] == "PREDICTED" and
                            (not only_original_abstain or row["orig_a2_status"] == "ABSTAINED"))
            if use_research:
                p1 = result["player_1_probability"]
                side = result["selection_side"]
                augmented.append({
                    **row,
                    "a2_variant_p1": p1,
                    "a2_variant_side": side,
                    "a2_source": "RESEARCH_FALLBACK",
                    "a2_method": result["method"],
                })
            else:
                augmented.append({
                    **row,
                    "a2_variant_p1": row["orig_a2"],
                    "a2_variant_side": row["orig_a2_side"],
                    "a2_source": "ORIGINAL_P06",
                    "a2_method": "ORIGINAL_P06",
                })
        return augmented
    def variant_report(variant_results: dict[int, dict], label: str) -> dict[str, Any]:
        augmented = apply_variant(variant_results)
        eligible = [row for row in augmented if row["eligible"]]
        completed = [row for row in eligible if row["winner"] in (1, 2)]
        recovered = [row for row in eligible if row["a2_source"] == "RESEARCH_FALLBACK"]
        recovered_completed = [row for row in recovered if row["winner"] in (1, 2)]
        correct = sum(1 for row in recovered_completed
                      if (1 if row["a2_variant_p1"] > Decimal("0.5") else 2) == row["winner"])
        brier = log = 0.0
        for row in recovered_completed:
            p = float(row["a2_variant_p1"]); y = 1 if row["winner"] == 1 else 0
            brier += (p - y) ** 2
            safe = min(max(p, 1e-15), 1 - 1e-15)
            log -= y * math.log(safe) + (1 - y) * math.log1p(-safe)
        a1_correct = sum(1 for row in recovered_completed
                         if row["orig_a1_side"] == row["winner"])
        # Manager v1 impact using original A1 + improved A2 + A3 abstained.
        manager_changed = 0
        added_selections = []
        manager_rows = []
        for row in eligible:
            original_manager_side = row["manager_side"]
            new_decision = _manager_result(
                row["orig_a1"], row["orig_a1_side"],
                row["a2_variant_p1"], row["a2_variant_side"],
                row["fixture_id"], row["run_id"], row["as_of"])
            new_side = new_decision["side"]
            changed = (new_decision["status"], new_decision["reason"], new_side) != (
                row["manager_status"], row["manager_reason"], original_manager_side)
            if changed:
                manager_changed += 1
            if new_side is not None and original_manager_side is None:
                added_selections.append((row, new_decision))
            manager_rows.append({**row, "new_manager": new_decision})
        added_completed = [row for row, decision in added_selections if row["winner"] in (1, 2)]
        added_correct = sum(1 for row, decision in added_selections
                            if row["winner"] in (1, 2) and decision["side"] == row["winner"])
        # Manager research candidate with and without A2 research fallback.
        candidate_before = [row for row in eligible if select_candidate({
            "p1_a1": row["orig_a1"], "p1_a2": row["orig_a2"]}) is not None]
        candidate_after_rows = []
        for row in eligible:
            sel = select_candidate({
                "p1_a1": row["orig_a1"], "p1_a2": row["a2_variant_p1"] if row["a2_source"] == "RESEARCH_FALLBACK" else row["orig_a2"]})
            if sel is not None:
                candidate_after_rows.append((row, sel))
        candidate_after_graded = [(r, s) for r, s in candidate_after_rows if r["winner"] in (1, 2)]
        candidate_after_correct = sum(1 for r, s in candidate_after_graded if s.side == r["winner"])
        candidate_before_graded = [r for r in candidate_before if r["winner"] in (1, 2)]
        candidate_before_correct = sum(
            1 for r in candidate_before_graded
            if select_candidate({"p1_a1": r["orig_a1"], "p1_a2": r["orig_a2"]}).side == r["winner"])
        return {
            "label": label,
            "a2_metrics_all_eligible": _prob_metrics(eligible, "a2_variant_p1"),
            "a2_metrics_earlier": _prob_metrics([r for r in eligible if r["period"] == "earlier"], "a2_variant_p1"),
            "a2_metrics_later": _prob_metrics([r for r in eligible if r["period"] == "later"], "a2_variant_p1"),
            "recovered_fixtures": len(recovered),
            "recovered_fixture_ids_sha256": hashlib.sha256(
                ",".join(map(str, sorted(row["fixture_id"] for row in recovered))).encode()).hexdigest(),
            "recovered_completed": len(recovered_completed),
            "recovered_correct": correct,
            "recovered_incorrect": len(recovered_completed) - correct,
            "recovered_accuracy": correct / len(recovered_completed) if recovered_completed else None,
            "recovered_brier": brier / len(recovered_completed) if recovered_completed else None,
            "recovered_log_loss": log / len(recovered_completed) if recovered_completed else None,
            "recovered_a1_correct": a1_correct,
            "recovered_a1_accuracy": a1_correct / len(recovered_completed) if recovered_completed else None,
            "remaining_a2_abstained": len(eligible) - sum(
                1 for row in eligible if row["a2_variant_p1"] is not None),
            "manager_changed_decisions": manager_changed,
            "manager_added_selections": len(added_selections),
            "manager_added_graded": len(added_completed),
            "manager_added_correct": added_correct,
            "manager_added_incorrect": len(added_completed) - added_correct,
            "manager_added_selection_ids_sha256": hashlib.sha256(
                ",".join(map(str, sorted(row["fixture_id"] for row, _ in added_selections))).encode()).hexdigest(),
            "manager_candidate_before": {
                "selected": len(candidate_before),
                "coverage": len(candidate_before) / len(eligible),
                "graded": len(candidate_before_graded),
                "correct": candidate_before_correct,
                "accuracy": candidate_before_correct / len(candidate_before_graded) if candidate_before_graded else None,
            },
            "manager_candidate_after": {
                "selected": len(candidate_after_rows),
                "coverage": len(candidate_after_rows) / len(eligible),
                "graded": len(candidate_after_graded),
                "correct": candidate_after_correct,
                "accuracy": candidate_after_correct / len(candidate_after_graded) if candidate_after_graded else None,
            },
            "price_qualified_incremental": None,
            "price_qualified_note": "No original-time executable P06 prices retained; conversion increment is unmeasurable, not zero.",
        }
    baseline_rows = [{**row, "a2_variant_p1": row["orig_a2"]} for row in rows]
    eligible_base = [r for r in baseline_rows if r["eligible"]]
    before_metrics = _prob_metrics(eligible_base, "a2_variant_p1")
    report = {
        "schema": SCHEMA,
        "research_module_version": A2_RESEARCH_VERSION,
        "classification": "RETROSPECTIVE_RESEARCH_RECONSTRUCTION_NOT_ORIGINAL_ISSUED",
        "source_hashes": EXPECTED,
        "snapshot": {
            "observation_count_loaded": observation_count,
            "target_metadata_rows": meta_count,
            "reconstruction_mismatch_vs_original_p06": {
                f"{a}|{b}|{c}|{d}": count for (a, b, c, d), count in sorted(
                    status_mismatch.items(), key=lambda item: str(item[0]))
            },
            "predicted_comparable": predicted_comparable,
            "exact_confidence_matches_within_1e-6": exact_matches,
            "median_abs_confidence_difference": (
                sorted(abs_diffs)[len(abs_diffs) // 2] if abs_diffs else None),
            "max_abs_confidence_difference": max(abs_diffs) if abs_diffs else None,
            "original_p06_a2_status_counts": dict(sorted(Counter(
                row["orig_a2_status"] for row in rows).items())),
            "reconstruction_status_counts": dict(sorted(Counter(
                standard[fid]["status"] for fid in standard).items())),
            "note": ("Retrospective reconstruction from retained snapshot history; "
                     "not original production request bytes. All research variant results "
                     "use this reconstruction only for previously abstaining fixtures."),
        },
        "baseline_original_p06_a2": before_metrics,
        "variants": {
            "unknown_surface_overall_fallback": variant_report(
                surface_fallback, "UNKNOWN_SURFACE_OVERALL_FALLBACK"),
            "combined_surface_and_sparse_fallback": variant_report(
                combined, "UNKNOWN_SURFACE_PLUS_SPARSE_HISTORY_HIERARCHICAL"),
            **{f"sparse_m{m}_s{s}_r{r}": variant_report(
                sparse_results[(m, s, r)], f"SPARSE_M{m}_S{s}_R{r}")
               for (m, s, r) in SPARSE_GRID},
        },
        "sparse_grid_frozen_recommendation": {
            "min_matches": DEFAULT_SPARSE_MIN_MATCHES,
            "min_service_points": DEFAULT_SPARSE_MIN_SERVICE_POINTS,
            "min_return_points": DEFAULT_SPARSE_MIN_RETURN_POINTS,
            "selection_reason": "Conservative predeclared sparse support gate; no retrospective threshold tuned on later block.",
        },
        "boundaries": {
            "production_agent2_changed": False,
            "no_threshold_relaxation_in_production": True,
            "no_provider_calls": True,
            "no_database_writes": True,
            "not_original_time_recovery_claim": True,
        },
    }
    report["checks"] = consistency_checks(report)
    return report


def consistency_checks(report: dict[str, Any]) -> list[str]:
    problems = []
    base = report["baseline_original_p06_a2"]
    for label, block in report["variants"].items():
        m = block["a2_metrics_all_eligible"]
        if m["issued"] < base["issued"]:
            problems.append(f"{label}: variant lost issued A2 predictions")
        if m["correct"] + m["incorrect"] != m["graded"]:
            problems.append(f"{label}: graded sum mismatch")
        if m["issued"] > m["eligible"]:
            problems.append(f"{label}: issued exceeds eligible")
        if block["recovered_completed"] != block["recovered_correct"] + block["recovered_incorrect"]:
            problems.append(f"{label}: recovered correct/incorrect sum mismatch")
        if block["remaining_a2_abstained"] < 0:
            problems.append(f"{label}: negative remaining abstentions")
    return problems


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 22 Agent 2 availability experiment",
        "",
        f"Version `{report['research_module_version']}`. Classification: "
        f"`{report['classification']}`. Production Agent 2 policy unchanged.",
        "",
        "## Reconstruction",
        "",
        f"{report['snapshot']}",
        "",
        "## Baseline original P06 Agent 2",
        "",
        f"{report['baseline_original_p06_a2']}",
        "",
        "## Research variants",
        "",
        "| Variant | A2 issued / accuracy | Recovered | Recovered correct / graded | Recovered acc | Remaining abstained | Manager added correct / graded | Candidate selected / acc before -> after |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for name, block in report["variants"].items():
        m = block["a2_metrics_all_eligible"]
        before = block["manager_candidate_before"]
        after = block["manager_candidate_after"]
        lines.append(
            f"| {name} | {m['issued']} / {m['accuracy']} | {block['recovered_fixtures']} | "
            f"{block['recovered_correct']} / {block['recovered_completed']} | "
            f"{block['recovered_accuracy']} | {block['remaining_a2_abstained']} | "
            f"{block['manager_added_correct']} / {block['manager_added_graded']} | "
            f"{before['selected']} / {before['accuracy']} -> {after['selected']} / {after['accuracy']} |")
    lines += ["", "## Consistency checks", ""]
    lines.append("All consistency checks passed." if not report["checks"]
                 else "\n".join(f"- {p}" for p in report["checks"]))
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--p06-dir", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    _assert_loopback(args.dsn)
    with psycopg.connect(args.dsn) as conn:
        report = analyze(conn, args.p06_dir)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(report, indent=2, sort_keys=True, default=str, allow_nan=False) + "\n",
                             encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    if args.check and report["checks"]:
        print(json.dumps(report["checks"], indent=2))
        return 2
    print(json.dumps({
        "baseline": report["baseline_original_p06_a2"],
        "variant_summary": {
            name: {k: block[k] for k in (
                "recovered_fixtures", "recovered_correct", "recovered_completed",
                "recovered_accuracy", "remaining_a2_abstained",
                "manager_added_selections", "manager_added_correct")}
            for name, block in report["variants"].items()
        },
        "problems": report["checks"],
    }, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
