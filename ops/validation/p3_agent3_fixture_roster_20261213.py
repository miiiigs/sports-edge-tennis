"""Fixture-level Agent 3 contribution roster for the frozen 681-fixture population.

The 13 December handover reported Agent 3 contribution as aggregate counts only.
This generator reuses the existing, frozen first-issued population definition
(``manager_abc_first_issue_ablation.source_sql``) and emits the actual
fixture-level roster so every membership and abstention reason can be inspected.

It is read-only. It refuses a non-local DSN, never calls a provider and never
writes to the database. The population definition is *not* re-implemented here;
the module's canonical SQL is executed verbatim and the abstention reasons are
joined back from the persisted prediction rows.

Usage::

    python ops/validation/p3_agent3_fixture_roster_20261213.py \
        --dsn postgresql://postgres@127.0.0.1:55441/railway_restore \
        --out-dir C:\\dev\\private-evidence\\execution_20261214
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sports_edge_tennis.validation import (
    manager_abc_first_issue_ablation as abc,
)

START = datetime(2026, 11, 4, tzinfo=UTC)
END = datetime(2026, 11, 22, tzinfo=UTC)
AS_OF = datetime(2026, 11, 22, 3, 30, tzinfo=UTC)
A3 = "AGENT_3_INTRANSITIVITY"
A2 = "AGENT_2_HIERARCHICAL_MARKOV"
A1 = "AGENT_1_SURFACE_ELO"
VERSION = "P3_AGENT3_FIXTURE_ROSTER_20261213_V1"

COLUMNS = (
    "match_id",
    "prediction_run_id",
    "tournament_edition_id",
    "tour",
    "match_start_at",
    "issued_at",
    "a1_status",
    "a1_side",
    "a1_probability",
    "a2_status",
    "a2_side",
    "a2_probability",
    "a2_reason",
    "a3_status",
    "a3_side",
    "a3_probability",
    "a3_reason",
    "manager_status",
    "manager_reason",
    "manager_selected_side",
    "consensus_probability",
    "outcome_status",
    "winner_side",
    "outcome_known_at",
)


def _assert_local(dsn: str) -> None:
    """Reject any host that is not loopback, regardless of database name.

    The restored snapshot is deliberately called ``railway_restore``; the name is
    not a network location. Only the connection host decides safety.
    """
    from urllib.parse import urlsplit

    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"roster generation requires a loopback database, got host={host!r}")


def _sha256_json(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str, separators=(",", ":")).encode()
    ).hexdigest()


def _reason_map(conn, pairs: list[tuple[int, int]]) -> dict[tuple[int, int, str], str | None]:
    run_ids = [p[0] for p in pairs]
    match_ids = [p[1] for p in pairs]
    rows = conn.execute(
        """
        SELECT prediction_run_id, match_id, agent_code::text, abstain_reason_code
        FROM predictions
        WHERE (prediction_run_id, match_id) IN (
            SELECT * FROM unnest(%s::bigint[], %s::bigint[])
        )
        """,
        (run_ids, match_ids),
    ).fetchall()
    return {(int(r[0]), int(r[1]), r[2]): r[3] for r in rows}


def build_roster(conn, *, start: datetime, end: datetime, as_of: datetime) -> tuple[list[dict], dict]:
    rows = conn.execute(abc.source_sql(), {"start": start, "end": end, "as_of": as_of}).fetchall()
    if not rows:
        raise SystemExit("population query returned no rows")

    by_match: dict[int, dict[str, tuple]] = {}
    for r in rows:
        by_match.setdefault(int(r[0]), {})[r[6]] = r

    match_ids = sorted(by_match)
    reasons = _reason_map(conn, [(int(r[1]), int(r[0])) for r in rows])

    roster: list[dict] = []
    for match_id in match_ids:
        agents = by_match[match_id]
        a1 = agents.get(A1, (None,) * 18)
        a2 = agents.get(A2, (None,) * 18)
        a3 = agents.get(A3, (None,) * 18)
        anchor = agents.get(A1) or a2 or a3
        run_id = int(anchor[1])

        def fields(row):
            return (row[7], row[8], row[9])

        a1_status, a1_side, a1_prob = fields(a1)
        a2_status, a2_side, a2_prob = fields(a2)
        a3_status, a3_side, a3_prob = fields(a3)

        roster.append(
            {
                "match_id": match_id,
                "prediction_run_id": run_id,
                "tournament_edition_id": anchor[5],
                "tour": anchor[4],
                "match_start_at": anchor[3],
                "issued_at": anchor[2],
                "a1_status": a1_status,
                "a1_side": a1_side,
                "a1_probability": a1_prob,
                "a2_status": a2_status,
                "a2_side": a2_side,
                "a2_probability": a2_prob,
                "a2_reason": reasons.get((run_id, match_id, A2)),
                "a3_status": a3_status,
                "a3_side": a3_side,
                "a3_probability": a3_prob,
                "a3_reason": reasons.get((run_id, match_id, A3)),
                "manager_status": anchor[11],
                "manager_reason": anchor[12],
                "manager_selected_side": anchor[13],
                "consensus_probability": anchor[14],
                "outcome_status": anchor[15],
                "winner_side": anchor[16],
                "outcome_known_at": anchor[17],
            }
        )

    status = Counter()
    missing = Counter()
    a3_reasons = Counter()
    a3_active = a3_abstained = a3_missing = 0
    for match_id, agents in by_match.items():
        for code in abc.CODES:
            row = agents.get(code)
            if row is None:
                missing[code] += 1
                continue
            status[(code, row[7])] += 1
        a3 = agents.get(A3)
        if a3 is None:
            a3_missing += 1
        elif a3[7] == "ABSTAINED":
            a3_abstained += 1
            a3_reasons[str(reasons.get((int(a3[1]), match_id, A3)))] += 1
        else:
            a3_active += 1

    membership = sorted(by_match)
    summary = {
        "version": VERSION,
        "window": {"start": start.isoformat(), "end": end.isoformat(), "as_of": as_of.isoformat()},
        "fixtures": len(by_match),
        "row_count": len(rows),
        "status_counts": {f"{c}|{s}": n for (c, s), n in sorted(status.items())},
        "missing_votes": dict(missing),
        "a3": {
            "active": a3_active,
            "abstained": a3_abstained,
            "missing": a3_missing,
            "abstain_reasons": dict(sorted(a3_reasons.items())),
        },
        "membership_count": len(membership),
        "membership_sha256": _sha256_json(membership),
        "manager_status_counts": dict(
            sorted(Counter(str(r["manager_status"]) for r in roster).items())
        ),
        "tour_counts": dict(sorted(Counter(str(r["tour"]) for r in roster).items())),
        "interpretation": (
            "Descriptor of the frozen first-issued population. Agent 3 abstentions are not "
            "losses and are never converted to forecasts. Not a forward validation."
        ),
    }
    return roster, summary


def _write_csv(path: Path, roster: list[dict]) -> str:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for row in roster:
            writer.writerow({k: ("" if row[k] is None else row[k]) for k in COLUMNS})
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--expect-fixtures", type=int, default=681)
    parser.add_argument("--expect-a3-active", type=int, default=0)
    args = parser.parse_args(argv)

    _assert_local(args.dsn)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with psycopg.connect(args.dsn) as conn:
        roster, summary = build_roster(conn, start=START, end=END, as_of=AS_OF)

    if summary["fixtures"] != args.expect_fixtures:
        raise SystemExit(
            f"expected {args.expect_fixtures} fixtures, found {summary['fixtures']}"
        )
    if summary["a3"]["active"] != args.expect_a3_active:
        raise SystemExit(
            f"expected {args.expect_a3_active} active Agent 3 votes, "
            f"found {summary['a3']['active']}"
        )

    csv_path = out_dir / "agent3_fixture_roster_20261213.csv"
    roster_sha = _write_csv(csv_path, roster)
    summary["roster_csv"] = csv_path.name
    summary["roster_row_count"] = len(roster)
    summary["roster_sha256"] = roster_sha
    summary["generated_at_utc"] = datetime.now(UTC).isoformat()

    json_path = out_dir / "agent3_fixture_roster_20261213.json"
    json_path.write_text(json.dumps(summary, indent=1, sort_keys=True, default=str), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in (
        "fixtures", "row_count", "status_counts", "missing_votes", "a3",
        "membership_sha256", "roster_sha256")}, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
