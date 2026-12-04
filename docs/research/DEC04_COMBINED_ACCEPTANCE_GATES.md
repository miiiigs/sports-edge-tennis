# Combined acceptance gates — December 4

This is a development/review checklist, not authorization. Retain HALT, emergency customer withdrawal, current bookmaker scope and frozen forecasts. No production runner trigger, supplier calls, migration or expenditure for acceptance.

## Exact build ledger

| Lane | Last confirmed green | New change under review |
|---|---|---|
| Runner | b7dd1b58819515af4038f44ed9683f6616354de5 / 47267105861 | c246449fd8be7d7efa45111b3abaf1013793e523 fixture-specific prior-surface eligibility |
| Pricing/dashboard | 23dcbef7031bdc139cf3efa8a32c146affa852b3 / PG47267350561 and browser47267350578 | 1a0f73bc1c016d64c3454b0f854dca103a10ed3e unknown persisted current-offer availability |
| Book evidence | 869d83e8ed543fd0e8d740c4333abc84989d5fa4 / 47154640240 | authorized offline result retrieved |
| Pending gate | 94b913f4c6cf3514c43a388dbf899dc8fc2f8c49 / 47259736404 | prototype only |

Current production runner ad65894f553d550d647341bf601e1ef92851b95a, deployment 30f877dd-e71d-447c-bb62-209190cb5eea; dashboard 3ca20c2f853c1d8c4f42b932cdb6efb0484b33c0, deployment 6175d678-1a09-44c6-b885-c84eb997e76d. Read-only metadata checked December 4; native runner rollback unavailable for that deployment. Recheck exact deployed state before any approval. Never roll back dashboard to a pre-withdrawal build.

## Runtime pending-state design boundary

The current live/batch.py PRICE_SLATE determines canonical candidate IDs before board collection; the OddsPapi request scope is not necessarily identical to this slate. The writer ingests merged rows after network requests and only then evaluates market and Type B. A hold applied only inside ingest_oddspapi_tennis_odds cannot cover the request interval or survive rollback. Enumerate all request entrypoints (discovery, tournament board, cached/legacy routes), actual affected bookmaker and fixture scope including absent/unmapped rows, and prevent overlapping unresolved work. If exact scope cannot be bounded before request, withhold the broader affected route rather than infer a narrow scope. Commit holds independently before acquisition, keep holds through crash/timeout/rollback, reconcile using exact token and durable evidence, and never allow local token or receipt to prove provider generation. No timeout release. Readers and publication must verify consistent availability and evidence, and customer delivery must handle in-flight responses and stale documents. Pending prototype is NOT integrated runtime acceptance. Any additive schema needs separate approval and tested rollback; do not add to manifest merely for prototype acceptance.

## Acceptance matrix (all open unless explicitly scoped)

- Existing emergency HALT/withdrawal: production build authorized; real authenticated fresh/resumed/refresh/Back recording and actual destination alert receipt remain outstanding.
- Runner: isolated combined CI green at recorded base; next exact candidate needs full tests, schema compatibility, durable run ownership limitations, natural execution evidence after authorized release. No manual reruns.
- Pricing: real writer positive/negative both roles, duplicate, delayed response, history, Veto and reference checks passed at recorded base; pending transaction gap explicitly demonstrated, not corrected in runtime. Same-price true reopening requires authoritative generation contract; no auto-release.
- Browser: synthetic Chromium lease, focus/Back/offline and failed online navigation passed at recorded base; not live browser or delivery SLA. Customer API and price/stake surfaces require end-to-end validation on compatible exact build.
- Acquisition: earlier 63 fixed population 4->9 stored pair positives, later recovered 75 register at 04:41:04.048899Z, 42 retained/21 exited/33 entered and 9 retained pair positives. Original 04:31:37.164991Z membership unverified. Exact independent rights/allowance still required before any planned requests. Distinguish absence from unknown, eligibility from coverage.
- Surface: all 122 Chisinau versions and 14 retained metadata rows lack surface; aliases are tested but not confirmed production cause. No retroactive amendment. Source-backed edition-specific evidence with exact edition and available-at clock needed; no guessing by name alone.
- Scientific: December 6 A1 archived paired improvement reproducible; actual starts, 422 flags, 475 membership, 1973 stored baseline and independent Elo register unresolved. December 10 A2 original input evidence missing; no promotion.
- Independent receipt: transport response not destination acknowledgement, local checksums not independent retrieval. No trial activation; frozen protocol requires separate approval and 168 eligible/accounted hourly opportunities as specified.

## Release ordering

1. Finish isolated CI on exact heads, reconcile selected files against current production schema and services, preserve three-book scope, typed HALT, original forecasts, settlement and current emergency guard.
2. Independently review a minimal runner-only HALT-preserving remediation, not a blanket pricing release. Document all unresolved risk relevant to the scope, exact artifact, config diff (no secrets), tests, backup/restore and explicit pinned previous-revision rollback/rebuild. Verify rollback in isolated environment. Separate Brian approval needed.
3. Only after approval, controlled release under HALT/customer withdrawal; observe natural scheduled execution with exact IDs and terminal outcomes, no manually triggered supplier activity. Roll back on integrity failure or missing evidence under HALT. No automatic ENABLE.
4. Separate pricing/dashboard and migration approvals after runtime pending barrier, authoritative reopen semantics, authenticated browser, exact build end-to-end and independent receipts. No commercial reopening by implication.
5. Separately approved prospective trial, frozen protocol and supplier permissions; research review dates are not launch dates.
