"""Private export of Brian's exact original Manager C marginal cohort.

No threshold tuning, provider calls, or production mutation. Refuse to export
a different cohort under the frozen November label.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import psycopg
from sports_edge_tennis.validation.manager_c_original_source import (
    BASELINE_SHA, TRAIN_START, VALIDATION_END, HISTORICAL_AS_OF, read, select_cohorts,
)
from sports_edge_tennis.validation.manager_c_marginal_cohort import POLICY

MARGINAL_SHA = "c8f33227e131dacdf43a546ebba7c2c1c4a739d1c0c88ff33a2336ccc79743c8"


def cohort_ids_sha(ids):
    return hashlib.sha256(json.dumps(sorted(ids), separators=(",", ":")).encode()).hexdigest()


def export_rows(data):
    if data.get("source_sha256") != BASELINE_SHA:
        raise ValueError("original frozen dataset hash mismatch")
    cohorts = select_cohorts(data)
    groups = cohorts["groups"]
    narrow = {r["match_id"] for r in groups["narrow"]}
    broad = {r["match_id"] for r in groups["broad"]}
    marginal = groups["marginal"]
    ids = [r["match_id"] for r in marginal]
    if (len(narrow) != 117 or len(broad) != 275 or not narrow <= broad
            or len(ids) != 158 or len(set(ids)) != 158
            or set(ids) != broad - narrow or cohort_ids_sha(ids) != MARGINAL_SHA):
        raise ValueError("frozen marginal match identity mismatch")
    out = []
    for r in sorted(marginal, key=lambda x: x["match_id"]):
        side, p1 = r["candidates"][POLICY]
        winner = r["winner"]
        grade = ("W" if side == winner else "L") if winner in (1,2) else "UNGRADED"
        out.append({"match_id": r["match_id"], "run_id": r["run_id"],
                    "tour": r["tour"], "issued_at": r["issued_at"].isoformat(),
                    "start_at": r["start_at"].isoformat(), "selected_side": side,
                    "player_1_probability": p1, "winner_side": winner,
                    "grade": grade, "result_status": r["result_status"]})
    counts = Counter(r["grade"] for r in out)
    if counts != {"W":96,"L":53,"UNGRADED":9}:
        raise ValueError("frozen marginal outcome mismatch")
    if sum(r["tour"] == "CHALLENGER" for r in out) != 152:
        raise ValueError("frozen tour distribution mismatch")
    return {"source_sha256": BASELINE_SHA, "marginal_ids_sha256": MARGINAL_SHA,
            "historical_as_of": HISTORICAL_AS_OF.isoformat(),
            "counts": dict(counts), "rows": out, "independent_forward_validation": False,
            "official_eligible_denominator": None, "provider_calls": 0, "database_writes": 0}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    with psycopg.connect(os.environ["TENNIS_DATABASE_URL"], autocommit=True,
                          options="-c default_transaction_read_only=on", connect_timeout=10) as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if conn.execute("SHOW transaction_read_only").fetchone()[0] != "on":
                raise RuntimeError("read-only session required")
            data = read(conn, start=TRAIN_START, end=VALIDATION_END, as_of=HISTORICAL_AS_OF)
            result = export_rows(data)
    # Private artifact only; do not print match rows in shared logs.
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, allow_nan=False)
    print(json.dumps({"counts": result["counts"], "marginal_ids_sha256": MARGINAL_SHA}))


if __name__ == "__main__":
    main()
