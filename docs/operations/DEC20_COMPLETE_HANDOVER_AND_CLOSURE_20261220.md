# December 20 complete technical handover and acceptance closure

**Actual execution date:** 20 December 2026 (UTC). Some existing review
documents are named `20261228` because they target the planned 28 December
milestone; they are not future-dated acceptance claims. This document records
actual work and observations executed on 20 December 2026.

**Branch:** `review/dec20-complete-handover`, based on the last integrated
review candidate `d8269ec2ecdb1ed4000b2136ab25fff5fea55430` (tree
`bd74feb32111ec3eef69ce6aec12bbbf16cfa897`), implementation source
`833959383e3fc3df86c1ed590a089888a1791153` (tree
`b7f303300b96628d38c4bd553a8ba34f6d2451db`). Immutable
`9abac65f5b4ba319b9aaccc69cf7b3f474b99e8f`, predecessor `358293fd...`,
PR #459 head `41ab593688671f4dab11b149f85a6a98631f24b8`, and production
`ff810f04d725fe7c98ddf246c6e847ad29778d84` remain preserved.

## 1. Production state and authority boundaries

Fresh read-only production verification on **2026-12-20T12:01:08Z** confirmed:

- production revision `ff810f04` on `tennis-live-runner` and `tennis-dashboard`;
- publication control **HALT 1 / ENABLE 0**;
- published decisions **610** unchanged, latest `published_at`
  `2026-12-01T16:02:09.540899Z`;
- 69 public tables, no `odds_two_sided_required` column;
- latest finalized run 3588 at `2026-12-18T22:04:54.923663Z`;
- all five forward evidence tables empty (0 rows each).

The observation was aggregate SELECTs only in a read-only transaction; no
credential value was printed or stored. No deployment, migration, restart,
publication, supplier request, spend, credential rotation, policy promotion,
backup mutation or prospective study activation occurred. Production remains
under HALT. The fresh JSON receipt is included in the handover package.

## 2. Brian materials reconciliation (20 December 2026)

A bounded local search found the previously reported-missing **December 15
research increment** on this workspace:

- folder:
  `C:\Work\_brazzy_increment_15dec\SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026`
  — 430 declared files, all manifest hashes and sizes verified;
- `START_HERE.html` SHA-256
  `d7e3ab1abd1ee7fb6c15cd3eeb81c696f26d62ee9c846ed882db434c38b372c8`;
- ZIP copy in `C:\Users\Miiigs\Downloads\SEND_TO_JOEL_Brazzy365_Research_Increment_15_Dec_2026.zip`,
  SHA-256 `30681e194f6402e53ba048b72936b2bb5bc69b164a14ed42f3f8faa37033c4f0`;
- P06 `roster.jsonl`, `issues.jsonl`, `grades.jsonl` hashes match the
  expected `01e85039...`, `53283010...`, `d360f2ba...`.

Still missing in the searched authorized scopes:

- `Brazzy365_Joel_Complete_Handover_15_Dec_2026.zip`;
- `Combined_Operational_Repair_5e571335.patch` (expected SHA-256
  `406868765279f855f690c5f7fd011a4f44c403ea1be90836ac0dcf1df9a3a44c`);
- `02_Implementation_and_Research` directory.

Verified implementation equivalents remain present and hashed (OddsPapi
429/warm-cache omission/negative-evidence corrections, original-forecast
bridge, A2 diagnostics, coverage research). Possession of the research increment
and START_HERE is now explicitly distinguished from the still-missing complete
handover ZIP and combined patch bytes. No unseen bytes were invented.

## 3. Fresh integrated research reproduction (20 December 2026)

All analyses were re-executed from the retained P06 inputs and the retained
local loopback snapshot copy (read-only) and compared with the committed
evidence:

| Analysis | Reproduction result |
|---|---|
| P06 integrated comparison (681/675/624) | Exact reproduction of Manager 82/128, fixed A1 201/275, raw fallback 213/290, frozen candidate 193/257, equal-coverage 17 shared and matched Brier/log loss; fixture CSV 681 rows. |
| Frozen Manager scientific acceptance | Exact reproduction including manifest `667c4edd...`, coefficients, floor, L2, calibration/uncertainty, equal-coverage; OOT 67-roster 27/34=79.41% reproduced. |
| Agent 2 eleven-configuration research | All 8 availability variants and the earlier-only 48-policy selective gate reproduced exactly; 67/81 admitted, 39/63 correct, Manager candidate 271/252/192=76.19%; fixture CSV 681 rows. |
| Agent 3 conditional/denominator | 607 vs 613 reconciled; three predeclared conditional rules across two soft-network variants reproduced exactly; no Manager improvement; fixture CSV 675 rows. |
| Fixture conversion ledgers | P06 681-row ledger generated; operational 67-row ledger and enrichment reproduced exactly from a deterministic reconstruction of the missing roster CSV bytes. |
| Operational evidence audit | 1,260 mapped rows, 632 raw rows, 86 aggregate ledger attempts, 20/47 fixtures, 0 pre-start defects, 1 post-start unmatched fixture, 7 published/settled BET rows, 0 retained delivery rows, 1->1 qualified volume, 0 executable prices reproduced. |
| Commercial evaluation | Infrastructure/controlled synthetic demonstration reproduced; genuine P06 metrics null/unavailable; P08 0/300. |
| AO 2027 readiness | Local contract/rehearsal/draw-diff/lifecycle/settlement audit reproduced; all external unknowns preserved. |
| C48/C72 readiness | Template blockers, synthetic-control passes, zero provider/production mutation preserved. |

The original `product_account_fixed_roster_20261215.csv` file bytes are not
present. `ops/validation/dec20_reconstruct_operational_roster.py` reconstructs
the 67-fixture roster deterministically from retained run 2876 using the
run-time match version and outputs the exact audit/ledger columns. Every
committed operational count reproduced; only the `source_csv_sha256` field
differs and is reported as the reconstructed CSV hash alongside the expected
original hash. The original CSV is not claimed as possessed.

## 4. Fixture-level exports and operational acceptance

New `ops/validation/dec20_fixture_level_exports.py` emits no-player-name CSVs
for the P06 integrated comparison, all A2 variants/selective policy, and both
A3 conditional variants. `ops/validation/dec20_reconstruct_operational_roster.py`
and `dec18_fixture_conversion_ledger.py` produce the 67-row operational fixture
ledger. All exports pass internal denominator/hash checks.

Fresh isolated disposable PostgreSQL 18 rehearsals were executed on 20 December
2026:

- private operational journey: consensus -> admissible two-sided price ->
  exactly one publication/idempotent retry -> one delivery message with zero
  duplicates -> settlement WON first=1/second=0; one-sided, suspended, expired
  and HALT refusals all held with published rows remaining 1;
- automated acquisition rehearsal: cycle 1 durable pending/0 odds, cycle 2
  simulated two-sided pair -> 2 odds snapshots -> price-qualified BET at 2.05 ->
  one publication -> PENDING/DELIVERY_UNCERTAIN/DELIVERED with one message and
  zero duplicates -> settlement first=1/second=0 -> reporting 1/1/1.

These receipts are explicitly **synthetic isolated rehearsals**, not genuine
external delivery or C48 closure. Failure-scenario evidence also includes the
exact-candidate CI JUnit cases for provider timeout/empty response, stale price,
one-sided/suspended/expired offers, delivery uncertainty/failure, duplicate
suppression, restart/pending recovery, settlement replay and HALT enforcement;
see the failure-scenario matrix in the handover package.

## 5. Engineering acceptance and handover package

The new branch adds December 20 reproduction/verification/matrix scripts and
synthetic tests and pushes exact-candidate CI covering offline research
regression, focused lifecycle, full PostgreSQL acceptance, isolated SCRAM,
Chromium dashboard/browser routes and the installed candidate wheel. All
original 28 December evidence and accepted revisions remain included.

`BRAZZY365_BRIAN_COMPLETE_TECHNICAL_HANDOVER_20261220.zip` is assembled with
all required top-level sections, actual underlying evidence, source modules and
patches, JUnit XML/CI receipts, wheel, PDF and offline HTML reports, original
December 15 research increment materials, a SHA-256 manifest and a
machine-readable evidence classification index. Before delivery it is extracted
into a clean directory and verified by the independent archive verifier
(`ops/validation/dec20_package_verifier.py`): manifest hashes, offline HTML
links, JSON/JSONL/CSV/XML parsing, PDF structure, wheel integrity, required
files, secret scan and classification coverage, followed by offline research
reproduction from the extracted archive.

The package acceptance report is returned with the handoff. The word `COMPLETE`
is used in the filename only when all package acceptance checks pass.

## 6. Remaining external dependencies (not engineering defects)

- **Brian/product owner:** C48 written fixture/supplier/traffic/budget/window
  authorization and dated HALT/publication decision; independent receipt
  custodian/channel; P08 authorized competitor ledger (0/300) or disposition;
  missing December 15 complete handover ZIP/combined patch/`02_Implementation_and_Research`
  if still intended; AO 2027 rulebook/carry-forward decision, provider rights
  and budgeted `get_draw` probe decision; any research policy promotion (none
  requested).
- **Joel/operator:** C72 hosted window with exact candidate/artifact, services
  and migrations 0030–0032; independent off-host backup custody with separate
  key/second-party isolated restore; two-operator credential rotation; C7
  seven-day accounting disposition; C24 authoritative pilot roster/raw receipts.
- **Independent third parties:** RFC3161/proofing timestamp or independent
  archive receipt, separate backup custodian/restorer, independent forward
  receipt.
- **Missing historical inputs:** original P06 A2 request bytes, original-time
  executable two-sided prices/fills, original corrected-A1 identical-cutoff
  snapshot, original Elo ratings, original-time bookmaker probabilities,
  per-fixture request/response keys and individual delivery receipts. These
  remain unavailable/null/unknown, never fabricated or replaced by synthetic,
  closing or reconstructed values.
