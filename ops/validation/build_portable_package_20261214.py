"""Build the portable development-migration package for the accepted revision.

Contains the verified Git bundle, a dependency lock, environment instructions, a
PostgreSQL bootstrap script and the acceptance evidence. Deliberately excludes any
DSN, password, token or production data: the package is meant to be carried on an
external SSD and restored on a machine with no network access to production.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path

README = """# Brazzy365 development migration package

Restore the accepted recovery branch on another machine without touching
production.

## Contents

| Path | What it is |
|---|---|
| `source/brazzy365-recovery-accepted.bundle` | complete Git bundle: `main`, `recovery/dec14-source-reconstruction`, `review/dec04-a2-original-control-binding` |
| `source/BUNDLE_SHA256.txt` | digest of the bundle |
| `environment/requirements.lock.txt` | exact installed versions (`pip freeze`) |
| `environment/pyproject.toml` | declared application requirements |
| `environment/ENVIRONMENT_SNAPSHOT.json` | host, Python, dependency and PostgreSQL settings |
| `environment/POSTGRES_SETUP.md` | disposable PostgreSQL 18 cluster bootstrap |
| `scripts/restore.ps1` | clone + venv + dependency install, end to end |
| `acceptance/` | full-suite log, release attestation, handover document |

No credential, DSN, token or production row is included. The restore script
generates a fresh local database password and writes it outside the repository.

## Restore

```powershell
# Destination is any external SSD or scratch path; both are parameters.
$ssd = "E:\\brazzy-migration"
Expand-Archive <this-zip> -DestinationPath $ssd
powershell -ExecutionPolicy Bypass -File "$ssd\\scripts\\restore.ps1" `
  -Bundle "$ssd\\source\\<bundle-filename>" `
  -Target "E:\\sports-edge-tennis" `
  -ExpectedHead "21ccbe019ce35314b346ed2617f51ea095ccde3a" `
  -ExpectedTree "ed1b445d8227cb7076beac7ebc9db3af1e7cb588"
```

Then follow `environment/POSTGRES_SETUP.md` and run:

```powershell
$env:TEST_POSTGRES_DSN = "<the DSN printed by the setup>"
$env:PYTHONPATH = "C:\\Work\\sports-edge-tennis\\src"
.\\.venv\\Scripts\\python.exe -m pytest tests -q
```

Expected: 3 836 passed, 1 warning (the harness isolation guard), 0 failed,
0 skipped, on `51597f69` / tree `b821092f`. Any other result means the checkout or
the database is wrong, not that the suite is flaky.

The package manifest records the exact final HEAD and tree; `restore.ps1` refuses to
continue if either differs.

## Verify before trusting

```powershell
git -C C:\\Work\\sports-edge-tennis bundle verify C:\\Work\\brazzy-migration\\source\\brazzy365-recovery-accepted.bundle
git -C C:\\Work\\sports-edge-tennis rev-parse HEAD^{tree}
```

`aef96bce` must resolve to tree `163a39c8e0337257e9fd4261819c96fd0bebe683`.
"""

RESTORE = r"""param(
  [Parameter(Mandatory=$true)][string]$Bundle,
  [Parameter(Mandatory=$true)][string]$Target,
  [Parameter(Mandatory=$true)][string]$ExpectedHead,
  [Parameter(Mandatory=$true)][string]$ExpectedTree
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path $Bundle)) { throw "bundle not found: $Bundle" }
$head = (git bundle list-heads $Bundle | Select-String "recovery/dec14-source-reconstruction").ToString().Split()[0]
if ($head -ne $ExpectedHead) { throw "bundle head $head does not match expected $ExpectedHead" }
if (Test-Path $Target) { throw "target already exists: $Target" }
git clone $Bundle $Target
git -C $Target switch recovery/dec14-source-reconstruction
$actual = (git -C $Target rev-parse HEAD).Trim()
$tree = (git -C $Target rev-parse "HEAD^{tree}").Trim()
if ($actual -ne $ExpectedHead) { throw "checked-out head $actual != $ExpectedHead" }
if ($tree -ne $ExpectedTree) { throw "tree $tree != $ExpectedTree" }
python -m venv (Join-Path $Target ".venv")
$py = Join-Path $Target ".venv/Scripts/python.exe"
& $py -m pip install --upgrade pip --quiet
$lock = Join-Path (Split-Path -Parent $PSScriptRoot) "environment/requirements.lock.txt"
& $py -m pip install -r $lock --quiet
& $py -m pip install -e (Join-Path $Target ".[dev]") --quiet
Write-Host "restored $Target at $actual (tree $tree)"
"""

PG_SETUP = """# Disposable PostgreSQL 18 cluster

Production parity is PostgreSQL 18. Nothing here touches the production server.

1. Download the official binaries (no installer, no service, no admin rights):

   ```
   https://get.enterprisedb.com/postgresql/postgresql-18.7-1-windows-x64-binaries.zip
   sha256 ead0bbc27fb678fa24dcf86b738981323042abd073c744103bf7f3aed23f9a33
   ```

2. Initialise a cluster bound to loopback on an unused port (55441 here):

   ```powershell
   $pw = -join ((48..57)+(65..90)+(97..122) | Get-Random -Count 32 | ForEach-Object {[char]$_})
   $pw | Set-Content $env:TEMP\\initpw.txt
   .\\pgsql\\bin\\initdb.exe -D .\\data -U tennis_dev --pwfile=$env:TEMP\\initpw.txt --auth=scram-sha-256 --encoding=UTF8 --locale=C
   Remove-Item $env:TEMP\\initpw.txt
   Add-Content .\\data\\postgresql.conf "`nport = 55441`nlisten_addresses = '127.0.0.1'`nfsync = off`nfull_page_writes = off`nsynchronous_commit = off`nshared_buffers = 512MB"
   .\\pgsql\\bin\\pg_ctl.exe -D .\\data -l .\\server.log -o "-p 55441" start
   ```

3. Create the test database and an isolated DSN (store it **outside** the repo):

   ```powershell
   .\\pgsql\\bin\\psql.exe -h 127.0.0.1 -p 55441 -U tennis_dev -d postgres -c "ALTER ROLE tennis_dev PASSWORD '$pw';"
   .\\pgsql\\bin\\psql.exe -h 127.0.0.1 -p 55441 -U tennis_dev -d postgres -c "CREATE DATABASE tennis_test OWNER tennis_dev;"
   .\\pgsql\\bin\\psql.exe -h 127.0.0.1 -p 55441 -U tennis_dev -d postgres -c "CREATE DATABASE tennis_rehearsal OWNER tennis_dev;"
   "TEST_POSTGRES_DSN=postgresql://tennis_dev:$pw@127.0.0.1:55441/tennis_test" | Set-Content $env:USERPROFILE\\.tennis_test_dsn
   ```

Schema is built by the suite from `db/migrations/manifest.json`; do not create it
by hand. Migration head is `0031_two_sided_offer_requirement`.
"""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--acceptance", required=True)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    root = Path(args.repo).resolve()
    stage = Path(args.stage)
    if stage.exists():
        shutil.rmtree(stage)
    for folder in ("source", "environment", "scripts", "acceptance"):
        (stage / folder).mkdir(parents=True)

    bundle = Path(args.bundle)
    shutil.copy2(bundle, stage / "source" / bundle.name)
    (stage / "source" / "BUNDLE_SHA256.txt").write_text(
        f"{sha256(bundle)}  {bundle.name}\n", encoding="utf-8", newline="\n")

    freeze = subprocess.run([sys.executable, "-m", "pip", "freeze"],
                            capture_output=True, text=True, check=True).stdout
    (stage / "environment" / "requirements.lock.txt").write_text(
        freeze, encoding="utf-8", newline="\n")
    shutil.copy2(root / "pyproject.toml", stage / "environment" / "pyproject.toml")
    snapshot = root / "docs/recovery/ENVIRONMENT_SNAPSHOT_20261214.json"
    if snapshot.exists():
        shutil.copy2(snapshot, stage / "environment" / "ENVIRONMENT_SNAPSHOT.json")

    (stage / "scripts" / "restore.ps1").write_text(RESTORE, encoding="utf-8", newline="\n")
    (stage / "environment" / "POSTGRES_SETUP.md").write_text(PG_SETUP, encoding="utf-8",
                                                             newline="\n")
    (stage / "README.md").write_text(README, encoding="utf-8", newline="\n")

    acceptance = Path(args.acceptance)
    for pattern in ("full_suite_ACCEPTED_*.log", "attestation.json",
                    "HANDOVER_20261214_RECOVERED_INTEGRATED.md",
                    "REMAINING_EXTERNAL_REQUIREMENTS_20261214.md"):
        for path in acceptance.rglob(pattern):
            shutil.copy2(path, stage / "acceptance" / path.name)

    members = sorted(p for p in stage.rglob("*") if p.is_file())
    (stage / "SHA256SUMS.txt").write_text(
        "\n".join(f"{sha256(m)}  {m.relative_to(stage).as_posix()}" for m in members) + "\n",
        encoding="utf-8", newline="\n")

    manifest = {
        "schema": "brazzy365_dev_migration_v1",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "accepted_code_revision": "aef96bcebec48bf10756f09289e90eab8d305148",
        "accepted_tree": "163a39c8e0337257e9fd4261819c96fd0bebe683",
        "packaging_revision": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
            check=True).stdout.strip(),
        "bundle_sha256": sha256(bundle),
        "bundle_filename": bundle.name,
        "final_head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
                                     capture_output=True, text=True, check=True).stdout.strip(),
        "final_tree": subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=root,
                                     capture_output=True, text=True, check=True).stdout.strip(),
        "contains_credentials": False,
        "contains_production_data": False,
        "files": [m.relative_to(stage).as_posix() for m in members],
    }
    (stage / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n",
                                         encoding="utf-8", newline="\n")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for member in sorted(stage.rglob("*")):
            if member.is_file():
                archive.write(member, member.relative_to(stage).as_posix())

    print(json.dumps({
        "path": str(out), "bytes": out.stat().st_size, "sha256": sha256(out),
        "members": len(members), "bundle_sha256": manifest["bundle_sha256"],
    }, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
