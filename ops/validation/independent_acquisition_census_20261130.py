"""Run a read-only internal acquisition census. Output private unless cleared."""
import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
from sports_edge_tennis.validation.independent_acquisition_census import census

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not os.getenv("TENNIS_DATABASE_URL"):
        parser.error("TENNIS_DATABASE_URL required")
    now = datetime.now(UTC)
    try:
        with psycopg.connect(os.environ["TENNIS_DATABASE_URL"], connect_timeout=15,
            options="-c default_transaction_read_only=on") as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            result = census(conn, cutoff=now, start=now, end=now+timedelta(days=14))
    except Exception as exc:
        parser.exit(1, f"READ_ONLY_CENSUS_FAILED: {type(exc).__name__}\n")
    args.output.write_text(json.dumps(result, default=str, indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k not in ("fixtures","missing_match_ids","unissued_internal")}, default=str))

if __name__ == "__main__":
    main()
