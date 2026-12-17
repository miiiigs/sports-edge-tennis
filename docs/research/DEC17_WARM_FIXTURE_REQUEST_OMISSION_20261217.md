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

## Full suite and immutable installed-artifact receipt

Exact source `988719c27704ac47964a6b1126fcff252b9592ab`, tree `b7b9d48e1abf4f71d98e5eba3e1ceac2d2cfbe35`: PostgreSQL 18 full project CI **4050 passed, 4 subtests passed, 1 skipped, zero failures/errors**, 386.10 seconds, 31 warnings (pytest JUnit property-format warnings and known disposable schema-harness rebuild warning). JUnit artifact 17082685006 independently downloaded and verified ZIP SHA-256 `eba616320b43ba890573706679c1e533a6568068acdcc30c41de8ddd06677c07`; XML records 4055 tests including subtests, 1 skip, 0 failures, 0 errors. The sole skip is `tests.test_credential_rotation_rehearsal::test_rotation_accepts_new_and_rejects_old` because the disposable PostgreSQL loopback uses trust; separately scheduled exact-source SCRAM TCP test. This does not mean production credential rotation occurred.

Full suite: https://github.com/miiiigs/sports-edge-tennis/actions/runs/49978193984/job/154052644738 . JUnit artifact: https://github.com/miiiigs/sports-edge-tennis/actions/runs/49978193984/artifacts/17082685006 .

Exact-source wheel built/installed with prior accepted runtime constraints. Independent artifact download verified outer archive hash `cf1e1fc8658420b02456296591774049b38935fb5f4d79c10052a7282130579d` and inner wheel SHA-256 `2b7b8abd32233c8e571777a6b62858bee0890297c1d6e38748e562085bb45175` (1,428,526 bytes), source and tree text matches. Runtime imports/pip check succeeded, installed wheel 22/22 synthetic tests passed, one native PostgreSQL test intentionally deselected in this artifact-only lane and already passed in focused PostgreSQL CI. Run https://github.com/miiiigs/sports-edge-tennis/actions/runs/49979430774 ; artifact https://github.com/miiiigs/sports-edge-tennis/actions/runs/49979430774/artifacts/17082845902 .

This supplies native and independently hash-checked artifact acceptance of the review hardening, not authority to change PR #459, production, migration, security configuration, commercial policy or HALT.
