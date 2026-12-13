# Security rotation readiness and least-privilege restoration

Status: **prepared, not executed.** No credential has been retrieved, reused or
rotated. HALT and `ff810f0` are untouched.

This supersedes nothing in the 13 December rotation plan; it adds the accepted
evidence and the exact dependency order.

## 1. What changed since the plan was written

`verify_scram_login` now behaves correctly on a rejected credential. Before the
correction it raised `psycopg.OperationalError` instead of returning `False`, so the
"old credential no longer works" step of the rehearsal could not have passed had it
ever run. The original host skipped the test because loopback used `trust`; the
recovered environment uses SCRAM, which exposed it. Proof:

```powershell
pytest tests/test_credential_rotation_rehearsal.py -q
# 4 passed: rotation accepted, old rejected, unknown role rejected, unreachable
# server still raises
```

## 2. Dependency inventory (what must be updated in the same window)

| # | Binding | Kind | Notes |
|---|---|---|---|
| 1 | `tennis-live-runner` DSN | Railway variable | restart after rotation |
| 2 | `tennis-dashboard` DSN | Railway variable | restart after rotation |
| 3 | `tennis-replay-v2-final` DSN | Railway variable | one-shot; pause |
| 4 | Any active one-shot job | Railway variable | drain first |
| 5 | `tennis_research` login | database role | separate secret; re-provision |
| 6 | Local operator `.tennis_*_dsn` files | outside repo | regenerate, never commit |
| 7 | Break-glass admin path | operator-held | confirm before the window |

The exposed `postgres` credential must not be read, printed or reused. The rotation
applies a client-computed SCRAM verifier, so the plaintext never appears in SQL
text; record only the verifier fingerprint.

## 3. Operator checklist

**Before**

- [ ] Two named operators present; one holds the Railway project role.
- [ ] HALT read back: one `HALT`, zero `ENABLE`.
- [ ] Off-host encrypted snapshot verified by a second party.
- [ ] Break-glass path confirmed.
- [ ] Services paused / cron paused for the window.
- [ ] Current image digests recorded (`ff810f0`).

**During**

- [ ] Generate 32 random bytes in memory.
- [ ] `rotate_role_password(conn, "postgres", new_password)` over the password path.
- [ ] Record the 64-character verifier fingerprint.
- [ ] Update each binding in §2 (secret manager / Railway UI, never argv).
- [ ] Restart each consumer in dependency order.
- [ ] Confirm old credential is rejected and new one authenticates over TCP.
- [ ] Re-provision `tennis_research` and verify it holds SELECT only; write attempts
      must fail with `42501`.

**After**

- [ ] HALT still exactly one `HALT`; published row count unchanged.
- [ ] No publication events, no supplier requests during the window.
- [ ] Delete every shell output and temporary file that contained the credential.
- [ ] Record timestamps, operators, fingerprint and evidence hashes.

## 4. Verification queries

```sql
SELECT rolname FROM pg_authid WHERE rolname IN ('postgres','tennis_research');
SELECT rolpassword LIKE 'SCRAM-SHA-256$%' FROM pg_authid WHERE rolname='postgres';
SELECT has_table_privilege('tennis_research','decisions','SELECT'),
       has_table_privilege('tennis_research','decisions','INSERT');  -- true, false
```

## 5. Rollback

Rotation is not reversible by design: the old password must never be restored. If a
consumer fails after rotation, fix the binding, do not roll back the credential.
Documented rollback is limited to pausing services and reverting the *image* to
`ff810f0`.

## 6. Least-privilege research access — what remains

The local cluster demonstrates the model (`ops/security/provision_isolated_roles.py`,
verified by the accepted suite). Production restoration still needs:

1. an authorised operator to re-provision `tennis_research` after rotation;
2. a recorded grant matrix (SELECT on the agreed relation list, no write);
3. an attempted-write proof returning `42501`;
4. Brian's confirmation that the research relation list is complete.

## 7. Independent encrypted backup custody — exact remaining requirements

- A backup produced by a party other than the deploying operator.
- Encryption key held separately from the dump.
- A restore performed by a second party into an isolated PostgreSQL 18 instance.
- Verification of 69 tables, 48 sequences (`last_value` and `is_called`), and HALT
  state equality before and after.
- A signed record binding dump digest, restore digest, operator and timestamp.

None of this can be completed on this laptop: it requires production access and a
second custodian.
