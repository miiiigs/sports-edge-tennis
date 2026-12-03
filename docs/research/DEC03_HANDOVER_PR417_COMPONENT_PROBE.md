# Dec 3 handover — exact pricing candidate challenge

Base: PR417 497e8902cca7d18b181d6f32e755059e3b17ac00. This branch adds
tests only. The client's archived 5f59427 result is not treated as current
customer exposure. Positive roster/key order controls, explicitly conflicting
board order/replacement/duplicate, and missing-leg suspension are probed
separately for offered bet365 and reference pinnacle+30.

Source review finds that merge_oddspapi_odds_books retains discovery identity
while copying book payloads without comparing repeated participant IDs. It also
overwrites duplicate same-book payloads in list order. The candidate adapter
already uses explicit 121/122 keys. The real acquisition writer still skips
observations with no markets, although the candidate publication/read paths
can consume raw-only suspension evidence if it exists. The existing PR415
trace inserts that raw evidence directly in SQL, so it does not certify the
live acquisition writer supplies it.

Strict xfails are open acceptance defects, not a release pass. Unexpected
passes require removing the old characterization and investigating. This
component probe uses existing synthetic warm-cache mocks for reconciliation
and the persistence sink; it is NOT a PostgreSQL or real browser replay.
Required follow-up: exact two-role positive/withdrawal/reopening tape through
the actual writer and reader, delayed generation/order and pending-commit
checks, authentic delivery routes. No production calls or changes.
