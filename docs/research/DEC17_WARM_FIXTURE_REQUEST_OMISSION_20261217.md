# Warm-cache all-board omission containment — December 17

Review-only operational hardening, based on accepted source 41ab593688671f4dab11b149f85a6a98631f24b8. Exact three source file Git blob SHA values matched the accepted artifact and the existing review parent before modification. PR #459 and deployed runner remain unchanged. No provider calls, production database operation, publication, migration or study activation.

## Causal defect and correction

The warm identity path skips discovery. If none of the requested bookmaker boards returns that cached fixture, the normal merge has no payload row to send to ingestion even when a successful nonempty board request covers its tournament. This can fail to carry the established requested-book-absent negative evidence into the withdrawal guard.

The correction produces a separate typed, raw-only omission record from the already validated warm identity and existing local request scope. It requires the exact requested plan bookmaker, covered tournament, successful nonempty response and valid receipt clock. An empty, failed, unrequested, deferred or otherwise unproven scope stays unknown. Already represented fixtures remain on the existing path. The canonical event mapping is rechecked before persistence; no new mapping, participant, market, quote or supplier generation is constructed. The local evidence origin and request scope are recorded in the payload; the established exact-feed withdrawal latch does the containment. Both normal ingestion and the isolated pending-review writer preserve the ownership boundary. No additional supplier requests or policy changes; no automated reopening.

## Local focused regression

Installed the exact accepted artifact into a disposable copy of the earlier verified wheel environment; overlaid only the three source modifications. Verified baseline test-file blob hashes against the immutable source; fetched matching conftest. Executed 93 tests from new warm omission suite, target-provider routing, prior warm cache, transport, inactive guard and withdrawal latch; **93 passed**, one new real PostgreSQL test intentionally deselected locally (no local PostgreSQL server). Includes two new full batch routing scenarios (normal and bounded busy slate). Real PostgreSQL CI separately tests raw storage, replay idempotency, no synthetic normalized odds, exact book containment, and preservation of original before-omission decision cutoff. The review-only CI also runs the full project suite against isolated PostgreSQL 18. No claim of completed remote acceptance until matching run receipts are available.

This is an additional proposed hardening change, not a release of the accepted immutable candidate, not a historical improvement in observed eight-selection results, and not commercial performance evidence.

## Exact review-head focused CI receipt

On commit `988719c27704ac47964a6b1126fcff252b9592ab`, the real PostgreSQL 18 focused job completed SUCCESS: **129 passed in 9.43s**, zero failures/skips reported. This includes the real cutoff and raw-only storage/idempotency acceptance that was deselected locally. The separate complete project acceptance job was still running when this receipt was recorded. PR #459 retained the original 41ab5936 head. Run: https://github.com/miiiigs/sports-edge-tennis/actions/runs/49978193984 ; exact focused job https://github.com/miiiigs/sports-edge-tennis/actions/runs/49978193984/job/154052645149 .
