"""Integrated end-to-end acceptance matrix for the release candidate.

Each required scenario from the release brief is bound to concrete, already
committed acceptance modules and executed against the same disposable database.
The command fails if any scenario has no bound module, or if any bound module
fails. It never contacts a supplier: every transport in these modules is mocked
or seeded from stored evidence.

    TEST_POSTGRES_DSN=... python ops/validation/integrated_acceptance_matrix.py \
        --evidence docs/research/evidence/integrated_acceptance_<date>.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SCENARIOS: dict[str, list[str]] = {
    "successful_complete_trace": [
        "tests/test_integrated_real_writer_routes.py",
        "tests/test_full_slate_runner.py",
    ],
    "legitimate_abstention": [
        "tests/test_abstention_evidence.py",
        "tests/test_prediction_abstention_persistence.py",
    ],
    "rejected_or_incomplete_fixture": [
        "tests/test_live_orchestration.py",
        "tests/test_live_batch_partial_recovery.py",
    ],
    "late_or_corrected_statistic": [
        "tests/test_dec06_cache_loader_parity.py",
        "tests/test_replay_history_cache.py",
    ],
    "concurrent_stale_worker": [
        "tests/test_reference_generation_revision.py",
        "tests/test_reference_generation_guard.py",
    ],
    "withdrawn_or_suspended_price": [
        "tests/test_dec03_withdrawal_latch.py",
        "tests/test_inactive_book_guard.py",
        "tests/test_brian_stale_price_sequence.py",
    ],
    "disputed_settlement_with_unrelated_success": [
        "tests/test_settlement_postgres.py",
    ],
    "duplicate_attempts_and_retries": [
        "tests/test_oddspapi_ledger.py",
        "tests/test_oddspapi_hard_cap_and_probe.py",
        "tests/test_forward_receipt_store.py",
    ],
    "process_restart_and_database_recovery": [
        "tests/test_dec04_pending_market_gate_prototype.py",
        "tests/test_provider_circuit.py",
        "tests/test_forward_archive_backup.py",
    ],
    "exact_original_input_replay": [
        "tests/test_private_agent2_input_evidence.py",
        "tests/test_replay_engine.py",
    ],
}


def _last_line(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", default=None)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()

    dsn = os.environ.get("TEST_POSTGRES_DSN") or os.environ.get("DATABASE_URL")
    if not dsn:
        print("TEST_POSTGRES_DSN or DATABASE_URL is required", file=sys.stderr)
        return 2

    report: dict[str, object] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "revision": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
            check=False,
        ).stdout.strip(),
        "scenarios": {},
        "ok": True,
    }
    scenarios = report["scenarios"]
    for name, modules in SCENARIOS.items():
        missing = [module for module in modules if not (ROOT / module).is_file()]
        if missing:
            scenarios[name] = {"status": "MISSING_MODULE", "missing": missing}
            report["ok"] = False
            continue
        completed = subprocess.run(
            [args.python, "-m", "pytest", "-q", "-p", "no:cacheprovider", *modules],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        scenarios[name] = {
            "status": "PASSED" if completed.returncode == 0 else "FAILED",
            "modules": modules,
            "summary": _last_line(completed.stdout),
            "returncode": completed.returncode,
        }
        if completed.returncode != 0:
            report["ok"] = False

    payload = json.dumps(report, indent=2, sort_keys=True)
    print(payload)
    if args.evidence:
        target = Path(args.evidence)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload + "\n", encoding="utf-8")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
