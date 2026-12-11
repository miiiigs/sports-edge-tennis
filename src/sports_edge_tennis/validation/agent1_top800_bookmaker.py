"""Commercial interpretation of the Agent 1 top-800 populations.

Read-only. Produces the exact population definitions and the measured bookmaker
coverage for each, without extrapolating a small priced subset to the whole
population.

Populations
-----------
* ``top800_by_confidence``: the 800 highest-confidence first-issue Agent 1
  predictions in the frozen research window, overall and by tour.
* ``latest800_settled``: the most recent 800 settled first-issue Agent 1
  predictions by scheduled start, overall and by tour.

Bookmaker rules
---------------
Only a two-sided MATCH_WINNER quote observed, timestamped and ingested at or
before the original prediction lock, within a six-hour freshness window, with a
five-minute side span, the same data source and a sane de-vig total is counted
as original-time coverage. Everything else is reported as late, backfilled or
unmatched; it is never promoted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg

VERSION = "AGENT1_TOP800_BOOKMAKER_V2"
WINDOW_START = datetime(2026, 9, 10, tzinfo=UTC)
WINDOW_END = datetime(2026, 11, 21, tzinfo=UTC)
FRESHNESS = timedelta(hours=6)
SPAN = timedelta(minutes=5)
TOP_N = 800


def _utc(value: datetime, name: str) -> datetime:
    if value is None or value.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(UTC)


def load_predictions(conn: psycopg.Connection, *, as_of: datetime) -> list[dict]:
    rows = conn.execute(
        """
        WITH first_run AS (
            SELECT DISTINCT ON (t.match_id)
                   t.match_id, pr.prediction_run_id,
                   pr.prediction_finalized_at
            FROM prediction_run_targets t
            JOIN prediction_runs pr USING (prediction_run_id)
            WHERE pr.run_status = 'COMPLETED'
              AND pr.prediction_finalized_at IS NOT NULL
              AND pr.experiment_id IS NULL
              AND pr.prediction_contract_version = 'predictive_agent_result_v1'
            ORDER BY t.match_id, pr.prediction_finalized_at, pr.prediction_run_id
        )
        SELECT p.match_id, p.prediction_run_id, p.selection_side,
               p.win_probability, p.as_of, p.prediction_locked_at,
               v.match_start_at, v.tour_scope::text, v.surface::text,
               v.qualifying_flag,
               r.outcome_status::text, r.winner_side, r.known_at
        FROM first_run f
        JOIN predictions p
          ON p.prediction_run_id = f.prediction_run_id
         AND p.match_id = f.match_id
         AND p.agent_code = 'AGENT_1_SURFACE_ELO'
         AND p.prediction_status = 'PREDICTED'
         AND p.selection_side IN (1, 2)
         AND p.win_probability IS NOT NULL
        JOIN LATERAL (
            SELECT match_start_at, tour_scope, surface, qualifying_flag
            FROM match_versions mv
            WHERE mv.match_id = p.match_id
              AND mv.as_of <= p.as_of
              AND mv.source_observed_at <= p.as_of
              AND mv.ingested_at <= p.as_of
            ORDER BY mv.as_of DESC, mv.source_observed_at DESC,
                     mv.match_version_id DESC LIMIT 1
        ) v ON TRUE
        LEFT JOIN LATERAL (
            SELECT outcome_status, winner_side,
                   GREATEST(as_of, source_observed_at, ingested_at) AS known_at
            FROM match_result_observations ro
            WHERE ro.match_id = p.match_id
              AND ro.as_of <= %(as_of)s
              AND ro.source_observed_at <= %(as_of)s
              AND ro.ingested_at <= %(as_of)s
            ORDER BY ro.as_of DESC, ro.source_observed_at DESC,
                     ro.match_result_observation_id DESC LIMIT 1
        ) r ON TRUE
        WHERE p.as_of <= %(as_of)s
          AND v.match_start_at >= %(start)s
          AND v.match_start_at < %(as_of)s
          AND v.tour_scope IN ('ATP_MAIN','CHALLENGER')
        ORDER BY v.match_start_at DESC, p.match_id
        """,
        {"as_of": _utc(as_of, "as_of"), "start": WINDOW_START},
    ).fetchall()
    out = []
    for row in rows:
        side = int(row[2])
        confidence = float(row[3])
        if not (.5 <= confidence < 1):
            continue
        p1 = confidence if side == 1 else 1 - confidence
        winner = int(row[11]) if row[11] in (1, 2) else None
        settled = (
            row[10] == "COMPLETED" and winner in (1, 2)
            and row[12] is not None and _utc(row[12], "known_at") <= _utc(as_of, "as_of"))
        out.append({
            "match_id": int(row[0]), "run_id": int(row[1]),
            "selected_side": side, "confidence": confidence, "p1": p1,
            "as_of": _utc(row[4], "as_of"),
            "locked_at": _utc(row[5], "locked_at") if row[5] else None,
            "start_at": _utc(row[6], "start_at"),
            "tour": row[7], "surface": row[8] or "UNKNOWN",
            "qualifying": bool(row[9]),
            "winner": winner, "settled": settled,
            "known_at": _utc(row[12], "known_at") if row[12] else None,
        })
    return out


def load_quotes(conn: psycopg.Connection, match_ids: list[int]) -> dict[int, list[dict]]:
    if not match_ids:
        return {}
    rows = conn.execute(
        """
        SELECT o.match_id, o.source_system::text, o.bookmaker_code,
               o.selection_type::text, o.decimal_price::float8,
               o.market_status::text, o.source_observed_at, o.as_of,
               o.ingested_at, lock.locked_at, o.created_at,
               o.raw_odds_observation_id, o.source_snapshot_id,
               raw.received_at, raw.created_at
        FROM odds_snapshots o
        LEFT JOIN raw_odds_observations raw
          ON raw.raw_odds_observation_id = o.raw_odds_observation_id
         AND raw.match_id = o.match_id
        JOIN LATERAL (
            SELECT p.prediction_locked_at AS locked_at
            FROM predictions p
            JOIN prediction_runs pr USING (prediction_run_id)
            JOIN prediction_run_targets t ON t.prediction_run_id=pr.prediction_run_id
                                         AND t.match_id=p.match_id
            WHERE p.match_id = o.match_id
              AND p.agent_code = 'AGENT_1_SURFACE_ELO'
              AND p.prediction_status = 'PREDICTED'
              AND pr.run_status='COMPLETED'
              AND pr.prediction_finalized_at IS NOT NULL
              AND pr.experiment_id IS NULL
              AND pr.prediction_contract_version='predictive_agent_result_v1'
              AND NOT EXISTS (
                  SELECT 1 FROM prediction_run_targets et
                  JOIN prediction_runs ep USING(prediction_run_id)
                  WHERE et.match_id=p.match_id AND ep.run_status='COMPLETED'
                    AND ep.prediction_finalized_at IS NOT NULL
                    AND ep.experiment_id IS NULL
                    AND ep.prediction_contract_version='predictive_agent_result_v1'
                    AND (ep.prediction_finalized_at,ep.prediction_run_id)
                        < (pr.prediction_finalized_at,pr.prediction_run_id))
            ORDER BY p.prediction_id LIMIT 1
        ) lock ON TRUE
        WHERE o.match_id = ANY(%s)
          AND o.market_type = 'MATCH_WINNER'
          AND o.selection_type IN ('PLAYER_1','PLAYER_2')
        ORDER BY o.match_id, o.bookmaker_code, o.selection_type,
                 o.source_observed_at DESC, o.odds_snapshot_id DESC
        """,
        (match_ids,),
    ).fetchall()
    by_match: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        by_match[int(row[0])].append({
            "source": row[1], "bookmaker": row[2], "side": row[3],
            "price": row[4], "status": row[5], "observed": row[6],
            "as_of": row[7], "ingested": row[8], "locked_at": row[9],
            "created": row[10], "receipt_id": row[11], "snapshot_group": row[12],
            "received": row[13], "raw_created": row[14],
        })
    return by_match


def _quote_state(quote: dict) -> str:
    lock = quote["locked_at"]
    if lock is None:
        return "UNMATCHED"
    observed, as_of, ingested = quote["observed"], quote["as_of"], quote["ingested"]
    clocks = [observed, as_of, ingested] + [quote.get(k) for k in ("created","received","raw_created")]
    if any(v is None for v in clocks):
        return "UNMATCHED"
    if max(clocks) <= lock:
        if observed >= lock - FRESHNESS:
            return "PREISSUE"
        return "STALE"
    if observed < lock - FRESHNESS:
        return "BACKFILLED"
    return "LATE"


def _latest_stored_pairs(quotes, *, cutoff, freshness=None):
    """Conservative stored-state screen; never supplier/commit-time proof.

    Choose the latest visible book state before inspecting OPEN. Both sides
    must share one non-null linked receipt and snapshot group. Conflicting
    latest records, incomplete replies and unlinked legacy rows fail closed.
    A later visible withdrawal cannot be bypassed by choosing an older OPEN.
    """
    if cutoff is None:
        return []
    books = defaultdict(list)
    for q in quotes:
        clocks = [q.get(k) for k in ("observed", "as_of", "ingested", "created")]
        if any(v is None for v in clocks) or max(clocks) > cutoff:
            continue
        books[(q["source"], q["bookmaker"])].append(q)
    candidates = []
    for (source, book), rows in books.items():
        # A newly stored state with older source ordering cannot prove reopening.
        # Require a single group to be latest in both recorded and source time.
        source_key = lambda q: (q["observed"], q["as_of"])
        storage_key = lambda q: max(q["ingested"], q["created"])
        latest = [q for q in rows if source_key(q) == max(map(source_key, rows))]
        groups = {(q.get("receipt_id"), q.get("snapshot_group")) for q in latest}
        if len(groups) != 1 or any(v is None or v == "" for v in next(iter(groups))):
            continue
        group = next(iter(groups))
        same_group = [q for q in rows if (q.get("receipt_id"), q.get("snapshot_group")) == group]
        if len(same_group) != 2 or {q["side"] for q in same_group} != {"PLAYER_1","PLAYER_2"}:
            continue
        # Review the complete represented receipt sequence, not only the
        # latest group against the rest. A later coherent OPEN must not erase
        # an earlier unresolved tie or contradictory order. Group clocks
        # are intervals because the normalized sides may have separate
        # storage times. This is still not actual transaction visibility.
        history = defaultdict(list)
        for q in rows:
            history[(q.get("receipt_id"), q.get("snapshot_group"))].append(q)
        if any(any(v is None or v == "" for v in key) for key in history):
            continue
        intervals = []
        for key, entries in history.items():
            receipts = {q.get("received") for q in entries}
            if len(receipts) != 1 or None in receipts or any(
                q.get("raw_created") is None for q in entries
            ):
                break
            received = next(iter(receipts))
            if received >= cutoff or any(
                q["observed"] > received or q["raw_created"] < received
                or q["raw_created"] >= cutoff or storage_key(q) >= cutoff
                for q in entries
            ):
                break
            intervals.append((received, min(q["observed"] for q in entries),
                              max(q["observed"] for q in entries),
                              min(map(storage_key, entries)), max(map(storage_key, entries)), key))
        if len(intervals) != len(history):
            continue
        intervals.sort(key=lambda interval: interval[0])
        if intervals[-1][-1] != group or any(
            left[0] >= right[0] or left[2] >= right[1] or left[4] >= right[3]
            for left, right in zip(intervals, intervals[1:])
        ):
            continue
        q1, q2 = sorted(same_group, key=lambda q: q["side"])
        if any(q["status"] != "OPEN" or q.get("received") is None
               or q.get("raw_created") is None
               or max(q["received"], q["raw_created"]) > cutoff for q in same_group):
            continue
        if freshness is not None and min(q1["observed"],q2["observed"]) < cutoff-freshness:
            continue
        if abs(q1["observed"]-q2["observed"]) > SPAN:
            continue
        if not (1 < q1["price"] < 100 and 1 < q2["price"] < 100):
            continue
        total = 1/q1["price"] + 1/q2["price"]
        if not .95 <= total <= 1.25:
            continue
        candidates.append({
            "source":source,"bookmaker":book,"p1":(1/q1["price"])/total,
            "prices":(q1["price"],q2["price"]),
            "observed":min(q1["observed"],q2["observed"]),
            "receipt_id":group[0],"snapshot_group":group[1],
            "classification":sorted({_quote_state(q1),_quote_state(q2)}),
            "availability_verified":False,
        })
    return candidates


def _latest_candidate(candidates):
    # Deterministic newest coherent stored candidate, not the oldest book.
    return max(candidates, key=lambda q:(q["observed"],q["source"],q["bookmaker"])) if candidates else None


def _preissue_pair(quotes: list[dict]) -> dict | None:
    locks = {q["locked_at"] for q in quotes}
    if len(locks) != 1:
        return None
    return _latest_candidate(_latest_stored_pairs(quotes,cutoff=next(iter(locks)),freshness=FRESHNESS))


def _retrospective_pair(row: dict, quotes: list[dict]) -> dict | None:
    # Still strictly diagnostic: latest represented state before scheduled
    # start, never a substitute for original-time evidence.
    cutoff = row["start_at"]-timedelta(microseconds=1)
    return _latest_candidate([q for q in _latest_stored_pairs(quotes,cutoff=cutoff)
        if set(q["classification"]) <= {"LATE","BACKFILLED","STALE"}])


def _fit_logistic(rows: list[tuple[list[float], int]]) -> dict:
    """Small in-sample logistic fit, used only for a market/model comparison."""
    if len(rows) < 10:
        return {"available": False, "n": len(rows)}
    k = len(rows[0][0]) + 1
    beta = [0.0] * k
    for _ in range(80):
        grad = [0.0] * k
        hess = [[0.0] * k for _ in range(k)]
        for features, y in rows:
            x = [1.0] + features
            z = sum(b * v for b, v in zip(beta, x))
            q = 1 / (1 + math.exp(-max(-35.0, min(35.0, z))))
            w = max(q * (1 - q), 1e-12)
            for i in range(k):
                grad[i] += (y - q) * x[i]
                for j in range(k):
                    hess[i][j] += w * x[i] * x[j]
        # Gaussian elimination with a tiny ridge for numerical stability.
        matrix = [row[:] + [grad[i]] for i, row in enumerate(hess)]
        for i in range(k):
            matrix[i][i] += 1e-9
        for col in range(k):
            pivot = max(range(col, k), key=lambda r: abs(matrix[r][col]))
            matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
            if abs(matrix[col][col]) < 1e-12:
                return {"available": False, "n": len(rows), "reason": "singular"}
            for r in range(col + 1, k):
                factor = matrix[r][col] / matrix[col][col]
                for c in range(col, k + 1):
                    matrix[r][c] -= factor * matrix[col][c]
        solution = [0.0] * k
        for i in range(k - 1, -1, -1):
            solution[i] = (matrix[i][k] - sum(
                matrix[i][j] * solution[j] for j in range(i + 1, k)
            )) / matrix[i][i]
        step = max(abs(solution[i] - beta[i]) for i in range(k))
        beta = solution
        if step < 1e-9:
            break
    return {"available": True, "n": len(rows), "coefficients": beta}


def _market_vs_model(priced: list[tuple[dict, dict]]) -> dict:
    """In-sample test of whether A1 adds anything over the market probability."""
    if len(priced) < 20:
        return {"available": False, "n": len(priced)}
    rows = []
    for row, cov in priced:
        market = cov["p1"]
        model = row["p1"]
        rows.append(([math.log(min(max(market, 1e-6), 1 - 1e-6)
                               / (1 - min(max(market, 1e-6), 1 - 1e-6)))],
                     int(row["winner"] == 1)))
    market_fit = _fit_logistic(rows)
    combined_rows = []
    for row, cov in priced:
        market = min(max(cov["p1"], 1e-6), 1 - 1e-6)
        model = min(max(row["p1"], 1e-6), 1 - 1e-6)
        combined_rows.append((
            [math.log(market / (1 - market)), math.log(model / (1 - model))],
            int(row["winner"] == 1)))
    combined_fit = _fit_logistic(combined_rows)
    return {
        "available": bool(market_fit.get("available") and combined_fit.get("available")),
        "n": len(priced),
        "market_only_coefficients": market_fit.get("coefficients"),
        "market_plus_model_coefficients": combined_fit.get("coefficients"),
        "model_increment_coefficient": (
            combined_fit.get("coefficients", [None, None, None])[2]
            if combined_fit.get("available") else None),
        "interpretation": (
            "Intercept, market logit, then model logit. A model coefficient "
            "near zero means Agent 1 adds little beyond the market probability. "
            "This is an in-sample diagnostic, not a forward test."),
    }


def coverage(row: dict, quotes: list[dict]) -> dict:
    states = Counter(_quote_state(q) for q in quotes)
    pair = _preissue_pair(quotes)
    return {
        "any_quote": bool(quotes),
        "preissue_two_sided": pair is not None,
        "pair": pair,
        "late_only": bool(quotes) and states.get("PREISSUE", 0) == 0
        and states.get("LATE", 0) > 0,
        "backfilled_only": bool(quotes) and states.get("PREISSUE", 0) == 0
        and states.get("LATE", 0) == 0 and states.get("BACKFILLED", 0) > 0,
        "stale_only": bool(quotes) and states.get("PREISSUE", 0) == 0
        and states.get("LATE", 0) == 0 and states.get("BACKFILLED", 0) == 0
        and states.get("STALE", 0) > 0,
        "unmatched": not quotes,
        "quotes_observed_before_issue": sum(
            1 for q in quotes if q["locked_at"] and q["observed"] <= q["locked_at"]),
        "quotes_received_before_issue": sum(
            1 for q in quotes if q["locked_at"] and q["ingested"] <= q["locked_at"]),
    }


def _brier(pairs):
    return sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else None


def _logloss(pairs):
    if not pairs:
        return None
    return -sum(y * math.log(max(p, 1e-12))
                + (1 - y) * math.log(max(1 - p, 1e-12))
                for p, y in pairs) / len(pairs)


def _ece(pairs: list[tuple[float, int]], bins: int = 10) -> float | None:
    if not pairs:
        return None
    grouped = [[] for _ in range(bins)]
    for p, y in pairs:
        grouped[min(bins - 1, max(0, int(p * bins)))].append((p, y))
    total = len(pairs)
    return sum(
        len(group) / total * abs(
            sum(p for p, _ in group) / len(group)
            - sum(y for _, y in group) / len(group))
        for group in grouped if group
    )


def summarize(name: str, definition: str, rows: list[dict],
              quotes: dict[int, list[dict]]) -> dict[str, Any]:
    settled = [r for r in rows if r["settled"]]
    model = [(r["p1"], int(r["winner"] == 1)) for r in settled]
    wins = sum(r["selected_side"] == r["winner"] for r in settled)
    model_expected = sum(r["confidence"] for r in settled)
    confidences = [r["confidence"] for r in settled]
    variance = sum(c * (1 - c) for c in confidences)
    coverage_rows = [(r, coverage(r, quotes.get(r["match_id"], [])))
                     for r in settled]
    priced = [(r, c) for r, c in coverage_rows if c["pair"] is not None]
    market_pairs = [(c["pair"]["p1"], int(r["winner"] == 1)) for r, c in priced]
    model_priced = [(r["p1"], int(r["winner"] == 1)) for r, _ in priced]
    market_expected = sum(
        c["pair"]["p1"] if r["selected_side"] == 1 else 1 - c["pair"]["p1"]
        for r, c in priced)
    prices = [p for _, c in priced for p in c["pair"]["prices"]]
    favourite_agreement = sum(
        (r["selected_side"] == (1 if c["pair"]["p1"] >= .5 else 2))
        for r, c in priced)
    retrospective = [
        (r, _retrospective_pair(r, quotes.get(r["match_id"], [])))
        for r in settled]
    retrospective = [(r, pair) for r, pair in retrospective if pair is not None]
    retro_market = [(c["p1"], int(r["winner"] == 1)) for r, c in retrospective]
    retro_model = [(r["p1"], int(r["winner"] == 1)) for r, _ in retrospective]
    retro_prices = [p for _, c in retrospective for p in c["prices"]]
    retro_favourite = sum(
        r["selected_side"] == (1 if c["p1"] >= .5 else 2)
        for r, c in retrospective)
    retro_states = Counter(
        state for _, c in retrospective for state in c["classification"])
    return {
        "population": name,
        "definition": definition,
        "n": len(rows),
        "settled": len(settled),
        "ids_sha256": hashlib.sha256(json.dumps(
            sorted(r["match_id"] for r in rows),
            separators=(",", ":")).encode()).hexdigest(),
        "actual_wins": wins,
        "actual_rate": wins / len(settled) if settled else None,
        "mean_predicted_confidence": (
            sum(r["confidence"] for r in settled) / len(settled)
            if settled else None),
        "model_expected_wins": model_expected,
        "model_residual": wins - model_expected,
        "model_expected_variance_independent": variance,
        "model_residual_z_independent": (
            (wins - model_expected) / math.sqrt(variance) if variance else None),
        "model_brier": _brier(model),
        "model_log_loss": _logloss(model),
        "bookmaker": {
            "priced": len(priced),
            "availability_verified": False,
            "coverage_basis": "STORED_STATE_CANDIDATES_ONLY",
            "coverage": len(priced) / len(settled) if settled else None,
            "actual_wins_on_priced": sum(
                r["selected_side"] == r["winner"] for r, _ in priced),
            "model_expected_wins_on_priced": sum(
                r["confidence"] for r, _ in priced),
            "market_expected_wins_on_priced": market_expected,
            "mean_market_probability_of_selected_side": (
                market_expected / len(priced) if priced else None),
            "de_vig": "proportional inverse-odds normalization per two-sided book",
            "model_brier_on_priced": _brier(model_priced),
            "market_brier_on_priced": _brier(market_pairs),
            "favourite_agreement": favourite_agreement,
            "favourite_agreement_rate": (
                favourite_agreement / len(priced) if priced else None),
            "by_bookmaker": dict(sorted(Counter(
                c["pair"]["bookmaker"] for _, c in priced).items())),
            "odds_distribution": {
                "count": len(prices),
                "min": min(prices) if prices else None,
                "median": (
                    sorted(prices)[len(prices) // 2] if prices else None),
                "max": max(prices) if prices else None,
                "favourite_price_median": (
                    sorted(max(c["pair"]["prices"]) for _, c in priced)[
                        len(priced) // 2] if priced else None),
                "underdog_price_median": (
                    sorted(min(c["pair"]["prices"]) for _, c in priced)[
                        len(priced) // 2] if priced else None),
            },
            "no_extrapolation": (
                "Bookmaker metrics use only the priced subset. They are not "
                "projected to the unpriced remainder."),
        },
        "retrospective_bookmaker": {
            "definition": (
                "Latest two-sided post-issue, pre-start quote per book, "
                "explicitly classified LATE/BACKFILLED/STALE. Never treated "
                "as original-time evidence."),
            "priced": len(retrospective),
            "coverage": len(retrospective) / len(settled) if settled else None,
            "state_counts": dict(sorted(retro_states.items())),
            "actual_wins_on_priced": sum(
                r["selected_side"] == r["winner"] for r, _ in retrospective),
            "model_brier": _brier(retro_model),
            "market_brier": _brier(retro_market),
            "model_log_loss": _logloss(retro_model),
            "market_log_loss": _logloss(retro_market),
            "model_ece": _ece(retro_model),
            "market_ece": _ece(retro_market),
            "favourite_agreement_rate": (
                retro_favourite / len(retrospective) if retrospective else None),
            "mean_market_probability_of_selected_side": (
                sum(c["p1"] if r["selected_side"] == 1 else 1 - c["p1"]
                    for r, c in retrospective) / len(retrospective)
                if retrospective else None),
            "odds_distribution": {
                "count": len(retro_prices),
                "mean": (sum(retro_prices) / len(retro_prices)
                         if retro_prices else None),
                "median": (sorted(retro_prices)[len(retro_prices) // 2]
                           if retro_prices else None),
                "min": min(retro_prices) if retro_prices else None,
                "max": max(retro_prices) if retro_prices else None,
            },
            "by_bookmaker": dict(sorted(Counter(
                c["bookmaker"] for _, c in retrospective).items())),
            "missing_coverage": len(settled) - len(retrospective),
        },
        "market_vs_model": _market_vs_model(retrospective),
        "coverage": {
            "any_quote": sum(c["any_quote"] for _, c in coverage_rows),
            "preissue_two_sided": len(priced),
            "late_only": sum(c["late_only"] for _, c in coverage_rows),
            "backfilled_only": sum(c["backfilled_only"] for _, c in coverage_rows),
            "stale_only": sum(c["stale_only"] for _, c in coverage_rows),
            "unmatched": sum(c["unmatched"] for _, c in coverage_rows),
            "quotes_observed_before_issue": sum(
                c["quotes_observed_before_issue"] for _, c in coverage_rows),
            "quotes_received_before_issue": sum(
                c["quotes_received_before_issue"] for _, c in coverage_rows),
        },
    }


def run(conn: psycopg.Connection, *, as_of: datetime) -> dict[str, Any]:
    rows = load_predictions(conn, as_of=as_of)
    quotes = load_quotes(conn, [r["match_id"] for r in rows])
    settled = [r for r in rows if r["settled"]]

    def top_by_confidence(tour: str | None) -> list[dict]:
        pool = settled if tour is None else [r for r in settled if r["tour"] == tour]
        return sorted(pool, key=lambda r: (-r["confidence"], r["match_id"]))[:TOP_N]

    def top_by_latest(tour: str | None) -> list[dict]:
        pool = settled if tour is None else [r for r in settled if r["tour"] == tour]
        return sorted(pool, key=lambda r: (-r["start_at"].timestamp(), r["match_id"]))[:TOP_N]
    report: dict[str, Any] = {
        "version": VERSION,
        "report_as_of_utc": _utc(as_of, "as_of").isoformat(),
        "window": [WINDOW_START.isoformat(), WINDOW_END.isoformat()],
        "top_n": TOP_N,
        "available_settled_first_issue_a1": len(settled),
        "populations": {},
        "limitations": [
            "V2 bookmaker counts are stored-state candidates only; original actual commit visibility, raw generation/order, event revision, authorization and availability remain unverified.",
            "Late and backfilled quotes are separated; original V1 report is retained.",
            "No market metric is extrapolated to unpriced selections.",
            "Agent 1 probabilities are the stored first-issue values, not a recalibration.",
            "The research window was previously inspected; this is descriptive.",
        ],
        "provider_calls": 0,
        "database_writes": False,
    }
    definitions = {
        "top800_by_confidence_all": (top_by_confidence(None), "highest stored A1 confidence, all tours"),
        "top800_by_confidence_atp": (
            top_by_confidence("ATP_MAIN"), "highest stored A1 confidence, ATP main"),
        "top800_by_confidence_challenger": (
            top_by_confidence("CHALLENGER"), "highest stored A1 confidence, Challenger"),
        "latest800_settled_all": (top_by_latest(None), "most recent scheduled start, all tours"),
        "latest800_settled_atp": (
            top_by_latest("ATP_MAIN"), "most recent scheduled start, ATP main"),
        "latest800_settled_challenger": (
            top_by_latest("CHALLENGER"), "most recent scheduled start, Challenger"),
    }
    for name, (population, definition) in definitions.items():
        report["populations"][name] = summarize(name, definition, population, quotes)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of-utc")
    parser.add_argument("--output")
    args = parser.parse_args()
    as_of = (datetime.fromisoformat(args.as_of_utc) if args.as_of_utc
             else datetime.now(UTC))
    dsn = os.environ.get("TENNIS_DATABASE_URL")
    if not dsn:
        parser.error("authorized TENNIS_DATABASE_URL required")
    with psycopg.connect(dsn, autocommit=True, connect_timeout=15,
                         options="-c default_transaction_read_only=on") as conn:
        report = run(conn, as_of=as_of)
    payload = json.dumps(report, sort_keys=True, default=str, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(payload + "\n")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
