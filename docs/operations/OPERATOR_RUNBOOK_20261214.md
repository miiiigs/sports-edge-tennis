# Operator runbook — executable procedures

Consolidated, copy-pasteable procedures for the three external stages. Each step
names the authorisation it needs. Nothing here has been executed against
production.

Accepted application revision: `51597f69` (tree `b821092f`), 3 836 passing tests.
Production remains `ff810f0` with HALT.

---

## A. Security rotation (postgres + tennis_research)

**Authorisation: Joel, written, naming two operators and a window.**

### A1. Pre-flight (read-only)

```sql
-- HALT intact, no ENABLE
SELECT action, count(*) FROM publication_control_events GROUP BY 1;
-- expect: HALT 1

-- current verifier shape, never the secret
SELECT rolname, left(rolpassword, 13) FROM pg_authid
WHERE rolname IN ('postgres','tennis_research');
```

```powershell
# dependency bindings to update in the same window
# tennis-live-runner, tennis-dashboard, tennis-replay-v2-final, any one-shot job
```

### A2. Rotate

```python
# run from an authorised admin session; plaintext never enters SQL text
import secrets
from sports_edge_tennis.ops.credential_store import rotate_role_password
new_password = secrets.token_urlsafe(32)          # keep in memory only
fingerprint = rotate_role_password(conn, "postgres", new_password)
print(fingerprint)                                 # record only this
```

### A3. Update bindings and restart

Update each Railway variable through the UI/secret manager (never argv), restart in
order: runner → dashboard → replay one-shot. Then:

```powershell
pytest tests/test_credential_rotation_rehearsal.py -q     # 4 passed locally
```

### A4. Re-provision research access

```sql
CREATE ROLE tennis_research LOGIN PASSWORD '<generated in the secret manager>';
GRANT USAGE ON SCHEMA public TO tennis_research;
GRANT SELECT ON <approved relation list> TO tennis_research;
-- prove no write:
SET ROLE tennis_research; SELECT 1 FROM decisions LIMIT 1;  -- ok
INSERT INTO decisions DEFAULT VALUES;                        -- must fail 42501
RESET ROLE;
```

### A5. Close

- HALT still one event; published count unchanged.
- Delete every shell output containing the credential.
- Record operators, window, verifier fingerprint, image digests.

---

## B. Hosted acceptance (migration 0031 + startup + rollback)

**Authorisation: Joel for start/stop and migration on a non-production instance;
Brian for activating the stricter policy.**

### B1. Apply the migration

```powershell
psql $HOSTED_DSN -v ON_ERROR_STOP=1 -f db/migrations/0031_two_sided_offer_requirement.up.sql
psql $HOSTED_DSN -c "SELECT column_name, is_nullable, column_default
  FROM information_schema.columns
  WHERE table_name='market_policy_versions' AND column_name='odds_two_sided_required';"
# expect: NO, false
psql $HOSTED_DSN -c "SELECT count(*) FROM market_policy_versions WHERE odds_two_sided_required;"
# expect: 0
```

### B2. Start and verify

```powershell
python -m sports_edge_tennis.live.batch --days 3
uvicorn sports_edge_tennis.dashboard.production_app:app --host 0.0.0.0 --port 8000
```

```powershell
curl $DASHBOARD/healthz                     # 200
curl $DASHBOARD/api/dashboard/today         # decisions present, no error
psql $HOSTED_DSN -c "SELECT count(*) FROM publication_control_events WHERE action='ENABLE';"
# expect 0 (HALT containers)
```

### B3. Activate the strict policy (new version, never UPDATE)

```sql
INSERT INTO market_policy_versions (policy_key, policy_version,
  atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
  long_price_min_edge_pct, default_devig_method, sharp_reference_policy_code,
  odds_max_staleness_minutes, type_b_enabled, odds_two_sided_required)
VALUES ('tennis_market_value','v3-two-sided',0.05,0.08,4.0,0.08,'POWER',
        'PINNACLE_SHARP',15,FALSE,TRUE) RETURNING market_policy_version_id;
```

### B4. Rollback

1. Redeploy `ff810f0` image.
2. Leave the column in place (the previous image ignores it). Drop it only when the
   candidate image is withdrawn entirely:
   `psql $HOSTED_DSN -f db/migrations/0031_two_sided_offer_requirement.down.sql`
3. Confirm HALT and published count unchanged.

---

## C. Controlled forward bookmaker verification (one fixture)

**Authorisation: Brian for supplier traffic; dated HALT release for the publication
step. Expected consumption: 1 discovery + 1–2 odds calls (ceiling 4–6).**

### C1. Choose the fixture (deterministic, no outcome peeking)

Earliest in-scope fixture starting at least 90 minutes after authorisation. If
identity cannot be resolved before the deadline, record `IDENTITY_UNAVAILABLE` and
stop; do not substitute.

### C2. Plan, then execute

```powershell
python -m sports_edge_tennis.live.preissue_acquisition --plan ...   # no traffic
# review: entitled=true, estimated_requests<=6, monthly_remaining>0
```

```powershell
# with the approved manifest path (production binding)
python -m sports_edge_tennis.live.batch --days 1 `
  --preissue-manifest <approved-manifest.json> `
  --preissue-evidence-dir <private-dir>
```

The manifest records the approval, the claim file is written before any request, and
the private report is produced. Expected outcomes: `CAPTURED` with a two-sided pair,
or `PRICE_UNAVAILABLE` / `TOO_LATE` — all are valid evidence; none is retried with a
different fixture.

### C3. Evidence to retain

- original forecast rows and `locked_at` before first issue;
- provider event id, book, market, both prices, provider clock, local receipt,
  request id;
- the publication gate result and reason;
- official result and the settlement row.

### C4. Stop conditions

Fixture start passed before lock; price not executable at publication; HALT still in
force; request ceiling reached; entitlement/403 error. Record and stop.

---

## D. What no one should authorise

- Deploying without B1–B4 completed.
- Rotating without the off-host encrypted snapshot and a second custodian.
- Supplier traffic without a named fixture and a request ceiling.
- Any publication with HALT in force.
