# Forward bookmaker verification — smallest authorised plan

Status: **prepared, not executed.** No supplier request has been made and none will
be without written authorisation. This closes C48 the moment one cycle is allowed.

## 1. What one cycle must produce

| Evidence | Exact requirement |
|---|---|
| Forward fixture | one genuinely new eligible ATP/Challenger main-draw singles fixture, not present in any prior evaluation |
| Original forecast | first-issued prediction rows (all three agents + Manager) with `locked_at` before first issue |
| Two-sided price | same book, same market, same observation, both sides, `OPEN`, inside policy staleness |
| Independent receipt | provider request/response identifiers and receipt clock captured outside the application |
| Publication eligibility | the accepted publication gate result for that decision, with reason code |
| Settlement | official result admitted under source authority, settled exactly once |

## 2. Fixture selection rule (no cherry-picking)

1. Take the earliest scheduled in-scope fixture whose start is at least 90 minutes
   after authorisation.
2. If its identity cannot be resolved before the deadline, record
   `IDENTITY_UNAVAILABLE` and stop. Do **not** substitute a later fixture.
3. No outcome, price or market information may be consulted when choosing it.

## 3. Supplier permissions and expected consumption

| Item | Expectation |
|---|---|
| Provider | OddsPapi (existing entitlement) plus one sharp reference already held |
| Books | the already licensed set (Pinnacle reference + the configured offered books) |
| Requests | 1 discovery call + 1 odds call per tournament/batch per cycle; expected ceiling 4–6 requests |
| Cost | within the existing subscription; **no new spend** |
| Rate limits | honour the existing monthly reserve; the pre-issue planner already enforces the per-cycle and monthly budget |
| Data retained | provider event id, book, market, both prices, provider clock, local receipt, request id |

If any request would exceed the monthly reserve, the planner defers the cycle; that
is a valid outcome, not a failure.

## 4. Execution sequence (one run)

```powershell
# 1. authorisation recorded, HALT decision for the window documented
# 2. plan (no traffic yet)
python -m sports_edge_tennis.live.preissue_acquisition --plan ...
# 3. execute, bounded by wall clock and attempt cap
#    - identity resolution first, then prices
#    - every failure downgrades to UNAVAILABLE, never to a fabricated price
# 4. forecast + Manager on the frozen inputs
# 5. price admissibility via the accepted two-sided gate
# 6. publication gate (HALT must still block unless explicitly released for the window)
# 7. settle when the result is admitted
```

## 5. What is already proven locally and needs no further code

- pre-issue ordering, budget and attempt caps;
- durable observation storage with provider clocks;
- two-sided compatibility, freshness, expiry, suspension;
- delayed-receipt classification (recovery vs original evidence);
- pre-publication re-validation and bypass refusal;
- isolated delivery with identifier parity, retry safety and duplicate prevention;
- settlement idempotency.

Evidence: `private_operational_journey_20261214.py` and
`multi_fixture_operational_rehearsal_20261214.py`, both executed and retained.

## 6. Stop conditions

Abort and record if any of the following occurs:

- the fixture start passes before the forecast is locked;
- the two-sided price is not executable at publication (ordinary refusal — keep the
  record, do not retry with a different fixture);
- HALT is still in force at publication (expected unless released);
- any request would exceed the authorised ceiling;
- provider returns an entitlement or 403 error (classify, do not retry blindly).

## 7. Authorisations required

| Action | Authoriser |
|---|---|
| Supplier traffic for one fixture | Brian (and the account holder) |
| HALT release for the publication step | Operator, dated |
| Storing the private receipt | Operator (existing private channel) |

Until then this plan is inert and no supplier call is made.
