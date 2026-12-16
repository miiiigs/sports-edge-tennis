"""Original 30-pilot and six-boundary evidence return.

Reads Brian's original ``Pilot30.csv``, ``BoundaryCases.csv`` and
``PilotClocks.csv``, binds each original fixture and prediction to the restored
production snapshot, and records what is actually known. Missing raw receipts,
original input membership and unavailable prices stay ``UNKNOWN``; nothing is
inferred or fabricated.

The 246 price rows, four Bangkok diagnostics, fixture 134063, run 2558, run 3240
and the 23-versus-35-slot reconciliation were already measured in the 13 December
acquisition acceptance. This script links that retained evidence rather than
re-querying it, and verifies the six boundary cases against the database.

Read-only, loopback only. No provider call, no write, no publication.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

INSPECTION = datetime(2026, 12, 13, tzinfo=UTC)
VERSION = "PILOT30_SIX_BOUNDARY_EVIDENCE_20261213_V1"
UNKNOWN = "UNKNOWN"


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires a loopback database, got host={host!r}")


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _bucket(seconds: float) -> str:
    if 0 < seconds <= 30:
        return "(0,30]"
    if 30 < seconds <= 60:
        return "(30,60]"
    if 60 < seconds <= 120:
        return "(60,120]"
    return "OUTSIDE"


def _agents(conn, run_id: int, match_id: int) -> dict[str, dict]:
    rows = conn.execute(
        """
        SELECT agent_code::text, prediction_status::text, selection_side,
               win_probability, abstain_reason_code
        FROM predictions
        WHERE prediction_run_id = %s AND match_id = %s
        """,
        (run_id, match_id),
    ).fetchall()
    return {
        r[0]: {
            "status": r[1],
            "side": r[2],
            "probability": None if r[3] is None else str(r[3]),
            "abstain_reason": r[4],
        }
        for r in rows
    }


def _manager(conn, run_id: int, match_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT manager_status::text, reason_code::text, selected_side,
               consensus_probability, manager_policy_version_id
        FROM manager_consensus_results
        WHERE prediction_run_id = %s AND match_id = %s
        """,
        (run_id, match_id),
    ).fetchone()
    if row is None:
        return None
    return {
        "status": row[0],
        "reason": row[1],
        "selected_side": row[2],
        "consensus_probability": None if row[3] is None else str(row[3]),
        "manager_policy_version_id": row[4],
    }


def _pit_start(conn, match_id: int, at: datetime) -> datetime | None:
    row = conn.execute(
        """
        SELECT match_start_at
        FROM match_versions
        WHERE match_id = %s AND as_of <= %s AND source_observed_at <= %s
        ORDER BY as_of DESC, match_version_id DESC
        LIMIT 1
        """,
        (match_id, at, at),
    ).fetchone()
    return None if row is None else row[0]


def _result(conn, match_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT outcome_status::text, winner_side, as_of, source_observed_at
        FROM match_result_observations
        WHERE match_id = %s AND as_of <= %s AND source_observed_at <= %s
        ORDER BY as_of DESC, source_observed_at DESC, match_result_observation_id DESC
        LIMIT 1
        """,
        (match_id, INSPECTION, INSPECTION),
    ).fetchone()
    if row is None:
        return None
    return {
        "outcome_status": row[0],
        "winner_side": row[1],
        "as_of": row[2].isoformat(),
        "source_observed_at": row[3].isoformat(),
    }


def _prices(conn, match_id: int, as_of: datetime, start: datetime | None) -> dict:
    row = conn.execute(
        """
        SELECT count(*), min(source_observed_at), max(source_observed_at),
               count(DISTINCT bookmaker_code)
        FROM odds_snapshots
        WHERE match_id = %s
        """,
        (match_id,),
    ).fetchone()
    before_as_of = conn.execute(
        "SELECT count(*) FROM odds_snapshots WHERE match_id=%s AND source_observed_at<=%s",
        (match_id, as_of),
    ).fetchone()[0]
    before_start = None
    if start is not None:
        before_start = conn.execute(
            "SELECT count(*) FROM odds_snapshots WHERE match_id=%s AND source_observed_at<=%s",
            (match_id, start),
        ).fetchone()[0]
    raw = conn.execute(
        """
        SELECT count(*), count(provider_request_id)
        FROM raw_odds_observations
        WHERE provider_event_id IN (
            SELECT source_match_id FROM match_source_ids
            WHERE match_id=%s AND source_system='ODDSPAPI')
        """,
        (match_id,),
    ).fetchone()
    return {
        "price_rows": row[0],
        "first_price_observed_at": None if row[1] is None else row[1].isoformat(),
        "last_price_observed_at": None if row[2] is None else row[2].isoformat(),
        "bookmakers": row[3],
        "price_rows_at_or_before_forecast_as_of": before_as_of,
        "price_rows_at_or_before_scheduled_start": before_start,
        "raw_receipts": raw[0],
        "raw_receipts_with_provider_request_id": raw[1],
        "executable_two_sided_offer": UNKNOWN,
        "exact_offer_receipt": UNKNOWN,
    }


def build(conn, pilot_file: Path, boundary_file: Path, clocks_file: Path, prior_acceptance: Path) -> tuple[list[dict], dict]:
    pilot = _read_csv(pilot_file)
    boundary = _read_csv(boundary_file)
    clocks = {row["match"]: row for row in _read_csv(clocks_file)}
    if len(pilot) != 30:
        raise SystemExit(f"expected 30 pilot rows, found {len(pilot)}")
    if len(boundary) != 6:
        raise SystemExit(f"expected 6 boundary cases, found {len(boundary)}")

    evidence: list[dict] = []
    for row in pilot:
        match_id = int(row["match_id"])
        prediction_id = int(row["prediction_id"])
        pred = conn.execute(
            """
            SELECT prediction_run_id, as_of, prediction_locked_at, created_at
            FROM predictions WHERE prediction_id = %s AND match_id = %s
            """,
            (prediction_id, match_id),
        ).fetchone()
        clock = clocks.get(str(match_id), {})
        if pred is None:
            evidence.append({
                "match_id": match_id, "prediction_id": prediction_id,
                "tour": row["tour"], "status": "PREDICTION_NOT_FOUND",
            })
            continue
        run_id, as_of, locked_at, created_at = pred
        start = _pit_start(conn, match_id, as_of)
        agents = _agents(conn, int(run_id), match_id)
        evidence.append({
            "match_id": match_id,
            "prediction_id": prediction_id,
            "prediction_run_id": int(run_id),
            "tour": row["tour"],
            "qualifying_flag": row["qualifying_flag"],
            "round_code": row["round_code"],
            "forecast_as_of": as_of.isoformat(),
            "prediction_locked_at": None if locked_at is None else locked_at.isoformat(),
            "prediction_created_at": created_at.isoformat(),
            "match_start_at_pit": None if start is None else start.isoformat(),
            "lead_seconds_from_created": None if start is None else (start - created_at).total_seconds(),
            "lead_seconds_from_as_of": None if start is None else (start - as_of).total_seconds(),
            "pilot_clocks_lead_seconds": float(clock["lead_s"]) if clock.get("lead_s") else None,
            "archived_aggregate": clock.get("archived_aggregate", UNKNOWN),
            "original_input_membership": UNKNOWN,
            "agent_1": agents.get("AGENT_1_SURFACE_ELO"),
            "agent_2": agents.get("AGENT_2_HIERARCHICAL_MARKOV"),
            "agent_3": agents.get("AGENT_3_INTRANSITIVITY"),
            "manager": _manager(conn, int(run_id), match_id),
            "result": _result(conn, match_id),
            "prices": _prices(conn, match_id, as_of, start),
            "actual_start": clock.get("actual_start", UNKNOWN),
            "private_receipt": clock.get("private_received", UNKNOWN),
            "private_dispatch": clock.get("private_dispatch", UNKNOWN),
        })

    # Verify the six separately supplied boundary cases against the database.
    verified_boundary = []
    for case in boundary:
        match_id = int(case["local_match"])
        prediction_id = int(case["prediction"])
        pred = conn.execute(
            "SELECT as_of, created_at FROM predictions WHERE prediction_id=%s AND match_id=%s",
            (prediction_id, match_id),
        ).fetchone()
        start = _pit_start(conn, match_id, pred[0]) if pred else None
        actual_lead = None if start is None else (start - pred[1]).total_seconds()
        verified_boundary.append({
            **case,
            "verified_prediction_found": pred is not None,
            "verified_lead_seconds": actual_lead,
            "verified_bucket": None if actual_lead is None else _bucket(actual_lead),
            "matches_supplied_lead": (
                actual_lead is not None
                and abs(actual_lead - float(case["lead_s"])) < 0.001
            ),
            "matches_supplied_bucket": (
                actual_lead is not None and _bucket(actual_lead) == case["seconds"]
            ),
        })

    prior = json.loads(prior_acceptance.read_text(encoding="utf-8"))
    summary = {
        "version": VERSION,
        "inspection_utc": INSPECTION.isoformat(),
        "pilot_rows": len(pilot),
        "tour_counts": dict(Counter(r["tour"] for r in pilot)),
        "qualifying_counts": dict(Counter(r["qualifying_flag"] for r in pilot)),
        "pilot_with_any_price_row": sum(1 for r in evidence if r.get("prices", {}).get("price_rows", 0) > 0),
        "pilot_with_price_before_forecast": sum(
            1 for r in evidence
            if r.get("prices", {}).get("price_rows_at_or_before_forecast_as_of", 0) > 0
        ),
        "boundary_cases": len(boundary),
        "boundary_verified_lead": sum(1 for b in verified_boundary if b["matches_supplied_lead"]),
        "boundary_verified_bucket": sum(1 for b in verified_boundary if b["matches_supplied_bucket"]),
        "boundary": verified_boundary,
        "linked_prior_evidence": {
            "receipts_246": prior.get("receipts_246"),
            "bangkok_checks": prior.get("bangkok_checks"),
            "fixture_134063": prior.get("fixture_134063"),
            "run_2558": prior.get("run_2558"),
            "source_file": str(prior_acceptance),
            "source_sha256": hashlib.sha256(prior_acceptance.read_bytes()).hexdigest(),
        },
        "unknowns": {
            "raw_provider_payloads": "not retained; only hashes and derived rows exist",
            "original_input_membership": "derived from persisted rows, not an independent original roster",
            "executable_two_sided_offer": "no original-time offer receipt is retained for these pilot rows",
            "customer_fill": "no customer execution exists under HALT",
            "run_3240_and_23_vs_35": "linked from retained acquisition evidence, not re-queried",
        },
        "rows": evidence,
    }
    return evidence, summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--pilot-file", required=True)
    parser.add_argument("--boundary-file", required=True)
    parser.add_argument("--clocks-file", required=True)
    parser.add_argument("--prior-acceptance", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    _assert_loopback(args.dsn)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(args.dsn) as conn:
        _, summary = build(
            conn,
            Path(args.pilot_file),
            Path(args.boundary_file),
            Path(args.clocks_file),
            Path(args.prior_acceptance),
        )
    (out / "pilot30_six_boundary_evidence_20261213.json").write_text(
        json.dumps(summary, indent=1, default=str), encoding="utf-8"
    )
    print(json.dumps({k: summary[k] for k in (
        "pilot_rows", "tour_counts", "qualifying_counts",
        "pilot_with_any_price_row", "pilot_with_price_before_forecast",
        "boundary_cases", "boundary_verified_lead", "boundary_verified_bucket")}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
