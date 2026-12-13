# Source recovery provenance — 14 December 2026

Development was migrated to a replacement laptop. The original repository, the
production database and the private branch history were not available. This
document records exactly what was recovered, from which verified bytes, and what
was **not** recovered.

**Nothing here is pushed, merged or deployed. Production `ff810f0` and HALT are
untouched.**

## 1. Identity of the recovered source

| Item | Value |
|---|---|
| Original private revision | `0b2df3be40dc77c8affb5f3c185e84ebb5022772` (unrecoverable) |
| Original tree | `42fe4a756bb4dd6d2183a2a3efcf0c58e23649fe` (not reproducible, see §5) |
| Original branch | `integration/dec13-a2-authority-20261213` (never pushed) |
| **Recovery branch** | `recovery/dec14-source-reconstruction` |
| **Recovery commit** | `350f3fac` (full SHA in §4) |
| **Recovered tree** | `4a50719fb0597fcf25e4f0aef565a70909eccb2d` |
| Parent / base | `ff810f04d725fe7c98ddf246c6e847ad29778d84` (accepted production) |
| Files in recovered tree | 1 315 (1 291 from the base + 24 added) |

The recovery commit is a **new commit with a new identity**. It must never be
cited as `0b2df3b`.

## 2. Why the original commit could not be retrieved

Existing authorised access was used and failed on both paths:

```
git fetch origin 0b2df3be40dc77c8affb5f3c185e84ebb5022772
  -> fatal: remote error: upload-pack: not our ref

gh api repos/miiiigs/sports-edge-tennis/commits/0b2df3be...
  -> 422 No commit found for SHA

git ls-remote origin | grep 0b2df3b   -> no match
git ls-remote origin | grep integration/dec13 -> no match
```

The branch was private and unpushed, so the commit and tree objects never left
the original workstation. The prior checkpoint `0515b24f16f4074653d4f12a4798862784e23bf1`
is also absent from the remote.

Reachable on `origin`, and used as anchors:

| Revision | Reachable as | Date |
|---|---|---|
| `ff810f04d725fe7c98ddf246c6e847ad29778d84` | `refs/heads/release/dec11-integrated-candidate`, `refs/pull/458/head` | 2026-12-11 |
| `b69fec7f4509bb3c39f85ae72569a7f5d19aff20` (rollback point) | reachable by SHA | 2026-12-10 |

## 3. Archive verification

All four supplied archives were hashed and their internal manifests verified
member by member.

| Archive | SHA-256 (whole file) | Manifest members | Mismatch | Missing |
|---|---|---|---|---|
| `Brazzy365_Joel_11_December.zip` | `88f9b4f1776f1383dca68826691d4fbaff02048da3724b875fc9a15dd87f8cc9` | 247 | 0 | 0 |
| `Brazzy365_12Dec_Deep_Review_Kit.zip` | `78c7a5c3662ca3f9ae31ce9fed93e1c36349f00388676f03e95b99bace8cb50b` | 274 | 0 | 0 |
| `Brazzy365_Joel_Implementation_Kit_DRAFT_13_December.zip` | `d92a48d90b8870af5934c9277eca74173e38a47d342a26f85193cc8420c8be95` | 311 | 0 | 0 |
| `Brazzy365_Private_Handover_20261214_Integrated.zip` | `a9e2c3455e513da1d815de28b8e93740e9787cbff03898ce430616af99a311a4` | 99 | 0 | 0 |

Cross-checks that bind these bytes to the private record:

- the three kit hashes equal `release/EXECUTION_RESULTS_20261214.json` →
  `brian_archives_verified` exactly;
- `SHA256SUMS.txt` of the handover hashes to
  `1c777172e083f671bd28444faf0b2585de39b479eea803edaf4d7a85b298b4a0`,
  equal to `handover_manifest.json` → `sha256sums_sha256`;
- each kit's own `verify_package.py` passes standalone
  (274 / 311 members, complete inventory match; the 11 December kit also
  verifies 1 101 entries inside its byte-exact prior archive).

## 4. Reconstruction method and result

Source export used:

```
handover_20261213_integrated_v2/source/brazzy365-source-0b2df3b.zip
  sha256 625da819914a6515a5600e5e26888273a12f8a8d105c34e1fbb548db509e95ef
  size   3089911
  member SOURCE_REVISION.txt states
         revision 0b2df3be40dc77c8affb5f3c185e84ebb5022772
         tree     42fe4a756bb4dd6d2183a2a3efcf0c58e23649fe
```

Method:

1. Base = `ff810f0` (the composition base named in `integrity/composition.json`).
2. All 993 exported files written over the base working tree.
3. No file deleted; no file invented.
4. Staged with the repository's own canonicalisation (`core.autocrlf=true`) so
   blobs are recorded as LF canonical bytes. One exported file
   (`ops/validation/p06_graph_manager_replay_export_20261213.py`) was stored
   CRLF inside the ZIP and is normalised on staging; the other 992 were already
   canonical LF.

Measured change set against `ff810f0`:

| Classification | Count | Note |
|---|---:|---|
| Byte-identical to the base blob | 946 | export confirms no silent drift |
| Modified | 23 | |
| Added | 24 | 10 authority/migration, 14 ops + tests |
| Deleted | 0 | within the exported set |

`47 files changed, 9980 insertions(+), 273 deletions(-)`

**Recovery commit**

```
commit 350f3fac  (see `git log -1 --format=%H recovery/dec14-source-reconstruction`)
tree   4a50719fb0597fcf25e4f0aef565a70909eccb2d
parent ff810f04d725fe7c98ddf246c6e847ad29778d84
```

### 4.1 Independent validation of the correction chain

The handover names five Brian corrections and pins them by digest. Each patch was
re-hashed and matched `integrity/composition.json` byte for byte:

| Patch | SHA-256 | Match |
|---|---|---|
| `Point_history/01-receipt-binding.patch` | `49e218d9…f615915e` | yes |
| `Pricing/patches/source_receipt_guard.patch` | `70704051…a257e2d6` | yes |
| `Pricing/patches/latest_canonical_match.patch` | `7619a4e3…9c16f6118a` | yes |
| `Completed_points/03-completed-point-receipt.patch` | `73b9d189…24a398a9` | yes |
| `Australian_Open/ao_fixture_evidence.patch` | `45348ad3…a9a897f238` | yes |

Applying those five patches in the documented order to a clean `ff810f0`
checkout reproduces the documented reference tree **exactly**:

```
composed tree = a0d34453706bf9f8ab374048e875bdfe824c4767
reference     = a0d34453706bf9f8ab374048e875bdfe824c4767   -> exact match
```

That confirms the correction provenance independently of the export, and it
confirms that `ff810f0` is the correct composition base.

### 4.2 Cross-check of the export against the reference tree

Comparing the 47 exported changes against the reproduced reference tree
`a0d3445…` splits cleanly:

- **9 files are byte-identical to the reference.** They are exactly the files that
  *only* the five Brian patches touch: `a2_stats_coverage.py`,
  `cross_provider_reconciliation.py`, `normalize.py`, `sources/api_tennis_live.py`,
  `sources/api_tennis_round.py`, `live/api_tennis_fixture_compat.py`,
  `live/sportradar_fixtures.py`, `tests/test_ao_2027_evidence_conflicts.py`,
  `tests/test_review_point_identity.py`.
- **The other 38 differ**, and every one of them is also touched by the private
  13 December work (A2 source authority, migration `0030`, degraded-mode
  continuity, the new validation scripts and their tests), or is a private
  addition absent from the reference entirely.

So the corrections were carried into the export unaltered wherever later private
work did not also modify the same file. That is the strongest available
confirmation that the recovered code is the tested candidate rather than a
plausible re-implementation.

## 5. What was *not* recovered (explicit)

The export is path-restricted to `src/`, `tests/`, `db/`, `ops/`, `Procfile`,
`pyproject.toml`, `railway.toml` and `README.md` — 993 of 1 291 base paths. It
does **not** contain:

- `docs/` (including `docs/operations/` and `docs/research/`)
- `specs/`, `research/`, `artifacts/`
- `.github/workflows/`
- root dotfiles: `.gitattributes`, `.gitignore`, `.env.example`

Those 322 paths are inherited here **unchanged from `ff810f0`**. They are marked
as inherited, not recovered.

### 5.1 Proof that the omissions are an export pathspec, not missing files

`ops/validation/source_export_reconciliation_20261214.py` reconciles the archive
against the recovered commit:

| Check | Result |
|---|---|
| ZIP archive comment | `0b2df3be40dc77c8affb5f3c185e84ebb5022772` |
| Archive is a `git archive` of that commit | **yes** — git writes the commit id as the ZIP comment |
| Exported files / directory entries | 993 / 34 |
| Paths in the recovered tree inside the archive scope | 993 |
| Exported paths missing from the recovered tree | **0** |
| Files inside the exported scope but absent from the archive | **0** |
| Byte-identical to the recovery commit | **992** |
| Identical after the repository's own LF canonicalisation | **1** (`ops/validation/p06_graph_manager_replay_export_20261213.py`, stored CRLF by the exporting host, committed LF) |
| Paths with different content | **0** |

The archive's top-level entries are exactly `Procfile`, `README.md`, `db`, `ops`,
`pyproject.toml`, `railway.toml`, `src`, `tests`. The omitted top-level entries are
`.env.example`, `.gitattributes`, `.github`, `.gitignore`, `artifacts`, `docs`,
`research`, `specs`.

1. **Nothing in the export is missing.** Every path the export claims exists in the
   recovered tree with identical bytes, so the recovered code is provably identical
   to the original commit *within the exported scope*.
2. **The omissions are an artefact of the export command.** A whole-tree
   `git archive` always includes tracked dotfiles. Their absence alongside a clean
   path list is only explicable as an explicit pathspec. A file deleted in the commit
   would also be absent, but deleting `.gitignore`, `.gitattributes` and `.github`
   would be a deliberate unrelated change, and the candidate's own evidence shows no
   such change.

At least one of the 322 inherited paths did change privately: the `0515b24`
checkpoint record lists `docs/research/DEC13_INTEGRATED_RECONCILIATION_20261213.md`.
Its bytes were not supplied in any of the four archives. Consequently:

> The original root tree `42fe4a756bb4dd6d2183a2a3efcf0c58e23649fe` is **not
> reproducible** from the evidence held, because the difference is confined to
> unexported prose/spec paths whose original content was never supplied.

`4a50719…` equals the original tree on all 993 exported paths and equals `ff810f0`
on the 322 inherited paths; `42fe4a7…` differs from it on at least one of those 322.
No file was synthesised to force a hash match.

Residual risk is small and visible:

- every exported test that pins a non-exported research artifact (for example
  `tests/test_a1_evaluation_freeze_v1.py`, which hashes working-tree bytes against
  frozen digests stored under `docs/research/evidence/`) passes against the
  inherited copies — impossible if those artifacts had silently diverged from what
  the candidate's exported tests expected;
- the only known private change to a non-exported path is a reconciliation memo,
  not a runtime, schema, configuration or fixture input.

### 5.2 Runtime completeness check

| Requirement | Status |
|---|---|
| Application package (`src/`) | complete — 993/993 exported paths byte-identical |
| Migrations, schema snapshots, manifest (`db/`) | complete — head `0030_source_stat_authority` applied by the suite |
| Operational tooling (`ops/`) | complete |
| Test suite (`tests/`) | complete — 3 762 tests collected on the recovered revision |
| Packaging (`pyproject.toml`, `Procfile`, `railway.toml`) | complete |
| Frozen research inputs referenced by tests | inherited from `ff810f0`, digests re-verified by the tests that pin them |

Nothing required to build, migrate, run or test is missing from the recovery.

Measured references to the omitted paths:

- **32** references under `src/` name `docs/`, `specs/`, `research/`,
  `artifacts/` or `.github/`. All are docstrings/comments, or *default output*
  directories (`artifacts/live_mvp`, `artifacts/historical_ingest`) that the
  process creates rather than reads. The single read artifact,
  `artifacts/calibration/model_pick_calibration.json`, is present in `ff810f0`.
- **34** references under `tests/` point at inherited research artifacts
  (`docs/research/evidence/*`, `research/*`). All resolve, and the tests that pin
  their digests pass on the recovered tree.
- No module imports from, or requires at runtime, a path under `specs/`,
  `.github/` or the root dotfiles.

Also unavailable:

- the populated production database dump
  (`tennis_prod_railway_20261213.dump`, 129 787 610 bytes,
  sha256 `32d9c36c1732a3c60e3b91e1095b51c55506e4ebaee0ce4708c35b7b13c74208`) —
  not present on this laptop and not retrievable without production access;
- the original Git history of the private branch.

## 6. Safety statement

- No push, no force-push, no branch deletion, no merge.
- No deployment, no Railway change, no migration against production.
- No production read or write; no production credential retrieved or reused.
- No publication, no supplier/sportsbook traffic, no spend.
- No credential rotation.
- The recovery work is confined to branch `recovery/dec14-source-reconstruction`
  and a disposable local PostgreSQL 18.7 cluster.

## 7. Verification of the recovered environment

See `docs/operations/DEV_ENVIRONMENT_RECOVERY_20261214.md` for the environment
rebuild, and §8 below for the executed test record.

## 8. Executed test record

Recorded separately in §8 of the environment runbook so the historical
acceptance record (3 761 passed / 1 skipped on `0b2df3b`) stays distinguishable
from this independent run.
