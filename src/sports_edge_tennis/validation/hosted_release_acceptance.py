"""C72 hosted release, restart and rollback acceptance manifest validator.

Prepared-only controls.  The validator fails closed on any missing authority,
artifact mismatch, schema/migration ambiguity, backup-custody gap, HALT or
no-publication gap; it never connects to production or authorizes mutation.
"""
from __future__ import annotations

from typing import Any, Mapping

VERSION = "C72_HOSTED_ACCEPTANCE_V1"
PRODUCTION_REVISION = "ff810f04d725fe7c98ddf246c6e847ad29778d84"
EXPECTED_MIGRATIONS = ["0030_source_stat_authority", "0031_two_sided_offer_requirement",
                       "0032_acquisition_pending"]


def _sha(value: Any, length: int) -> bool:
    return isinstance(value, str) and len(value) == length and all(
        ch in "0123456789abcdef" for ch in value)


def prepared_template(*, candidate_commit: str, candidate_tree: str) -> dict[str, Any]:
    return {
        "version": VERSION,
        "status": "PREPARED_NOT_EXECUTED",
        "candidate": {
            "commit": candidate_commit,
            "tree": candidate_tree,
            "wheel_sha256": None,
            "wheel_verified": False,
            "operator_approval_reference": None,
        },
        "production_baseline_readback": {
            "observed_at_utc": None,
            "revision": PRODUCTION_REVISION,
            "runner_deployment_id": None,
            "dashboard_deployment_id": None,
            "halt_events": None,
            "enable_events": None,
            "published_decisions": None,
            "public_table_count": 69,
            "fresh_readback": False,
        },
        "authorization": {
            "named_operator": None,
            "window_start_utc": None,
            "window_end_utc": None,
            "services": [],
            "written_approval_reference": None,
            "credential_rotation_allowed": False,
            "production_policy_activation_allowed": False,
        },
        "migration_plan": {
            "ordered_migrations": [],
            "manifest_matches_candidate": False,
            "checksums_verified": False,
            "each_in_own_transaction": True,
            "rollback_downgrade_planned": False,
            "runtime_only_objects_preserved": False,
        },
        "backup_custody": {
            "dump_sha256": None,
            "dump_verified": False,
            "restore_isolated_pg18": False,
            "restored_tables": None,
            "restored_sequences": None,
            "restored_halt_state": None,
            "restored_published_count": None,
            "produced_by_non_deploying_party": False,
            "separate_key_custodian": False,
            "restored_by_second_party": False,
            "signed_receipt_reference": None,
        },
        "sequencing": {
            "runner_schedule_paused": False,
            "no_inflight_worker": False,
            "candidate_artifact_verified": False,
            "rollback_artifact_verified": False,
            "dashboard_health_check_planned": False,
            "credential_isolation_verified": False,
            "halt_before": True,
            "halt_after_required": True,
            "no_publication_after_halt_required": True,
        },
        "rollback": {
            "target_revision": PRODUCTION_REVISION,
            "criteria": [
                "health check failure",
                "HALT or published-count mismatch",
                "migration postcondition or schema equivalence mismatch",
                "runner/dashboard revision or artifact mismatch",
                "any post-HALT publication",
            ],
            "steps": [
                "pause runner schedule",
                "redeploy rollback image ff810f04",
                "leave additive schema in place",
                "verify HALT 1 / ENABLE 0 and unchanged published count",
                "record incident and evidence",
            ],
            "post_release_acceptance_evidence": [
                "deployment IDs and image digests",
                "wheel SHA-256 verification",
                "migration postcondition log",
                "independent restore receipt",
                "dashboard /healthz",
                "HALT / published-count readback",
                "zero post-HALT publication query",
                "runner cycle result or transport-disabled rehearsal",
            ],
        },
        "production_mutation_performed": False,
        "execution_authorized_by_this_document": False,
    }


def synthetic_control_manifest(*, candidate_commit: str, candidate_tree: str) -> dict[str, Any]:
    manifest = prepared_template(candidate_commit=candidate_commit, candidate_tree=candidate_tree)
    manifest.update({"status": "SYNTHETIC_CONTROL_ONLY_NOT_REAL_AUTHORITY"})
    manifest["candidate"].update({
        "wheel_sha256": "a" * 64, "wheel_verified": True,
        "operator_approval_reference": "SYNTHETIC_ONLY",
    })
    manifest["production_baseline_readback"].update({
        "observed_at_utc": "2026-12-28T00:00:00Z",
        "runner_deployment_id": "synthetic-runner-deployment",
        "dashboard_deployment_id": "synthetic-dashboard-deployment",
        "halt_events": 1, "enable_events": 0, "published_decisions": 610,
        "public_table_count": 69, "fresh_readback": True,
    })
    manifest["authorization"].update({
        "named_operator": "synthetic-operator",
        "window_start_utc": "2027-01-02T01:00:00Z",
        "window_end_utc": "2027-01-02T03:00:00Z",
        "services": ["tennis-live-runner", "tennis-dashboard"],
        "written_approval_reference": "SYNTHETIC_ONLY",
        "credential_rotation_allowed": False,
        "production_policy_activation_allowed": False,
    })
    manifest["migration_plan"].update({
        "ordered_migrations": list(EXPECTED_MIGRATIONS),
        "manifest_matches_candidate": True,
        "checksums_verified": True,
        "each_in_own_transaction": True,
        "rollback_downgrade_planned": False,
        "runtime_only_objects_preserved": True,
    })
    manifest["backup_custody"].update({
        "dump_sha256": "b" * 64, "dump_verified": True,
        "restore_isolated_pg18": True, "restored_tables": 69,
        "restored_sequences": 48, "restored_halt_state": "HALT_1_ENABLE_0",
        "restored_published_count": 610,
        "produced_by_non_deploying_party": True,
        "separate_key_custodian": True, "restored_by_second_party": True,
        "signed_receipt_reference": "SYNTHETIC_ONLY",
    })
    manifest["sequencing"].update({
        "runner_schedule_paused": True, "no_inflight_worker": True,
        "candidate_artifact_verified": True, "rollback_artifact_verified": True,
        "dashboard_health_check_planned": True, "credential_isolation_verified": True,
        "halt_before": True, "halt_after_required": True,
        "no_publication_after_halt_required": True,
    })
    manifest["rollback"].update({
        "criteria": ["health check failure", "HALT/publication mismatch",
                     "migration postcondition mismatch", "schema equivalence mismatch"],
        "steps": ["pause schedule", "redeploy rollback image ff810f04",
                  "verify HALT and published count", "preserve additive schema",
                  "record incident and evidence"],
        "post_release_acceptance_evidence": ["healthz", "halt_readback",
                                             "published_count", "deployment_ids",
                                             "migration_versions", "runner_cycle_result"],
    })
    manifest["execution_authorized_by_this_document"] = False
    return manifest


def evaluate_hosted_acceptance(manifest: Mapping[str, Any]) -> dict[str, Any]:
    blockers: list[str] = []
    if not isinstance(manifest, Mapping):
        return {"ready": False, "blocked_reasons": ["MANIFEST_NOT_OBJECT"],
                "checks": {}, "production_mutation_allowed": False}
    if manifest.get("version") != VERSION:
        blockers.append("UNSUPPORTED_VERSION")
    candidate = manifest.get("candidate") or {}
    if not _sha(candidate.get("commit"), 40) or not _sha(candidate.get("tree"), 40):
        blockers.append("INVALID_CANDIDATE_COMMIT_OR_TREE")
    if not _sha(candidate.get("wheel_sha256"), 64) or candidate.get("wheel_verified") is not True:
        blockers.append("CANDIDATE_WHEEL_NOT_VERIFIED")
    if not candidate.get("operator_approval_reference"):
        blockers.append("MISSING_OPERATOR_APPROVAL_REFERENCE")
    baseline = manifest.get("production_baseline_readback") or {}
    if baseline.get("revision") != PRODUCTION_REVISION:
        blockers.append("PRODUCTION_BASELINE_REVISION_MISMATCH")
    if baseline.get("fresh_readback") is not True or not baseline.get("observed_at_utc"):
        blockers.append("FRESH_PRODUCTION_READBACK_REQUIRED")
    if baseline.get("halt_events") != 1 or baseline.get("enable_events") != 0:
        blockers.append("PRODUCTION_HALT_BASELINE_NOT_VERIFIED")
    if not isinstance(baseline.get("published_decisions"), int):
        blockers.append("PUBLISHED_DECISION_BASELINE_REQUIRED")
    if baseline.get("public_table_count") != 69:
        blockers.append("PUBLIC_TABLE_BASELINE_MISMATCH")
    for key in ("runner_deployment_id", "dashboard_deployment_id"):
        if not baseline.get(key):
            blockers.append(f"MISSING_{key.upper()}")
    auth = manifest.get("authorization") or {}
    for key in ("named_operator", "window_start_utc", "window_end_utc",
                "written_approval_reference"):
        if not auth.get(key):
            blockers.append(f"MISSING_AUTHORIZATION_FIELD:{key}")
    services = auth.get("services")
    if not isinstance(services, list) or not {"tennis-live-runner", "tennis-dashboard"} <= set(services):
        blockers.append("REQUIRED_SERVICES_NOT_NAMED")
    if auth.get("credential_rotation_allowed") is not False:
        blockers.append("CREDENTIAL_ROTATION_NOT_ALLOWED_UNDER_C72")
    if auth.get("production_policy_activation_allowed") is not False:
        blockers.append("POLICY_ACTIVATION_NOT_ALLOWED_UNDER_C72")
    plan = manifest.get("migration_plan") or {}
    if plan.get("ordered_migrations") != EXPECTED_MIGRATIONS:
        blockers.append("UNEXPECTED_MIGRATION_PLAN")
    for key in ("manifest_matches_candidate", "checksums_verified",
                "each_in_own_transaction", "runtime_only_objects_preserved"):
        if plan.get(key) is not True:
            blockers.append(f"MIGRATION_PLAN_GATE_FAILED:{key}")
    if plan.get("rollback_downgrade_planned") is not False:
        blockers.append("MIGRATION_DOWNGRADE_MUST_NOT_BE_PLANNED")
    backup = manifest.get("backup_custody") or {}
    if not _sha(backup.get("dump_sha256"), 64) or backup.get("dump_verified") is not True:
        blockers.append("BACKUP_DUMP_NOT_VERIFIED")
    if backup.get("restore_isolated_pg18") is not True:
        blockers.append("ISOLATED_RESTORE_NOT_VERIFIED")
    if backup.get("restored_tables") != 69 or backup.get("restored_sequences") != 48:
        blockers.append("RESTORED_SCHEMA_SEQUENCES_NOT_EQUAL")
    if backup.get("restored_halt_state") != "HALT_1_ENABLE_0":
        blockers.append("RESTORED_HALT_STATE_MISMATCH")
    if not isinstance(backup.get("restored_published_count"), int):
        blockers.append("RESTORED_PUBLISHED_COUNT_REQUIRED")
    for key in ("produced_by_non_deploying_party", "separate_key_custodian",
                "restored_by_second_party"):
        if backup.get(key) is not True:
            blockers.append(f"INDEPENDENT_CUSTODY_GATE_FAILED:{key}")
    if not backup.get("signed_receipt_reference"):
        blockers.append("INDEPENDENT_CUSTODY_SIGNED_RECEIPT_REQUIRED")
    seq = manifest.get("sequencing") or {}
    for key in ("runner_schedule_paused", "no_inflight_worker",
                "candidate_artifact_verified", "rollback_artifact_verified",
                "dashboard_health_check_planned", "credential_isolation_verified",
                "halt_before", "halt_after_required",
                "no_publication_after_halt_required"):
        if seq.get(key) is not True:
            blockers.append(f"SEQUENCING_GATE_FAILED:{key}")
    rollback = manifest.get("rollback") or {}
    if rollback.get("target_revision") != PRODUCTION_REVISION:
        blockers.append("ROLLBACK_TARGET_MISMATCH")
    for key in ("criteria", "steps", "post_release_acceptance_evidence"):
        if not isinstance(rollback.get(key), list) or not rollback.get(key):
            blockers.append(f"ROLLBACK_{key.upper()}_MISSING")
    if manifest.get("production_mutation_performed") is not False:
        blockers.append("DOCUMENT_MUST_NOT_REPORT_PRODUCTION_MUTATION")
    if manifest.get("execution_authorized_by_this_document") is not False:
        blockers.append("DOCUMENT_MUST_NOT_AUTHORIZE_EXECUTION")
    checks = {
        "candidate_artifact_verified": "CANDIDATE_WHEEL_NOT_VERIFIED" not in blockers,
        "production_baseline_fresh_and_halt": "FRESH_PRODUCTION_READBACK_REQUIRED" not in blockers
        and "PRODUCTION_HALT_BASELINE_NOT_VERIFIED" not in blockers,
        "migrations_compatible_and_ordered": "UNEXPECTED_MIGRATION_PLAN" not in blockers,
        "independent_backup_custody_verified": not any(
            item.startswith("INDEPENDENT_CUSTODY_GATE_FAILED") for item in blockers),
        "restart_sequence_contained": "SEQUENCING_GATE_FAILED:halt_before" not in blockers,
        "rollback_plan_present": not any(
            item.startswith("ROLLBACK_") for item in blockers),
        "no_policy_or_credential_change": "POLICY_ACTIVATION_NOT_ALLOWED_UNDER_C72" not in blockers
        and "CREDENTIAL_ROTATION_NOT_ALLOWED_UNDER_C72" not in blockers,
    }
    return {
        "ready": not blockers,
        "blocked_reasons": sorted(set(blockers)),
        "checks": checks,
        "production_mutation_allowed": False,
        "synthetic_control_only": manifest.get("status", "").startswith("SYNTHETIC"),
    }


__all__ = [
    "EXPECTED_MIGRATIONS",
    "PRODUCTION_REVISION",
    "VERSION",
    "evaluate_hosted_acceptance",
    "prepared_template",
    "synthetic_control_manifest",
]
