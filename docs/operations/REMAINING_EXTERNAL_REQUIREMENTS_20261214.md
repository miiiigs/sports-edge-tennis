# Outstanding external requirements — 14 December 2026

Everything in this document needs authority, data or infrastructure that this
machine does not have. None of it is blocked by code: each item states the exact
artifact or permission required and what will happen the moment it exists.

Production `ff810f0` and HALT remain untouched.

## 1. Credential rotation (prepared, not executed)

The `postgres` superuser rotation stays **prepared and unexecuted**. The code path
is real and tested locally:

- `sports_edge_tennis.ops.credential_store.rotate_role_password` applies a
  client-computed SCRAM-SHA-256 verifier, so the plaintext never appears in SQL
  text, a log or an error context.
- `verify_scram_login` was corrected in this cycle: it now returns `False` for a
  rejected credential (`28P01`) and still raises for every other connection
  failure. The rehearsal test that proves the old credential stops working ran for
  the first time here, because the original host skipped it on a
  trust-authenticated loopback.
- `tests/test_credential_rotation_rehearsal.py` passes 4/4 against the local
  PostgreSQL 18.7 cluster, including "unknown role is a rejection, not a crash"
  and "unreachable server still raises".

**Required to execute for production:**

1. A named operator and maintenance window, in writing.
2. Two authorised operators; one holding the Railway project role.
3. Read-only confirmation that HALT is a single `HALT` event with zero `ENABLE`.
4. An off-host encrypted snapshot verified before the window.
5. Break-glass administrator access to the production instance confirmed.
6. Dependent services (`tennis-dashboard`, `tennis-replay-v2-final`,
   `tennis-live-runner`, active one-shot jobs) paused for the switch.

No credential has been retrieved, reused or rotated here. The plan is unchanged
from `handover/security/ROTATION_EXECUTION_PLAN.md`.

## 2. Hosted testing (blocked on deployment authority)

Locally proven in this cycle on PostgreSQL 18.7:

- migrations 0001–0031 apply from an empty schema;
- zero-DDL startup: the runtime verifies schema and fails closed, it never creates
  it;
- a genuine Manager `CONSENSUS` decision under HALT raises, rolls back and leaves
  zero published rows;
- a full private journey publishes exactly once, settles exactly once, and refuses
  a one-sided or half-suspended offered market.

**Not proven, because it needs the hosted environment:**

- restart and rollback of the *deployed* image (`ff810f0` stays deployed; no
  restart was requested or performed);
- hosted schema equality against the production dump;
- Railway cron behaviour and log retention over seven days.

Scope of the authorization needed: permission to start/stop the hosted runner and
dashboard images, run migrations against a non-production instance, and read
Railway deployment metadata. No publication, no supplier traffic, no spend.

## 3. Controlled forward bookmaker verification (blocked on authority)

This is C48. Deliberately not attempted: HALT forbids supplier traffic, and every
"price" in this cycle is synthetic or was already stored.

What is implemented and waiting for one authorised forward fixture:

| Capability | State |
|---|---|
| Pre-issue ordering, budget and attempt caps | implemented and tested |
| Durable observation storage with provider clocks | implemented and tested |
| Two-sided compatibility, freshness, expiry, suspension | implemented and tested |
| Delayed-receipt classification (recovery vs original evidence) | implemented and tested |
| Pre-publication re-validation | enforced when the policy requires it |
| Isolated private delivery with identifier parity | implemented and tested |

**Required to close C48:** one genuinely new eligible fixture, an authorised
supplier request (OddsPapi/Pinnacle entitlement), the original forecast captured
before first issue, the two-sided price captured with its receipt clock, and an
independently retrieved receipt. One authorised cycle is enough to produce the
evidence; it cannot be simulated.

## 4. Competitor evidence (P08)

Unchanged: no set of 300 comparable settled competitor fixtures and no competitor
issued-tip ledger exists in retained data. The 18 December frozen comparison is
not a substitute and is not presented as one.

## 5. Missing original data (preserved as unknown)

| Item | Consequence |
|---|---|
| Original overall Elo ratings per fixture | the Elo arm of the 18 December comparison stays absent; only Brian's own 1 025-fixture result is quoted, and it is labelled as his |
| Raw provider receipts and original input membership (C24) | the 60 original occurrences cannot be certified beyond the retained ledger |
| Populated production database dump | no historical rows on this machine; every development result above is schema-and-fixture based |
| Original private Git objects (`0b2df3b`, tree `42fe4a7`) | not reproducible; the recovered commit `350f3fac` is a new identity and is never cited as the original |
| Per-tour split in the prior P06 table (42/96) | not reproducible from the frozen export; totals match exactly and the discrepancy is recorded, not reconciled by force |

None of these is estimated, back-filled or fabricated in any artifact produced
here.
