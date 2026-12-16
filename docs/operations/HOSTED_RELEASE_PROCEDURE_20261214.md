# Hosted release procedure — accepted candidate

Status: **prepared, not executed.** Do not deploy without the authorisations listed
in §8. Production remains `ff810f04d725fe7c98ddf246c6e847ad29778d84` with HALT.

Target candidate: code `aef96bce` (tree `163a39c8`), packaging `71d84bbd`,
wheel `sports_edge_tennis-0.1.0-py3-none-any.whl`
sha256 `70716e8fd14efe29b4b80eecbc701aec9d49175d1330c473b59c66c680120e39`.

## 1. Preconditions

- [ ] Written authorisation naming the operator, window and services.
- [ ] HALT read back as exactly one `HALT` event and zero `ENABLE`.
- [ ] Off-host encrypted backup verified (see §9 custody requirements).
- [ ] Rollback revision `ff810f0` (or `b69fec7f` for the older rollback point)
      recorded and pullable.
- [ ] No supplier request or scheduled runner active in the window.
- [ ] The wheel digest above re-verified after transfer.

## 2. Migration 0031 — upgrade

`0031_two_sided_offer_requirement` is additive: one nullable-free column with a
`FALSE` default. It cannot change an existing decision's outcome.

```sql
-- apply exactly the committed file, in order, after 0030
\i db/migrations/0031_two_sided_offer_requirement.up.sql
```

Verify:

```sql
SELECT column_name, is_nullable, column_default
FROM information_schema.columns
WHERE table_name='market_policy_versions'
  AND column_name='odds_two_sided_required';
-- expect: odds_two_sided_required | NO | false

SELECT count(*) FROM market_policy_versions WHERE odds_two_sided_required;
-- expect 0: every existing policy keeps its accepted behaviour
```

Downgrade (only while the column carries no semantic data):

```sql
\i db/migrations/0031_two_sided_offer_requirement.down.sql
```

Backward compatibility is proven by `tests/test_two_sided_policy_migration_postgres.py`
(upgrade, downgrade, re-upgrade, FALSE backfill, loader round trip) and by the
accepted suite, where the flag is `FALSE` for every pre-existing policy.

## 3. Activating the stricter bookmaker policy

`market_policy_versions` is **append-only for row UPDATE/DELETE**. Activation is a
new policy version, never an update:

```sql
INSERT INTO market_policy_versions (policy_key, policy_version,
    atp_main_min_edge_pct, challenger_min_edge_pct, long_price_threshold,
    long_price_min_edge_pct, default_devig_method, sharp_reference_policy_code,
    odds_max_staleness_minutes, type_b_enabled, odds_two_sided_required)
VALUES ('tennis_market_value', 'v3-two-sided', 0.05, 0.08, 4.0, 0.08, 'POWER',
        'PINNACLE_SHARP', 15, FALSE, TRUE)
RETURNING market_policy_version_id;
```

Read back and record the id. Every decision created afterwards carries that
`market_policy_version_id`, so the contract is auditable per decision. Rollback is
a switch back to the previous policy id for new decisions; existing decisions keep
theirs.

Evidence of enforcement (already executed locally, repeat on hosted):

- one-sided offered book → `PublicationError: … INCOMPLETE_PAIR`
- other side suspended → `… MARKET_SUSPENDED`
- aged past lifetime → `… offered quote expired before publication`

## 4. Runner and dashboard startup

```bash
python -m pip install --no-deps sports_edge_tennis-0.1.0-py3-none-any.whl
python -m sports_edge_tennis.live.batch --days 3      # runner contract
uvicorn sports_edge_tennis.dashboard.production_app:app --host 0.0.0.0 --port 8000
```

Startup must **verify** schema and fail closed; it must never create objects. A
missing 0031 must produce a startup failure, not runtime DDL.

## 5. Health and readiness

| Check | Expected |
|---|---|
| `/healthz` (dashboard) | 200, no database error |
| Publication control | exactly one HALT, zero ENABLE |
| Latest deployed revision | the candidate commit, read from the image/health payload |
| Migration head | `0031_two_sided_offer_requirement` |
| Runner cycle | one completed cycle, `ingest_runs` row, no partial-slate alarm |
| Schema guard | `tests/test_runtime_schema_guard.py` semantics: verify-only |

## 6. HALT containment

HALT must survive process restart and block publication at the boundary:

```sql
SELECT action, count(*) FROM publication_control_events GROUP BY 1;
-- HALT 1 (no ENABLE)
```

Local proof: `ops/validation/private_operational_journey_20261214.py` (HALT refused,
zero published) and `ops/validation/ao_integrated_acceptance_20261213.py --case halt`
(consensus decision raised, rolled back, zero published). Hosted proof requires the
deployment authority in §8.

## 7. Rollback

1. Re-deploy `ff810f0` image (or `b69fec7f` if the older point is required).
2. `\i db/migrations/0031_two_sided_offer_requirement.down.sql` **only** if the
   candidate image is being withdrawn entirely; the previous image ignores the
   column, so leaving it in place is the lower-risk order (deploy old, migrate
   later).
3. Confirm HALT intact and published row count unchanged.
4. Record the exact images, timestamps and the evidence bundle.

## 8. Authorisations required

| Action | Authoriser |
|---|---|
| Migration on hosted database | Operator + Brian |
| Runner start/stop/restart | Operator named in writing |
| Dashboard deploy | Operator named in writing |
| New policy version activation | Brian (product owner) |
| Rollback | Operator, incident note |

## 9. Independent backup custody and recovery acceptance

Still required before any hosted change:

1. An encrypted, off-host backup of the production database, produced by a party
   other than the deploying operator, with its key held separately.
2. A second party must restore it into an isolated instance and confirm: 69 tables,
   48 sequences with `last_value`/`is_called` equal to the dump's `setval`, and HALT
   identical before and after.
3. A signed record binding the dump digest, restore digest, operator and timestamp.

The local rehearsal proves the restore procedure and the schema; it does not
establish custody. Until §9 is complete, hosted testing is limited to a
non-production instance.
