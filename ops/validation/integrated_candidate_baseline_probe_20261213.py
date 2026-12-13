"""Integrated-candidate baseline probe.

Binds one exact development candidate and records the facts a reviewer needs to
reproduce it, without printing any secret value:

* git revision, tree hash, branch, clean/dirty state and commit time;
* dependency and interpreter versions plus the configuration file hashes;
* migration head, manifest hash and a database schema fingerprint;
* the actual Manager policy persisted in the database (public policy payload);
* named configuration references (presence only, never values);
* the separate production image and deployed revision;
* the rollback revision and its evidence;
* the exact test artifacts used for acceptance.

The probe is read-only and refuses a non-loopback DSN. It never calls a
provider, never writes and never retrieves a secret value.

Usage::

    python ops/validation/integrated_candidate_baseline_probe_20261213.py \
        --repo C:\\dev\\worktrees\\dec13-a2-authority \
        --dsn postgresql://postgres@127.0.0.1:55441/railway_restore \
        --deployments-json C:\\dev\\private-evidence\\execution_20261213\\railway_runner_deployments_20261213.json \
        --rollback-repo C:\\dev\\rc-dec11-rollback \
        --test-artifact C:\\dev\\private-evidence\\execution_20261213\\full_suite_0960388.log \
        --out C:\\dev\\private-evidence\\execution_20261214\\integrated_candidate_baseline_20261213.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import psycopg

VERSION = "INTEGRATED_CANDIDATE_BASELINE_PROBE_20261213_V1"
# Names only. Values are never read into the report.
CONFIG_REFERENCE_NAMES = (
    "DATABASE_URL",
    "TEST_POSTGRES_DSN",
    "TENNIS_PUBLICATION_RECOVERY_EPOCH",
    "TENNIS_PUBLICATION_ENABLED",
    "ODDSPAPI_API_KEY",
    "ODDSPAPI_BASE_URL",
    "RAILWAY_TOKEN",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
)
CONFIG_FILES = ("pyproject.toml", ".env.example", "railway.toml", "Procfile", "db/migrations/manifest.json")


def _run(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=False
    )
    return result.stdout.strip()


def _sha256(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _schema_fingerprint(conn) -> dict:
    columns = conn.execute(
        """
        SELECT table_name, column_name, data_type, is_nullable
        FROM information_schema.columns
        WHERE table_schema = 'public'
        ORDER BY table_name, ordinal_position
        """
    ).fetchall()
    payload = json.dumps(columns, sort_keys=True, separators=(",", ":"), default=str)
    counts = conn.execute(
        """
        SELECT
          (SELECT count(*) FROM information_schema.tables  WHERE table_schema='public' AND table_type='BASE TABLE'),
          (SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace WHERE n.nspname='public'),
          (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal),
          (SELECT count(*) FROM pg_indexes WHERE schemaname='public'),
          (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'),
          (SELECT count(*) FROM information_schema.views WHERE table_schema='public')
        """
    ).fetchone()
    return {
        "tables": counts[0],
        "constraints": counts[1],
        "triggers": counts[2],
        "indexes": counts[3],
        "functions": counts[4],
        "views": counts[5],
        "columns": len(columns),
        "schema_sha256": hashlib.sha256(payload.encode()).hexdigest(),
    }


def _manager_policy(conn) -> dict | None:
    row = conn.execute(
        """
        SELECT manager_policy_version_id, policy_key, policy_version,
               to_jsonb(v)::text
        FROM manager_policy_versions v
        ORDER BY manager_policy_version_id
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return None
    return {
        "manager_policy_version_id": row[0],
        "policy_key": row[1],
        "policy_version": row[2],
        "policy_sha256": hashlib.sha256(row[3].encode()).hexdigest(),
        "policy": json.loads(row[3]),
    }


def _deployment(path: Path | None) -> dict | None:
    if path is None or not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("deployments") or data.get("data") or []
    latest = next((d for d in data if d.get("status") == "SUCCESS"), None)
    if latest is None:
        return None
    meta = latest.get("meta", {})
    return {
        "deployment_id": latest.get("id"),
        "status": latest.get("status"),
        "created_at": latest.get("createdAt"),
        "commit": meta.get("commitHash"),
        "image_digest": meta.get("imageDigest"),
        "cron": meta.get("cronSchedule"),
        "branch": meta.get("branch"),
        "source_file": str(path),
        "source_sha256": _sha256(path),
    }


def _assert_loopback(dsn: str) -> None:
    from urllib.parse import urlsplit

    host = (urlsplit(dsn).hostname or "").lower()
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"baseline probe requires a loopback database, got host={host!r}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument("--dsn")
    parser.add_argument("--deployments-json")
    parser.add_argument("--rollback-repo")
    parser.add_argument("--test-artifact", action="append", default=[])
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    head = _run(repo, "rev-parse", "HEAD")
    tree = _run(repo, "rev-parse", "HEAD^{tree}")
    branch = _run(repo, "rev-parse", "--abbrev-ref", "HEAD")
    status = _run(repo, "status", "--porcelain")
    commit_time = _run(repo, "show", "-s", "--format=%cI", "HEAD")

    report: dict = {
        "version": VERSION,
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "candidate": {
            "revision": head,
            "tree": tree,
            "branch": branch,
            "working_tree_clean": status == "",
            "working_tree_changes": [line for line in status.splitlines() if line],
            "commit_time": commit_time,
        },
        "runtime": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "psycopg": getattr(psycopg, "__version__", None),
        },
        "configuration": {
            "files": {
                name: {"present": (repo / name).exists(), "sha256": _sha256(repo / name)}
                for name in CONFIG_FILES
            },
            "env_references_present": {
                name: bool(os.environ.get(name)) for name in CONFIG_REFERENCE_NAMES
            },
            "note": "Presence only; no configuration value is read or reported.",
        },
        "migrations": {},
        "schema": None,
        "manager_policy": None,
        "production": _deployment(Path(args.deployments_json) if args.deployments_json else None),
        "rollback": None,
        "test_artifacts": [
            {"path": str(Path(p)), "sha256": _sha256(Path(p)), "exists": Path(p).exists()}
            for p in args.test_artifact
        ],
    }

    manifest_path = repo / "db" / "migrations" / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = manifest.get("migrations", [])
        report["migrations"] = {
            "manifest_sha256": _sha256(manifest_path),
            "count": len(entries),
            "head": entries[-1] if entries else None,
        }

    if args.dsn:
        _assert_loopback(args.dsn)
        with psycopg.connect(args.dsn) as conn:
            report["schema"] = _schema_fingerprint(conn)
            report["manager_policy"] = _manager_policy(conn)
            report["database"] = conn.execute("SELECT current_database()").fetchone()[0]

    if args.rollback_repo:
        rollback = Path(args.rollback_repo).resolve()
        if (rollback / ".git").exists() or _run(rollback, "rev-parse", "HEAD"):
            report["rollback"] = {
                "path": str(rollback),
                "revision": _run(rollback, "rev-parse", "HEAD"),
                "branch": _run(rollback, "rev-parse", "--abbrev-ref", "HEAD"),
            }

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, sort_keys=True, default=str), encoding="utf-8")
    print(json.dumps({
        "revision": report["candidate"]["revision"],
        "tree": report["candidate"]["tree"],
        "clean": report["candidate"]["working_tree_clean"],
        "migration_head": report["migrations"].get("head", {}).get("version"),
        "schema_tables": (report["schema"] or {}).get("tables"),
        "manager_policy": (report["manager_policy"] or {}).get("policy_key"),
        "deployed_revision": (report["production"] or {}).get("commit"),
        "rollback_revision": (report["rollback"] or {}).get("revision"),
    }, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
