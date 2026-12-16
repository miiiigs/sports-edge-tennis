"""Build the consolidated private handover ZIP and its SHA-256 attestation.

Inputs: the repository at HEAD, the recovery evidence directory, and the test log
directory. Output: one ZIP containing the exported source, the recovery/operations
documents, the executed evidence and the acceptance logs, plus an internal
SHA256SUMS.txt and manifest.json.

Nothing is uploaded or published: the ZIP is written to a caller-supplied path.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import zipfile
from datetime import UTC, datetime
from pathlib import Path

SOURCE_PATHS = ("src", "tests", "db", "ops", "Procfile", "pyproject.toml",
                "railway.toml", "README.md")

DOCUMENTS = (
    "docs/recovery/RECOVERY_PROVENANCE_20261214.md",
    "docs/recovery/ENVIRONMENT_SNAPSHOT_20261214.json",
    "docs/operations/DEV_ENVIRONMENT_RECOVERY_20261214.md",
    "docs/operations/HANDOVER_20261214_RECOVERED_INTEGRATED.md",
    "docs/operations/REMAINING_EXTERNAL_REQUIREMENTS_20261214.md",
    "docs/research/DEC18_FROZEN_MODEL_COMPARISON_20261214.md",
    "docs/operations/HOSTED_RELEASE_PROCEDURE_20261214.md",
    "docs/operations/SECURITY_ROTATION_READINESS_20261214.md",
    "docs/operations/FORWARD_BOOKMAKER_VERIFICATION_PLAN_20261214.md",
    "ops/validation/patches/brian_capture_guard_windows_newline_20261214.patch",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          check=True).stdout.strip()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--evidence", required=True,
                        help="directory holding journey.json, ao_acceptance/, etc.")
    parser.add_argument("--logs", required=True, help="directory holding suite logs")
    parser.add_argument("--rc", required=True, help="release-candidate directory")
    parser.add_argument("--stage", required=True, help="staging directory (recreated)")
    parser.add_argument("--out", required=True, help="output ZIP path")
    args = parser.parse_args(argv)

    root = Path(args.repo).resolve()
    stage = Path(args.stage)
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "source").mkdir(parents=True)
    (stage / "documents").mkdir()
    (stage / "evidence").mkdir()
    (stage / "logs").mkdir()
    (stage / "release").mkdir()

    revision = git(root, "rev-parse", "HEAD")
    tree = git(root, "rev-parse", "HEAD^{tree}")
    short = revision[:10]
    source_zip = stage / "source" / f"brazzy365-source-{short}.zip"
    subprocess.run(["git", "archive", "--format=zip", f"--output={source_zip}",
                    "HEAD", *SOURCE_PATHS], cwd=root, check=True)

    for rel in DOCUMENTS:
        target = stage / "documents" / Path(rel).name
        shutil.copy2(root / rel, target)

    evidence = Path(args.evidence)
    for name in ("journey.json", "multi_fixture.json", "acq_rehearsal.json", "export_reconciliation.json",
                 "dec18_comparison.json", "graph_report_replayed.json",
                 "env_snapshot.json"):
        candidate = evidence / name
        if candidate.exists():
            shutil.copy2(candidate, stage / "evidence" / name)
    ao = evidence / "ao_acceptance"
    if ao.exists():
        shutil.copytree(ao, stage / "evidence" / "ao_acceptance")

    logs = Path(args.logs)
    for log in sorted(logs.glob("full_suite_*.log")):
        shutil.copy2(log, stage / "logs" / log.name)

    rc = Path(args.rc)
    if (rc / "attestation.json").exists():
        shutil.copy2(rc / "attestation.json", stage / "release" / "attestation.json")
    wheels = list((rc / "dist").glob("*.whl")) if (rc / "dist").exists() else []
    for wheel in wheels:
        shutil.copy2(wheel, stage / "release" / wheel.name)

    members = sorted(p for p in stage.rglob("*") if p.is_file())
    sums = []
    for member in members:
        sums.append(f"{sha256(member)}  {member.relative_to(stage).as_posix()}")
    (stage / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8",
                                          newline="\n")

    manifest = {
        "schema": "brazzy365_handover_v1",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "revision": revision,
        "tree": tree,
        "branch": git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "remote": git(root, "config", "--get", "remote.origin.url"),
        "pushed": False,
        "production": {"revision": "ff810f04d725fe7c98ddf246c6e847ad29778d84",
                       "halt": True, "deployed_revision_unchanged": True},
        "original_private_revision": "0b2df3be40dc77c8affb5f3c185e84ebb5022772",
        "original_private_tree": "42fe4a756bb4dd6d2183a2a3efcf0c58e23649fe",
        "reconstruction_commit": "350f3fac",
        "source_export_sha256": sha256(source_zip),
        "files": [m.relative_to(stage).as_posix() for m in members],
    }
    (stage / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n",
                                         encoding="utf-8", newline="\n")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
        for member in sorted(stage.rglob("*")):
            if member.is_file():
                bundle.write(member, member.relative_to(stage).as_posix())

    result = {
        "path": str(out),
        "bytes": out.stat().st_size,
        "sha256": sha256(out),
        "revision": revision,
        "tree": tree,
        "members": len([p for p in stage.rglob("*") if p.is_file()]),
        "source_export_sha256": manifest["source_export_sha256"],
    }
    print(json.dumps(result, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
