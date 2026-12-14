"""Prepare (never activate) the frozen 28-day prospective comparison spec.

Reads no database and makes no network call. The emitted JSON binds the exact
source commit, future freeze boundary, existing frozen policies, reporting
checkpoints and settlement grace window. External timestamping remains an
operator prerequisite before any boundary passes.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from sports_edge_tennis.validation.prospective_28_day_plan import (
    build_spec,
    verify_spec,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--boundary-utc", required=True)
    parser.add_argument("--created-at", default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    created_at = (
        datetime.fromisoformat(args.created_at.replace("Z", "+00:00"))
        if args.created_at else datetime.now(UTC)
    )
    spec = build_spec(
        boundary_utc=args.boundary_utc,
        source_commit=args.source_sha,
        created_at=created_at,
    )
    problems = verify_spec(spec)
    if problems:
        raise SystemExit("SPEC_INVALID " + "; ".join(problems))
    rendered = json.dumps(spec, indent=2, sort_keys=True) + "\n"
    if args.output is not None:
        if args.output.exists():
            raise SystemExit("refusing to overwrite existing frozen specification")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8", newline="\n")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
