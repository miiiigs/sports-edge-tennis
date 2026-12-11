"""Read-only Manager C cohort reconciliation and Agent 2 specialist audit.

Reproduce:

    python ops/validation/manager_c_cohort_probe_20261127.py \
      --output /private/manager_c_cohort_reconciliation_v2.json

No retrain, refreeze, threshold change or production write.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sports_edge_tennis.validation.agent2_specialist_audit import (  # noqa: E402
    specialist_report, locked_diagnostic_support,
)
from sports_edge_tennis.validation.manager_c_cohort_reconciliation import (  # noqa: E402
    PUBLISHED_COUNTS,
    arm_metrics,
    paired_bootstrap,
    paired_side_changes,
    reconcile_cohorts,
)
from sports_edge_tennis.validation.manager_c_identity_comparison import (  # noqa: E402
    POLICY,
    build_rows,
)


def p1_of(candidate):
    return None if candidate is None else float(candidate[1])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output")
    args = parser.parse_args(argv)
    dsn = os.environ.get("TENNIS_DATABASE_URL")
    if not dsn:
        parser.error("read-only TENNIS_DATABASE_URL required")

    with psycopg.connect(
        dsn, autocommit=False, connect_timeout=30,
        options="-c default_transaction_read_only=on",
    ) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        built = build_rows(conn)
        rows = built["rows"]

        recon_rows = []
        for row in rows:
            if row.get("winner") not in (1, 2):
                continue
            agents = row.get("agents_p1") or {}
            recon_rows.append({
                "match_id": int(row["match_id"]),
                "winner": int(row["winner"]),
                "a1_p1": row.get("a1_bridged_replay_p1"),
                "a2_p1": agents.get("AGENT_2_HIERARCHICAL_MARKOV"),
                "a3_p1": agents.get("AGENT_3_INTRANSITIVITY"),
                "a1_original_p1": row.get("a1_stored_p1"),
                "manager_corrected_p1": p1_of(
                    (row.get("candidates") or {}).get("B")),
                "manager_original_p1": p1_of(
                    (row.get("candidates") or {}).get(POLICY)),
                "tour": row.get("tour") or row.get("tour_scope"),
                "main_draw_verified": bool(row.get("main_draw_verified")),
            })

        reconciled = reconcile_cohorts(recon_rows)
        reconciled.pop("ids_sha256_inputs", None)

        cohorts = {}
        subsets = {
            "all": recon_rows,
            "atp_main": [r for r in recon_rows if r["tour"] == "ATP_MAIN"],
            "challenger": [r for r in recon_rows if r["tour"] == "CHALLENGER"],
            "main_draw": [r for r in recon_rows if r["main_draw_verified"]],
            "qualifying": [r for r in recon_rows if not r["main_draw_verified"]],
        }
        for name, subset in subsets.items():
            cohorts[name] = {
                "settled": len(subset),
                "a1": arm_metrics(subset, "a1_p1"),
                "a2": arm_metrics(subset, "a2_p1"),
                "manager_corrected": arm_metrics(subset, "manager_corrected_p1"),
                "manager_original": arm_metrics(subset, "manager_original_p1"),
                "paired_a1_vs_manager": paired_side_changes(
                    subset, left="a1_p1", right="manager_corrected_p1"),
                "paired_manager_corrected_vs_original": paired_side_changes(
                    subset, left="manager_corrected_p1",
                    right="manager_original_p1"),
                "bootstrap_a1_vs_manager": paired_bootstrap(
                    subset, left="a1_p1", right="manager_corrected_p1"),
                "bootstrap_manager_corrected_vs_original": paired_bootstrap(
                    subset, left="manager_corrected_p1",
                    right="manager_original_p1"),
            }

        # The historical V1 proxy counted raw rows and return points won at
        # A1's clock. Neither is the locked A2 model support denominator.
        # This probe has no original A2 diagnostic archive attached. Retain
        # the paired population but leave the six support values unknown.
        # Use Brian's separate reviewed original-diagnostic reconciliation
        # for an exact 466-match audit, not a reconstruction from these rows.
        agent_rows = [
            {**row, **locked_diagnostic_support(None)}
            for row in recon_rows
            if row.get("a1_p1") is not None and row.get("a2_p1") is not None
        ]

        out = {
            "measured_at": datetime.now(UTC).isoformat(),
            "manager_reconciliation": reconciled,
            "cohorts": cohorts,
            "published_counts": PUBLISHED_COUNTS,
            "agent2_specialist": specialist_report(agent_rows),
            "agent2_support_rows": len(agent_rows),
            "agent2_support_unknown": len(agent_rows),
            "agent2_support_verified": 0,
            "original_466_membership_verified": False,
            "agent2_support_basis": "ORIGINAL_LOCKED_DIAGNOSTICS_REQUIRED",
            "legacy_report_unchanged": True,
            "production_rule_changed": False,
            "provider_calls": 0,
        }

    payload = json.dumps(out, sort_keys=True, default=str, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(payload + "\n")
    print(payload)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
