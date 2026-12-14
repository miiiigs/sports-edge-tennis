# Authorization matrix — who can unblock what

Prepared 14 December 2026. This separates what can be completed offline (done or
achievable now) from what genuinely needs another party. Nothing below has been
requested or executed.

## A. Completed offline — no authorization needed

| Item | Evidence |
|---|---|
| Recovered source reconstruction + provenance | `RECOVERY_PROVENANCE_20261214.md` |
| Full acceptance 3 816 passed / 0 failed / 0 skipped | `full_suite_ACCEPTED_aef96bce.log` |
| Customer visibility split (WITHHELD/PUBLISHED/DELIVERED/SETTLED) | `tests/test_dashboard_visibility_postgres.py` |
| Acknowledgment-loss delivery (write-then-lose-ack) | `tests/test_ambiguous_delivery_postgres.py` |
| Two-sided offer lifecycle + publication gate | `src/.../odds/offer_lifecycle.py`, migration 0031 |
| Multi-fixture operational rehearsal | `multi_fixture_operational_rehearsal_20261214.py` |
| Frozen 18 December comparison + consistency guards | `DEC18_FROZEN_MODEL_COMPARISON_20261214.md` |
| Acquisition runtime seam (DI, disabled by default) | `src/.../live/acquisition_runtime.py` + tests |
| Hosted release procedure, rotation readiness, forward plan | `docs/operations/*_20261214.md` |
| Portable custody bundle + migration package | verified SHA-256 manifests |

## B. Joel (operator) can authorize

| Action | Why it is the operator's call | What it unblocks |
|---|---|---|
| Rotation window, two named operators | changes production credentials | security closure, `tennis_research` re-provision |
| Hosted start/stop + migration on a non-production instance | deployment authority | C72 hosted restart/rollback proof |
| Re-provision `tennis_research` after rotation | database role administration | least-privilege research access |
| Provide the populated backup to a second custodian | data custody | recovery acceptance §9 |
| Decide dashboard presentation policy | product presentation | whether withheld rows stay operator-only by default |

## C. Brian (product owner) must decide

| Decision | Consequence |
|---|---|
| Activate policy `v3-two-sided` (new version, flag TRUE) | publication then requires a complete two-sided offered book |
| Authorise one forward fixture's supplier traffic (C48) | enables the only genuine forward verification |
| Approve a dated HALT release for that publication step | without it the cycle will publish nothing, by design |
| Confirm the research relation list for `tennis_research` | final least-privilege grant matrix |
| Accept or reject the corrected P06 per-tour presentation | closes the 42/96 discrepancy as a documentation fix |
| Decide whether Model Picks may ever be shown without executable price evidence | currently reported unavailable |

## D. Genuine supplier verification — cannot be simulated

| Requirement | Why it cannot be done offline | Exact need |
|---|---|---|
| OddsPapi entitlement + live two-sided price | real market data, real clocks | existing subscription, no new spend; 4–6 requests |
| Independent receipt | must be captured outside the application | operator-held private channel |
| Pinnacle reference at the same cutoff | real reference feed | existing entitlement |

Everything the application does with that data — planning, budget, dedup, durable
storage, delayed-receipt classification, compatibility, freshness, expiry,
suspension, publication gate, delivery, settlement — is implemented and proven with
simulated responses. Only the supplier itself is missing.

## E. Independent third-party evidence

| Requirement | Why independent |
|---|---|
| Encrypted backup produced by a non-deploying party | custody separation |
| Restore performed by a second party into an isolated instance | proves recoverability, not just possession |
| Signed record binding dump digest, restore digest, operator, timestamp | non-repudiation |
| Competitor fixture/tip evidence (P08) | cannot be produced from our own records |

## F. Explicitly not requested

- No production deployment, migration, restart or configuration change.
- No credential rotation until the window is authorised.
- No supplier request or spend.
- No external publication.
- No push, merge or PR.

## G. Offline work that remains open (no one can unblock but us)

| Item | Status |
|---|---|
| Automated acquisition end-to-end through `run_live_mvp` with an injected supplier | runtime seam + tests exist; a runner-level rehearsal with simulated fixtures is the remaining step |
| Eligible-fixture selection for the forward test | rule written, needs the fixture |
| Hosted instance stand-up | requires §B |
