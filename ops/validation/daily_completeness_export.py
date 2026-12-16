"""Write the selection-independent daily completeness export.

Read-only against the supplied DSN. This command never calls a provider, writes
to the database or consumes quota. Official denominator fields stay ``null``
unless a separately licensed complete source census is supplied elsewhere; the
export is internal evidence, not operational acceptance.

Usage:

    python ops/validation/daily_completeness_export.py \
        --dsn "$DATABASE_URL" --day 2026-12-09 --out completeness-2026-12-09.json
    python ops/validation/daily_completeness_export.py \
        --dsn "$DATABASE_URL" --start-day 2026-12-01 --end-day 2026-12-09 --out window.json

Exit codes: 0 on success, 2 on invalid input or unreadable database. The file is
written only after the export is complete; a failure leaves no partial report.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg

from sports_edge_tennis.validation.daily_completeness import export_day, export_window


def _parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid UTC day: {value!r}") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", default=os.environ.get("TENNIS_DATABASE_URL"))
    parser.add_argument("--day", type=_parse_day)
    parser.add_argument("--start-day", type=_parse_day)
    parser.add_argument("--end-day", type=_parse_day)
    parser.add_argument("--cutoff", default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if not args.dsn:
        parser.error("--dsn or TENNIS_DATABASE_URL is required")
    if (args.day is None) == (args.start_day is None):
        parser.error("supply exactly one of --day or --start-day/--end-day")
    if args.day is not None and args.end_day is not None:
        parser.error("--end-day is only valid with --start-day")
    if args.start_day is not None and args.end_day is None:
        parser.error("--end-day is required with --start-day")
    if args.start_day is not None and args.end_day is not None and args.end_day < args.start_day:
        parser.error("--end-day cannot precede --start-day")

    generated_at = datetime.now(UTC)
    if args.cutoff:
        try:
            cutoff = datetime.fromisoformat(args.cutoff.replace("Z", "+00:00"))
        except ValueError:
            parser.error(f"invalid cutoff: {args.cutoff!r}")
        if cutoff.tzinfo is None:
            parser.error("cutoff must include an explicit timezone")
    else:
        cutoff = generated_at

    try:
        with psycopg.connect(args.dsn, autocommit=True, connect_timeout=10) as conn:
            conn.execute("SET default_transaction_read_only=on")
            if args.day is not None:
                payload = export_day(
                    conn, day=args.day, cutoff=cutoff, generated_at=generated_at
                )
            else:
                payload = export_window(
                    conn,
                    start_day=args.start_day,
                    end_day=args.end_day,
                    cutoff=cutoff,
                    generated_at=generated_at,
                )
    except (ValueError, psycopg.Error) as exc:
        print(
            f"DAILY_COMPLETENESS status=ERROR error={type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2

    rendered = json.dumps(payload, indent=2, sort_keys=True, default=str)
    if args.out:
        target = Path(args.out)
        temp = target.with_suffix(target.suffix + ".partial")
        temp.write_text(rendered + "\n", encoding="utf-8")
        temp.replace(target)
        print(f"DAILY_COMPLETENESS status=WROTE path={target}", file=sys.stderr)
    if args.json or not args.out:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
