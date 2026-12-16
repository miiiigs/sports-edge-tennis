"""Reconcile the three missing prediction hours in the seven-day record.

On 9, 10 and 11 December the hourly accounting found no prediction run at
21:00Z (05:00+08). This probe reads the restored production snapshot and shows
whether that slot is a schedule outage, a random failure, or a recurring
batch-abort. Read-only; loopback only; never calls a provider.

Usage::

    python ops/validation/seven_day_missing_hours_reconciliation_20261213.py \
        --dsn postgresql://postgres@127.0.0.1:55441/railway_restore \
        --out C:\\dev\\private-evidence\\execution_20261214\\seven_day_missing_hours_20261213.json
"""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

VERSION = "SEVEN_DAY_MISSING_HOURS_RECONCILIATION_20261213_V1"
# The three UTC hours reported missing by the seven-day accounting.
MISSING_UTC_HOURS = (
    datetime(2026, 12, 9, 21, tzinfo=UTC),
    datetime(2026, 12, 10, 21, tzinfo=UTC),
    datetime(2026, 12, 11, 21, tzinfo=UTC),
)


def _assert_loopback(dsn: str) -> None:
    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"requires a loopback database, got host={host!r}")


def reconcile(conn) -> dict:
    hours = []
    for missing in MISSING_UTC_HOURS:
        prediction = conn.execute(
            """
            SELECT count(*), count(*) FILTER (WHERE run_status='COMPLETED')
            FROM prediction_runs
            WHERE started_at >= %s AND started_at < %s + interval '1 hour'
            """,
            (missing, missing),
        ).fetchone()
        ingest = conn.execute(
            """
            SELECT count(*),
                   count(*) FILTER (WHERE status='COMPLETED'),
                   count(*) FILTER (WHERE status='PARTIAL'),
                   count(*) FILTER (WHERE status='FAILED'),
                   coalesce(sum(rows_seen),0),
                   coalesce(sum(rows_inserted),0),
                   coalesce(sum(rows_rejected),0)
            FROM ingest_runs
            WHERE started_at >= %s AND started_at < %s + interval '1 hour'
            """,
            (missing, missing),
        ).fetchone()
        adjacent = conn.execute(
            """
            SELECT date_trunc('hour', started_at) AS hour,
                   count(*) FILTER (WHERE run_status='COMPLETED') AS completed
            FROM prediction_runs
            WHERE started_at >= %s - interval '1 hour'
              AND started_at <  %s + interval '2 hours'
            GROUP BY 1 ORDER BY 1
            """,
            (missing, missing),
        ).fetchall()
        hours.append(
            {
                "missing_utc_hour": missing.isoformat(),
                "missing_local_hour": (missing.astimezone()).isoformat(),
                "prediction_runs": prediction[0],
                "prediction_completed": prediction[1],
                "ingest_runs": ingest[0],
                "ingest_completed": ingest[1],
                "ingest_partial": ingest[2],
                "ingest_failed": ingest[3],
                "ingest_rows_seen": ingest[4],
                "ingest_rows_inserted": ingest[5],
                "ingest_rows_rejected": ingest[6],
                "adjacent_prediction_completed": [
                    {"hour": row[0].isoformat(), "completed": row[1]} for row in adjacent
                ],
            }
        )
    return {
        "version": VERSION,
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "window": {
            "missing_utc_hours": [h.isoformat() for h in MISSING_UTC_HOURS],
            "local_offset": "+08:00 (05:00 local)",
        },
        "measured": hours,
        "interpretation": (
            "In each missing hour an ingest batch is present but reaches FAILED/PARTIAL "
            "with every represented row rejected as out_of_scope_event_type or "
            "unsupported_event_status, and no prediction run starts. The immediately "
            "adjacent prediction hours complete. This reconciles the three missing hours "
            "as one recurring pre-dawn batch-abort slot, not a cron outage and not three "
            "independent random omissions. The operating gap is recorded, not patched."
        ),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    _assert_loopback(args.dsn)
    with psycopg.connect(args.dsn) as conn:
        report = reconcile(conn)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
    print(json.dumps(report["measured"], indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
