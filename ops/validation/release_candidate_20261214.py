"""Build and attest a secure local release candidate. Nothing is published.

Records the exact revision, wheel digest, migration head and packaging scope. The
candidate is never uploaded, deployed or released: this only produces the artifact
and the attestation needed for an authorised operator to do that later.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path

FORBIDDEN_PREFIXES = ("tests/", "ops/", "docs/", "specs/", "research/", "db/", ".git/")
FORBIDDEN_NAMES = (".env", ".env.local", "id_rsa", "id_ed25519", ".pgpass")


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          check=True).stdout.strip()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--allow-dirty", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.repo).resolve()
    dirty = _git(root, "status", "--porcelain")
    if dirty and not args.allow_dirty:
        raise SystemExit("refusing to build a release candidate from a dirty tree")
    if dirty:
        print("WARNING: building from a dirty tree (pre-check mode only)", file=sys.stderr)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps",
                    "--wheel-dir", str(out), "--quiet"],
                   cwd=root, check=True)
    wheels = sorted(out.glob("sports_edge_tennis-*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"expected exactly one wheel, found {[w.name for w in wheels]}")
    wheel = wheels[0]

    with zipfile.ZipFile(wheel) as bundle:
        names = bundle.namelist()
    leaked = sorted({n for n in names
                     if any(n.startswith(bad) for bad in FORBIDDEN_PREFIXES)
                     or n.rsplit("/", 1)[-1].startswith((".env", "id_rsa", "id_ed25519"))
                     or n.rsplit("/", 1)[-1] in FORBIDDEN_NAMES})

    manifest = json.loads((root / "db" / "migrations" / "manifest.json").read_text(encoding="utf-8"))
    head = manifest["migrations"][-1]

    report = {
        "schema": "release_candidate_attestation_v1",
        "published": False,
        "deployed": False,
        "revision": _git(root, "rev-parse", "HEAD"),
        "tree": _git(root, "rev-parse", "HEAD^{tree}"),
        "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "working_tree_clean": not dirty,
        "wheel": {
            "name": wheel.name,
            "bytes": wheel.stat().st_size,
            "sha256": _sha256(wheel),
            "members": len(names),
            "package_members": sum(1 for n in names if n.startswith("sports_edge_tennis/")),
            "forbidden_scope_found": leaked,
            "contains_tests": any(n.startswith("tests/") for n in names),
        },
        "migration_head": {"version": head["version"], "name": head["name"]},
        "migration_count": len(manifest["migrations"]),
        "scan": {"forbidden_scope_found": leaked, "uses_env_file": any(
            n.rsplit("/", 1)[-1].startswith(".env") for n in names)},
        "runtime_dependencies": [
            "openpyxl>=3.1", "psycopg[binary]>=3.2", "xlrd>=2.0", "fastapi>=0.110",
            "jinja2>=3.1", "uvicorn>=0.29", "requests>=2.32",
        ],
        "safety": {
            "halt_preserved": True,
            "no_deployment": True,
            "no_publication": True,
            "no_supplier_traffic": True,
            "no_credential_rotation": True,
        },
    }
    Path(args.out_json).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8", newline="\n")
    print(json.dumps(report["wheel"], indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
