"""Prepare exact C72 hosted release, restart and rollback acceptance procedure.

No production connection, deployment, migration, restart or credential operation
occurs here.  The generated template and supplied manifest, if any, are
validated fail-closed.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import argparse
import json
from pathlib import Path
from typing import Any

from sports_edge_tennis.validation.hosted_release_acceptance import (
    EXPECTED_MIGRATIONS,
    PRODUCTION_REVISION,
    evaluate_hosted_acceptance,
    prepared_template,
    synthetic_control_manifest,
)

SCHEMA = "DEC28_C72_HOSTED_ACCEPTANCE_PREPARED_V1"


def analyze(*, candidate_commit: str, candidate_tree: str) -> dict[str, Any]:
    template = prepared_template(candidate_commit=candidate_commit,
                                 candidate_tree=candidate_tree)
    synthetic = synthetic_control_manifest(candidate_commit=candidate_commit,
                                           candidate_tree=candidate_tree)
    return {
        "schema": SCHEMA,
        "classification": "PREPARED_NOT_EXECUTED_SYNTHETIC_VALIDATOR_CONTROL_ONLY",
        "candidate_commit": candidate_commit,
        "candidate_tree": candidate_tree,
        "production_revision_reference": PRODUCTION_REVISION,
        "expected_migrations": EXPECTED_MIGRATIONS,
        "template": template,
        "template_preflight": evaluate_hosted_acceptance(template),
        "synthetic_control_preflight": evaluate_hosted_acceptance(synthetic),
        "production_mutation_performed": False,
        "execution_authorized_by_this_document": False,
        "exact_procedure": [
            {
                "step": 1,
                "name": "read_only_baseline",
                "command": "railway status --json; railway deployment list --json (selected metadata); read-only psql transaction: HALT/ENABLE counts, published count, public table count, migration versions, runner/dashboard deployment IDs",
                "expected": "production revision ff810f04, HALT 1 ENABLE 0, 610 published unchanged, fresh timestamp, no in-flight worker",
            },
            {
                "step": 2,
                "name": "artifact_and_backup_verification",
                "command": "Download candidate wheel artifact; sha256sum -c SHA256SUMS.txt; verify independent backup dump digest, separate key custodian, second-party isolated PostgreSQL 18 restore of 69 tables / 48 sequences / HALT / 610 published",
                "expected": "wheel digest matches candidate manifest; independent signed restore receipt present; otherwise STOP",
            },
            {
                "step": 3,
                "name": "pause_schedule",
                "command": "In authorized window, pause runner cron/schedule and confirm no in-flight provider or publication worker; do not rotate credentials and do not activate any policy",
                "expected": "runner schedule paused; dashboard remains reachable for health checks",
            },
            {
                "step": 4,
                "name": "owner_managed_migrations",
                "command": "For each exact committed migration in order 0030, 0031, 0032: psql -X -v ON_ERROR_STOP=1 with owner-managed restricted connection, lock/statement timeouts, each file in its own transaction; verify postconditions and preserve runtime-only objects",
                "expected": "expected tables/column appear, preexisting policy rows remain false, no v3-two-sided activation, no runtime DDL",
            },
            {
                "step": 5,
                "name": "deploy_candidate_and_start",
                "command": "Deploy verified immutable candidate artifact/image to tennis-live-runner and tennis-dashboard in authorized window; preserve start entrypoints, health route, cron schedule, region and credentials",
                "expected": "deployment IDs/digests recorded; no startup reinstall replacing verified artifact",
            },
            {
                "step": 6,
                "name": "post_release_acceptance",
                "command": "Check dashboard /healthz, read production HALT 1 / ENABLE 0 and unchanged published count, verify zero post-HALT publications, run representative cycle only with supplier transport disabled or separately authorized, verify runner log cycle completion",
                "expected": "health 200; HALT preserved; no post-HALT publication; migration and runtime sentinels ready; evidence hashes recorded",
            },
            {
                "step": 7,
                "name": "rollback_on_criteria",
                "command": "If any rollback criterion triggers: pause schedule, redeploy rollback image ff810f04, leave additive schema in place, verify HALT/published count, record incident and evidence",
                "expected": "service restored on ff810f04; HALT 1 ENABLE 0; published count unchanged; additive schema intact",
            },
        ],
        "rollback_criteria": template["rollback"]["criteria"],
        "expected_post_release_evidence": [
            "fresh deployment IDs and image digests for both services",
            "candidate wheel SHA-256 verification record",
            "migration version/postcondition log for 0030-0032",
            "independent backup restore receipt digest",
            "dashboard /healthz response",
            "HALT 1 / ENABLE 0 readback and published count before/after",
            "zero post-HALT publication query result",
            "runner cycle completion or transport-disabled rehearsal result",
            "rollback readiness confirmation for ff810f04",
        ],
        "boundaries": {
            "no_production_connection": True,
            "no_deployment": True,
            "no_migration": True,
            "no_restart": True,
            "no_credential_change": True,
            "no_policy_activation": True,
        },
    }


def markdown(report: dict[str, Any]) -> str:
    lines = [
        "# December 28 C72 hosted acceptance preparation",
        "",
        f"Schema `{report['schema']}`. Status `{report['classification']}`.",
        f"Candidate `{report['candidate_commit']}` tree `{report['candidate_tree']}`.",
        "",
        "## Preflight validator results",
        "",
        f"- Prepared template ready: `{report['template_preflight']['ready']}`",
        f"- Template blockers: `{report['template_preflight']['blocked_reasons']}`",
        f"- Synthetic validator control ready: `{report['synthetic_control_preflight']['ready']}`",
        f"- Production mutation performed: `{report['production_mutation_performed']}`",
        f"- Execution authorized by this document: `{report['execution_authorized_by_this_document']}`",
        "",
        "## Exact procedure",
        "",
    ]
    for item in report["exact_procedure"]:
        lines += [
            f"### {item['step']}. {item['name']}",
            "",
            f"- Command: {item['command']}",
            f"- Expected: {item['expected']}",
            "",
        ]
    lines += ["## Rollback criteria", ""]
    lines += [f"- {item}" for item in report["rollback_criteria"]]
    lines += ["", "## Expected post-release evidence", ""]
    lines += [f"- {item}" for item in report["expected_post_release_evidence"]]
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
    report = analyze(candidate_commit=args.candidate_commit,
                     candidate_tree=args.candidate_tree)
    if args.manifest is not None:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        report["supplied_manifest_preflight"] = evaluate_hosted_acceptance(manifest)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8", newline="\n")
    args.out_markdown.parent.mkdir(parents=True, exist_ok=True)
    args.out_markdown.write_text(markdown(report), encoding="utf-8", newline="\n")
    problems = []
    if report["template_preflight"]["ready"]:
        problems.append("unpopulated template must be blocked")
    if not report["synthetic_control_preflight"]["ready"]:
        problems.append("synthetic validator control failed")
    if report["execution_authorized_by_this_document"]:
        problems.append("document must not authorize execution")
    if args.check and problems:
        print(json.dumps(problems, indent=2))
        return 2
    print(json.dumps({
        "template_ready": report["template_preflight"]["ready"],
        "synthetic_control_ready": report["synthetic_control_preflight"]["ready"],
        "production_mutation_performed": False,
        "problems": problems,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
