"""Capture the recovered development environment as a machine-readable record.

Read-only. Records the exact revision, Python/dependency versions, PostgreSQL
version and the settings that affect test behaviour, plus host capacity. Intended
to be regenerated on any rebuild so the environment claim is auditable.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

SETTINGS_OF_INTEREST = (
    "server_version", "port", "listen_addresses", "encoding", "lc_collate",
    "lc_ctype", "data_checksums", "wal_level", "fsync", "synchronous_commit",
    "full_page_writes", "shared_buffers", "max_connections", "timezone",
    "password_encryption", "standard_conforming_strings", "default_transaction_isolation",
)


def _run(args, cwd=None):
    try:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return None


def _psycopg_settings(dsn: str):
    try:
        import psycopg
    except ImportError:
        return {"error": "psycopg not installed"}
    if not dsn:
        return {"error": "no DSN supplied"}
    with psycopg.connect(dsn) as conn:
        rows = conn.execute(
            "SELECT name, setting, source FROM pg_settings WHERE name = ANY(%s)",
            (list(SETTINGS_OF_INTEREST),),
        ).fetchall()
        version = conn.execute("SHOW server_version").fetchone()[0]
        dbs = [r[0] for r in conn.execute(
            "SELECT datname FROM pg_database WHERE datistemplate = false ORDER BY 1").fetchall()]
    return {"server_version": version, "databases": dbs,
            "settings": {name: {"value": value, "source": source}
                         for name, value, source in rows}}


def _pip_freeze(python_exe: str):
    output = _run([python_exe, "-m", "pip", "freeze"])
    if not output:
        return []
    return [line for line in output.splitlines() if line.strip()]


def _disk(target: Path):
    usage = shutil.disk_usage(target)
    return {"total_gb": round(usage.total / 1e9, 1),
            "used_gb": round(usage.used / 1e9, 1),
            "free_gb": round(usage.free / 1e9, 1)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--out-json", required=True)
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args(argv)

    root = Path(args.repo).resolve()
    dsn = os.environ.get("TEST_POSTGRES_DSN") or os.environ.get("DATABASE_URL")
    report = {
        "generated_at_utc": subprocess.run(
            [sys.executable, "-c",
             "import datetime;print(datetime.datetime.now(datetime.UTC).isoformat())"],
            capture_output=True, text=True).stdout.strip(),
        "repository": {
            "path": str(root),
            "branch": _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=root),
            "commit": _run(["git", "rev-parse", "HEAD"], cwd=root),
            "tree": _run(["git", "rev-parse", "HEAD^{tree}"], cwd=root),
            "dirty": bool(_run(["git", "status", "--porcelain"], cwd=root)),
            "remote": _run(["git", "config", "--get", "remote.origin.url"], cwd=root),
            "core_autocrlf": _run(["git", "config", "--get", "core.autocrlf"], cwd=root),
        },
        "host": {
            "node": platform.node(),
            "os": platform.platform(),
            "machine": platform.machine(),
            "cpu_count_logical": os.cpu_count(),
            "python_implementation": platform.python_implementation(),
            "python_version": platform.python_version(),
            "python_executable": args.python,
            "disk_c": _disk(Path("C:/")),
        },
        "python_dependencies": _pip_freeze(args.python),
        "declared_dependencies": {
            "runtime": ["openpyxl>=3.1", "psycopg[binary]>=3.2", "xlrd>=2.0",
                        "fastapi>=0.110", "jinja2>=3.1", "uvicorn>=0.29", "requests>=2.32"],
            "dev": ["pytest>=8", "httpx2"],
            "requires_python": ">=3.11",
        },
        "postgresql": _psycopg_settings(dsn),
        "tooling": {
            name: _run([name, "--version"]) if shutil.which(name) else "absent"
            for name in ("git", "node", "docker", "psql", "wsl")
        },
    }
    Path(args.out_json).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8", newline="\n")
    print(f"wrote {args.out_json} (commit {report['repository']['commit']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
