# Development environment recovery â€” 14 December 2026

Replacement-laptop rebuild of the Brazzy365 / sports-edge-tennis development
environment. Companion to `docs/recovery/RECOVERY_PROVENANCE_20261214.md`.

Nothing in this runbook touches production, and no production credential is used.

## 1. Host inventory

| Item | Value |
|---|---|
| OS | Windows 11 Home Single Language, 10.0.26300, x64 |
| CPU | AMD Ryzen 7 7445HS, 6 cores / 12 logical processors |
| RAM | 15.2 GB |
| Disk | 127.9 GB free of 475.8 GB on `C:` |
| Shell | Windows PowerShell 5.1 |

Tooling found on arrival:

| Tool | State |
|---|---|
| Git `2.56.1` (`C:\Program Files\Git`) | present |
| Python `3.13.14` (`%LOCALAPPDATA%\Programs\Python\Python313`) | present |
| Node `26.13.1` / npm, GitHub CLI `gh` (authenticated as `miiiigs`) | present |
| PostgreSQL (`psql`/`postgres`) | **absent** â€” installed, see Â§4 |
| Docker / Podman | **absent** â€” not installable here, see Â§7 |
| WSL | not installed |
| `uv`, `poetry`, `sqlite3`, `7z` | absent (not required) |

Elevation: the session is **not** administrator. That rules out MSI/service
installs, so PostgreSQL is run as a portable, user-owned, disposable cluster.

## 2. Repository

```
C:\Work\sports-edge-tennis
origin  https://github.com/miiiigs/sports-edge-tennis.git
branch  recovery/dec14-source-reconstruction   (recovered source, see provenance doc)
main    b6b7e506687172a0b08441bb006013d131a19fcd   (untouched)
```

Deliberately not on `main` and not on `release/dec11-integrated-candidate`.

## 3. Python

Pinned by `pyproject.toml` (`requires-python >= 3.11`). Python 3.13.14 is the
only interpreter installed and satisfies it.

```
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Resolved application dependency set (editable install of this repository):

| Package | Version |
|---|---|
| fastapi | 0.168.0 |
| starlette | 1.10.0 |
| uvicorn | 0.56.0 |
| psycopg / psycopg-binary | 3.3.10 |
| pydantic / pydantic-core | 2.14.4 / 2.50.5 |
| jinja2 | 3.1.6 |
| openpyxl | 3.1.5 |
| xlrd | 2.0.2 |
| requests | 2.34.2 |
| pytest | 9.2.0 |
| httpx2 / httpcore2 | 2.18.1 |

`httpx2` is the name pinned in `pyproject.toml`; it resolves and is installed as
declared. No dependency was upgraded or substituted.

Collection check on the recovered tree: **3 762 tests collected**, matching the
historical acceptance record's collected count.

## 4. PostgreSQL 18

Production parity target is PostgreSQL 18. The only route available without
elevation is the official EnterpriseDB 18.7 binary archive:

```
https://get.enterprisedb.com/postgresql/postgresql-18.7-1-windows-x64-binaries.zip
size 389 515 503
sha256 ead0bbc27fb678fa24dcf86b738981323042abd073c744103bf7f3aed23f9a33
```

Installed state:

```
C:\Work\_brazzy_recovery\pg\pgsql     binaries (18.7, x86_64-windows, msvc)
C:\Work\_brazzy_recovery\pg\data      cluster, initdb'd, NOT part of the repo
port        55441, listen_addresses = 127.0.0.1 only
encoding    UTF8, locale C
auth        scram-sha-256 for loopback
role        tennis_dev (superuser of this disposable cluster only)
database    tennis_test
```

`fsync`/`full_page_writes` are off because this cluster is disposable and exists
to reduce test wall-clock time; it holds no data that matters.

The credential was generated locally for this cluster and is stored outside the
repository at `C:\Work\_brazzy_recovery\env\test_db.env`. It is not a production
credential, is not committed, and is not derived from anything in the handover.

Start / stop:

```powershell
& C:\Work\_brazzy_recovery\pg\pgsql\bin\pg_ctl.exe -D C:\Work\_brazzy_recovery\pg\data -l C:\Work\_brazzy_recovery\pg\server.log -o "-p 55441" start
& C:\Work\_brazzy_recovery\pg\pgsql\bin\pg_ctl.exe -D C:\Work\_brazzy_recovery\pg\data stop
```

## 5. Database schema for tests

The suite reads `TEST_POSTGRES_DSN` (or `DATABASE_URL`) in `tests/conftest.py`
and builds the schema itself from `db/migrations/manifest.json`, including
migration `0030_source_stat_authority`. No historical rows are required: the
tests construct their own fixtures.

Migration head used: `0030_source_stat_authority`.

Because the populated production dump is unavailable (see provenance Â§5), no
historical production rows were restored. All development below is therefore
schema-and-fixture based; anything that would need historical production rows is
called out as a blocker rather than approximated.

### 5.1 Working-tree byte fidelity on Windows

Several tests hash **working-tree bytes** and compare them against frozen blob
digests (`tests/test_a1_evaluation_freeze_v1.py` and siblings). A default Windows
clone with `core.autocrlf=true` rewrites LF blobs to CRLF on checkout, so those
tests fail on a clean checkout even though nothing has changed.

Observed on this host before the fix:

```
docs/research/evidence/a1_selective_performance_20261126.json
  blob in HEAD        967fbc26579d8a33b351bb397ca40de063418217  (matches the frozen manifest)
  working tree         e5410c13075a538dd034f316ad0aa62f68754f57  (6 598 CRLF, 0 bare LF)
```

Fix applied to this clone only (no repository file changed):

```powershell
git config core.autocrlf false
# force a byte-faithful re-materialisation of every tracked file
git ls-files | ForEach-Object { if (Test-Path -LiteralPath $_) { Remove-Item -LiteralPath $_ -Force } }
git checkout-index -a -f
```

With `core.autocrlf=false`, working-tree bytes equal blob bytes for every path and
the frozen-digest tests are meaningful again. **Consequence to respect:** git will
no longer strip CRLF on `git add`, so a Windows editor writing CRLF would commit
CRLF. Keep the editor on LF, and check `git diff --stat` before committing. The
recovered tree hash is unaffected (`4a50719â€¦` either way, because the
reconstruction was staged from LF bytes).

## 6. Running the suite

```powershell
$env:TEST_POSTGRES_DSN = (Get-Content C:\Work\_brazzy_recovery\env\test_db.env).Split('=')[1]
$env:PYTHONPATH = "C:\Work\sports-edge-tennis\src"
.\.venv\Scripts\python.exe -m pytest tests -q
```

PostgreSQL-dependent modules skip cleanly (rather than fail) when
`TEST_POSTGRES_DSN` is unset, which is how the 140 skips in a DB-less run arise.

## 7. Docker

Not installed and not installable in this session: Docker Desktop requires WSL2
or Hyper-V, WSL is not present, and enabling either needs administrator rights
plus a reboot. The `docker` requirement is therefore **unmet**, logged as a
genuine environment gap. Nothing in the recovered tree or the executed tests
needs a container: PostgreSQL 18.7 is native, and every other dependency is
Python-level.

## 8. Executed test record

### 8.1 Targeted regression areas (real PostgreSQL 18.7)

30 modules covering the seven required areas â€” 419 passed, 0 failed, 0 skipped.

| Area | Modules |
|---|---|
| Agent 2 source authority | `test_source_revision_authority_postgres`, `test_source_stat_authority_round2_postgres`, `test_api_tennis_match_stats`, `test_api_tennis_stats_backfill`, `test_review_point_identity`, `test_brian_result_guard`, `test_reference_generation_guard`, `test_incremental_history_delta_guard` |
| Bookmaker acquisition and pricing | `test_preissue_acquisition`, `test_live_odds_postgres`, `test_price_slate`, `test_approved_preissue_collection`, `test_preissue_odds_full_slate_dryrun`, `test_oddspapi_tennis_provider`, `test_pinnapi_production_regressions`, `test_type_b_price_dispersion` |
| Degraded-mode continuity | `test_live_orchestration`, `test_live_batch_partial_recovery` |
| Manager decisions | `test_strict_consensus`, `test_six_way_manager_comparison`, `test_manager_consensus_layer`, `test_veto_v1`, `test_veto_staking` |
| Australian Open format | `test_ao_2027_format_readiness`, `test_ao_2027_evidence_conflicts` |
| Publication safeguards | `test_final_bet_publication`, `test_publication_control`, `test_publication_halt_verification` |
| Settlement and private delivery | `test_settlement_postgres`, `test_settlement_schedule`, `test_pick_lifecycle_contract`, `test_work_product_receipts_postgres` |

### 8.2 Australian Open end-to-end private operational acceptance

`ops/validation/ao_integrated_acceptance_20261213.py` run against the isolated
PostgreSQL 18.7 rehearsal database (`tennis_rehearsal`, loopback only, its own
schema built from the migration manifest).

| Case | Result |
|---|---|
| `consensus` | `GENUINE_MANAGER_CONSENSUS`; A2 best-of-five probability 0.861890; decision persisted; exactly one published row at `2026-11-25T11:00:00+08:00`; settlement `WON`, second settlement insert = 0 / 1 existing (idempotent) |
| `abstention` | `GENUINE_MANAGER_ABSTENTION`, status `NO_BET`; 0 decision rows, 0 publications; a BET under the `NO_BET` parent refused by the database guard |
| `halt` | `HALT_ROLLBACK_OF_WOULD_PUBLISH`; a genuine `CONSENSUS` decision under HALT raised and rolled back; 0 published rows |

Raw reports: `ao_acceptance/{consensus,abstention,halt}.json` retained with this
recovery.

### 8.3 Findings raised against supplied evidence (not our code)

Brian's own 12 December review kit (`run_checks.py`) fails its
`independent_source_guard_challenge` lane on this host: 13/14 pass,
`test_timestamp_valid_stale_bytecode_is_ignored_by_new_worker` fails.

Root cause established: the test constructs an equal-byte-length stale-source
condition with `Path.write_text`, which on Windows translates `\n` to `\r\n`.
`OLD` has 2 newlines and `NEW` has 5, so the two files end up different lengths on
disk (measured: 6 logical bytes became 9). Python's timestamp-PYC validation then
sees a size mismatch, recompiles, and the simulated stale-bytecode condition never
materialises. It is a Windows text-mode artifact in the supplied test, not a
defect in this repository and not a recovery failure.

### 8.4 New development delivered in this cycle

`src/sports_edge_tennis/validation/isolated_delivery_sink.py` â€” the isolated,
offline delivery sink the January pilot operating plan requires
("same fixture, issue, offer and settlement identifiers across dashboard and
Telegram; isolated delivery sink for synthetic cases").

- no network I/O, no token, cannot reach a real chat â€” proven by a test that makes
  `socket.socket` raise;
- idempotent per `(fixture_id, decision_id)`: a repeat delivery returns the same
  message id and writes nothing;
- conflicting bytes for an already-delivered case raise instead of overwriting;
- unknown identifiers are refused rather than silently dropped, so identifier
  parity with the dashboard cannot drift;
- the returned receipt is a ready-made evidence string for
  `forward_evidence_outbox.confirm_delivery`.

Covered by `tests/test_isolated_delivery_sink.py` (18 tests). It is additive and
wired into nothing: no runner, publisher or production path calls it.

### 8.5 Full suite on the recovered baseline (`86f11dbd`)

`1 failed, 3779 passed in 1227.76s (0:20:27)`, 3 780 collected, 0 skipped.
The single failure was a real defect that the historical skip had hidden: on the
original host this rehearsal was skipped because loopback authenticated with
`trust`; here it uses SCRAM, so `verify_scram_login` was exercised on the negative
path and raised instead of returning `False`. Fixed in `a044ad64`.

The historical record (3 761 passed, 1 skipped, 0 failed on `0b2df3b`) is
preserved as history and is not a substitute for these runs.

### 8.6 Final acceptance on the accepted revision (`aef96bce`)

`3816 passed, 1 warning in 1463.78s (0:24:23)`, 0 failed, 0 skipped. The warning is
the harness isolation guard firing once on its own destructive control. Log:
`full_suite_ACCEPTED_aef96bce.log`.
