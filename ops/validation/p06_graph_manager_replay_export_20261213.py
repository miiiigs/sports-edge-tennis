"""Export the frozen 681-fixture roster into Brian's Graph replay contract.

Produces the three UTF-8 JSONL files the 13 December ``manager_replay.py`` helper
reads: original roster, original issue votes and stored Manager, and grades. It
does not compute a result and does not alter the decision. Missing grades and
missing issues stay visible.

Read-only, loopback only.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

VERSION = "P06_GRAPH_REPLAY_EXPORT_20261213_V1"


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires a loopback database, got host={host!r}")


def _iso(value):
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _vote(status: str, side, probability, reason):
    try:
        side_int = int(side) if side not in (None, "") else None
    except (TypeError, ValueError):
        side_int = None
    if status == "PREDICTED" and side_int in (1, 2) and probability not in (None, ""):
        return {"status": "PREDICTED", "side": side_int, "confidence": str(probability)}
    return {"status": "ABSTAINED", "reason": reason or "UNKNOWN"}


def _draw_class(tour: str, round_code: str | None) -> str:
    if round_code and str(round_code).upper().startswith("Q"):
        return "QUALIFYING"
    return "MAIN" if tour in ("ATP_MAIN", "CHALLENGER") else "UNKNOWN"


def build(conn, roster_csv: Path, out: Path) -> dict:
    rows = list(csv.DictReader(roster_csv.open(encoding="utf-8")))
    if len(rows) != 681:
        raise SystemExit(f"expected the frozen 681-fixture roster, found {len(rows)}")
    out.mkdir(parents=True, exist_ok=True)
    roster_lines, issue_lines, grade_lines = [], [], []
    for row in rows:
        match_id = int(row["match_id"])
        run_id = int(row["prediction_run_id"])
        as_of = datetime.fromisoformat(row["issued_at"])
        version = conn.execute(
            """
            SELECT match_version_id, player_1_id, player_2_id, match_start_at
            FROM match_versions
            WHERE match_id = %s AND as_of <= %s AND source_observed_at <= %s
            ORDER BY as_of DESC, match_version_id DESC
            LIMIT 1
            """,
            (match_id, as_of, as_of),
        ).fetchone()
        if version is None:
            continue
        _version_id, p1_id, p2_id, start = version
        names = conn.execute(
            "SELECT player_id, canonical_name FROM players WHERE player_id = ANY(%s)",
            ([p1_id, p2_id],),
        ).fetchall()
        by_id = {int(pid): name for pid, name in names}
        players = [by_id.get(int(p1_id)), by_id.get(int(p2_id))]
        locked = conn.execute(
            """
            SELECT prediction_locked_at, as_of
            FROM predictions
            WHERE prediction_run_id=%s AND match_id=%s AND agent_code='AGENT_1_SURFACE_ELO'
            """,
            (run_id, match_id),
        ).fetchone()
        locked_at = locked[0] if locked else as_of
        cutoff = locked[1] if locked else as_of
        roster_lines.append({
            "fixture_id": match_id,
            "players": players,
            "scheduled_start": _iso(start),
            "tour": row["tour"],
        })
        issue_lines.append({
            "as_of": _iso(cutoff),
            "fixture_id": match_id,
            "locked_at": _iso(locked_at),
            "players": players,
            "policy_version": "v1",
            "run_id": run_id,
            "stored_manager": {
                "status": row["manager_status"],
                "side": int(row["manager_selected_side"]) if row["manager_selected_side"] else None,
                "confidence": row["consensus_probability"] or None,
                "reason": row["manager_reason"],
            },
            "votes": {
                "AGENT_1_SURFACE_ELO": _vote(
                    row["a1_status"], row["a1_side"], row["a1_probability"], None
                ),
                "AGENT_2_HIERARCHICAL_MARKOV": _vote(
                    row["a2_status"], row["a2_side"], row["a2_probability"], row["a2_reason"]
                ),
                "AGENT_3_INTRANSITIVITY": _vote(
                    row["a3_status"], row["a3_side"], row["a3_probability"], row["a3_reason"]
                ),
            },
        })
        if row["outcome_known_at"]:
            status = row["outcome_status"] or "PENDING"
            if status not in {
                "COMPLETED", "RETIRED", "CANCELLED", "WALKOVER",
                "DEFAULTED", "PENDING", "UNRESOLVED",
            }:
                status = "UNRESOLVED"
            grade_lines.append({
                "fixture_id": match_id,
                "known_at": _iso(datetime.fromisoformat(row["outcome_known_at"])),
                "players": players,
                "status": status,
                "winner_side": int(row["winner_side"]) if row["winner_side"] else None,
            })
    for name, lines in (
        ("roster.jsonl", roster_lines),
        ("issues.jsonl", issue_lines),
        ("grades.jsonl", grade_lines),
    ):
        with (out / name).open("w", encoding="utf-8", newline="\n") as handle:
            for line in lines:
                handle.write(json.dumps(line, separators=(",", ":"), sort_keys=True) + "\n")
    return {
        "version": VERSION,
        "roster_rows": len(roster_lines),
        "issue_rows": len(issue_lines),
        "grade_rows": len(grade_lines),
        "files": ["roster.jsonl", "issues.jsonl", "grades.jsonl"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--roster-csv", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    _assert_loopback(args.dsn)
    with psycopg.connect(args.dsn) as conn:
        summary = build(conn, Path(args.roster_csv), Path(args.out_dir))
    (Path(args.out_dir) / "export_summary.json").write_text(
        json.dumps(summary, indent=1), encoding="utf-8"
    )
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
