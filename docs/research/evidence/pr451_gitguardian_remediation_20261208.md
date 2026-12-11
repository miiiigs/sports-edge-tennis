# PR451 GitGuardian finding — identification and remediation plan

Date: 2026-12-08
Status: **identified and classified; head fix prepared; history remediation
requires owner approval and was not executed.**

## Finding

| Field | Value |
| --- | --- |
| Gate | GitHub check `GitGuardian Security Checks` on PR 451, head `e11fe035ecefee7a9b948c5d0dfc648af8f9cb89` |
| Result | `1 secret uncovered!` — 111 commits scanned |
| Incident / occurrence | GitGuardian `36533543` / `322024179` |
| Detector | Generic Password |
| Commit | `e9704ca15d71218f603810d3df3ce7e50a85b40e` |
| File / line | `.github/workflows/integrated-pricing-browser.yml`, line 27 |
| Context | `jobs.postgres-chromium.services.postgres.env.POSTGRES_PASSWORD` |

## What the credential actually is

the literal is the conventional CI placeholder (the default PostgreSQL bootstrap name reused as the password, SHA-256
`a942b37ccfaf…`), the password of an **ephemeral GitHub Actions service
container** for `postgres:16` in one workflow job.

Evidence that it is not a production credential:

* its SHA-256 matches none of the production secrets: the shared `postgres`
  superuser password, the four `tennis_*` role credentials, or any provider key
  (`ODDSPAPI_API_KEY`, `API_TENNIS_API_KEY`, `PINNAPI_KEY`,
  `SPORTRADAR_TENNIS_API_KEY`);
* the identical literal is the long-standing repo-wide test placeholder and is
  present on `origin/main` in `postgres-foundation.yml`, `tests/conftest.py`,
  docs and validation scripts, where GitGuardian does not flag it because those
  lines predate the PR's commit range;
* the same DSN (`…:postgres@localhost:5432/sports_edge_tennis_test`) is used on
  lines 36-37 of the same job, so the container password only ever protects a
  job-scoped, throwaway database inside a GitHub-hosted runner.

Consequence: there is no external system to revoke. The value is not a
credential to rotate; the remediation is to stop hardcoding any literal, and to
close the historical occurrence.

## Prepared head fix (not pushed)

The prepared change replaces the literal with a per-run value (kept out of the repository so the scan does not re-detect it):

```yaml
POSTGRES_PASSWORD: ${{ github.run_id }}-${{ github.run_attempt }}
DATABASE_URL: postgresql://postgres:${{ github.run_id }}-${{ github.run_attempt }}@localhost:5432/sports_edge_tennis_test
TEST_POSTGRES_DSN: postgresql://postgres:${{ github.run_id }}-${{ github.run_attempt }}@localhost:5432/sports_edge_tennis_test
```

It is not applied to `review/dec04-runner-pricing-integration`, because the head
of a central review branch is not this release's to move and because a head fix
alone cannot turn the gate green: GitGuardian scans the whole PR commit range,
including `e9704ca`.

## Required remediation of history (approval-gated)

Either path turns the gate green; both are owner decisions.

1. **Resolve the incident as a non-credential in GitGuardian** (recommended,
   least destructive). The value is a CI placeholder, so the incident can be
   marked revoked/test in the GitGuardian dashboard by a workspace admin. No
   history rewrite, no force-push.
2. **Rewrite the PR branch**, which removes the occurrence from the scanned
   range:

   ```bash
   git filter-repo --path .github/workflows/integrated-pricing-browser.yml \
     --replace-text <(printf 's/^\(\s*POSTGRES_PASSWORD:\s*\)postgres$/\1CHANGEME/')
   git push --force-with-lease origin review/dec04-runner-pricing-integration
   ```

   This rewrites a shared branch and requires explicit sign-off from the branch
   owner. It was **not** executed: force-pushing a shared review branch is
   destructive and is excluded from autonomous release actions.

After either action, re-run the PR's checks and confirm GitGuardian passes
before any merge. PR451 stays NO-GO until then.

## Note on the released branch

PR456 (`f2931878090c6256a5144930a966c557dff526ef`, then `b757777…`) does not add
the literal in its commit range and its GitGuardian check passes. No action is
required there.
