"""Prepare and preflight the bounded C48 private forward-acceptance cycle.

Never calls a provider or activates a live cycle.  Emits an executable
authorization/fixture/model/price/receipt/budget checklist plus a synthetic
preflight control result clearly labelled synthetic.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sports_edge_tennis.live.forward_acceptance_preflight import (
    blocked_template,
    evaluate_preflight,
    synthetic_control_manifest,
)

SCHEMA = "DEC28_C48_PRIVATE_CYCLE_READINESS_V1"


def analyze(*, candidate_commit: str, candidate_tree: str, now_utc: datetime) -> dict[str, Any]:
    template = blocked_template(candidate_commit=candidate_commit,
                                candidate_tree=candidate_tree)
    template_preflight = evaluate_preflight(template, now_utc=now_utc)
    synthetic = synthetic_control_manifest(now_utc=now_utc)
    synthetic_preflight = evaluate_preflight(synthetic, now_utc=now_utc)
    return {
        "schema": SCHEMA,
        "classification": "PREPARED_NOT_ACTIVATED_SYNTHETIC_CONTROL_ONLY",
        "created_at_utc": now_utc.isoformat(),
        "candidate_commit": candidate_commit,
        "candidate_tree": candidate_tree,
        "live_cycle_authorized": False,
        "supplier_calls_made": 0,
        "prepared_manifest_template": template,
        "template_preflight": template_preflight,
        "synthetic_control_preflight": synthetic_preflight,
        "expected_receipts": template["reconciliation"]["expected_receipts"],
        "stop_conditions": template["reconciliation"]["stop_conditions"],
        "rollback_steps": template["reconciliation"]["rollback_steps"],
        "execution_commands": [
            {
                "step": "authorization_and_manifest",
                "command": "Populate private approved manifest from template; never commit real credentials/fixture authorization.",
                "expected": "preflight ready=true, synthetic_rehearsal_only=false, live_cycle_authorized=false until operator separately activates",
            },
            {
                "step": "preflight_no_traffic",
                "command": "python ops/validation/dec28_c48_private_cycle_readiness.py --manifest <approved-manifest.json> --candidate-commit <sha> --candidate-tree <tree> --out-json <private-preflight.json> --out-markdown <private-preflight.md> --check",
                "expected": "zero provider calls; ready=true only with written authority, fixture, receipt, budget and HALT controls",
            },
            {
                "step": "plan_no_traffic",
                "command": "python -m sports_edge_tennis.live.preissue_acquisition --plan <approved-plan-args>",
                "expected": "entitled=true; estimated_requests <= 6; monthly_remaining >= reserve + max_attempts",
            },
            {
                "step": "bounded_execution",
                "command": "python -m sports_edge_tennis.live.batch --days 1 --preissue-manifest <approved-manifest.json> --preissue-evidence-dir <private-dir>",
                "expected": "exact commits/models, raw-first observation with provider/local clocks, original forecast before first issue, private receipt and no public publication",
            },
            {
                "step": "qualification_and_delivery",
                "command": "Use existing two-sided gate, publication boundary (HALT unless dated release), isolated private delivery and settlement pipeline.",
                "expected": "price-qualified or explicit refusal reason; delivery idempotent; settlement exactly once; no publication after HALT",
            },
            {
                "step": "reconciliation",
                "command": "Retain manifest, raw payload hashes, provider request/response ids, independent receipt, forecast lock, gate result, result observation and settlement receipt in private evidence directory.",
                "expected": "all expected_receipts present or explicit failure class; no fabricated receipt",
            },
        ],
        "existing_verified_components": [
            "src/sports_edge_tennis/live/approved_preissue_collection.py",
            "src/sports_edge_tennis/live/preissue_manifest.py",
            "src/sports_edge_tennis/live/acquisition_runtime.py",
            "src/sports_edge_tennis/live/genuine_bookmaker_verification.py",
            "src/sports_edge_tennis/odds/offer_lifecycle.py",
            "src/sports_edge_tennis/publication.py",
            "src/sports_edge_tennis/validation/forward_evidence_outbox.py",
            "src/sports_edge_tennis/validation/forward_evidence_settlement.py",
            "src/sports_edge_tennis/validation/isolated_delivery_sink.py",
            "ops/validation/private_operational_journey_20261214.py",
            "ops/validation/automated_acquisition_rehearsal_20261214.py",
            "tests/test_approved_preissue_collection.py",
            "tests/test_approved_preissue_collection_postgres.py",
            "tests/test_genuine_verification_full_run.py",
            "tests/test_cached_price_negative_evidence.py",
        ],
        "boundaries": {
            "no_provider_calls": True,
            "no_spend": True,
            "no_public_publication": True,
            "no_halt_release": True,
            "synthetic_control_not_genuine_external_delivery": True,
        },
    }


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 28 C48 private forward-acceptance cycle readiness",
        "",
        f"Schema `{report['schema']}`. Status `{report['classification']}`.",
        f"Candidate `{report['candidate_commit']}` tree `{report['candidate_tree']}`.",
        "",
        "## Preflight results",
        "",
        f"- Prepared template ready: `{report['template_preflight']['ready']}`",
        f"- Template blockers: `{report['template_preflight']['blocked_reasons']}`",
        f"- Synthetic control ready: `{report['synthetic_control_preflight']['ready']}` "
        f"(synthetic only; not live authorization)",
        f"- Live cycle authorized: `{report['live_cycle_authorized']}`",
        "",
        "## Exact execution commands and expected receipts",
        "",
    ]
    for item in report["execution_commands"]:
        lines += [
            f"### {item['step']}",
            "",
            f"- Command: `{item['command']}`",
            f"- Expected: {item['expected']}",
            "",
        ]
    lines += ["## Expected receipts checklist", ""]
    lines += [f"- {item}" for item in report["expected_receipts"]]
    lines += ["", "## Stop conditions", ""]
    lines += [f"- {item}" for item in report["stop_conditions"]]
    lines += ["", "## Rollback / containment steps", ""]
    lines += [f"- {item}" for item in report["rollback_steps"]]
    lines += ["", "## Boundaries", "", f"{report['boundaries']}", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-commit", required=True)
    parser.add_argument("--candidate-tree", required=True)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--out-markdown", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    now = datetime.now(UTC)
    report = analyze(candidate_commit=args.candidate_commit,
                     candidate_tree=args.candidate_tree, now_utc=now)
    if args.manifest is not None:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        report["supplied_manifest_preflight"] = evaluate_preflight(manifest, now_utc=now)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    problems = []
    if report["template_preflight"]["ready"]:
        problems.append("unpopulated template must not be ready")
    if not report["synthetic_control_preflight"]["ready"]:
        problems.append("synthetic control preflight failed")
    if report["live_cycle_authorized"]:
        problems.append("live cycle must not be authorized")
    if args.check and problems:
        print(json.dumps(problems, indent=2))
        return 2
    print(json.dumps({
        "template_ready": report["template_preflight"]["ready"],
        "synthetic_control_ready": report["synthetic_control_preflight"]["ready"],
        "live_cycle_authorized": False,
        "problems": problems,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
