# December 4 isolated pricing integration boundary

PR445 exact f000f5f0 passed CI; this branch extends that cumulative pricing stack with the real merge, reconciliation, adapter and PostgreSQL writer. Existing controlled trace used directly seeded odds. The new trace exercises both offered and reference roles separately, committed raw-only withdrawal, duplicate replay, delayed open containment and immutable issue history. Synthetic data only.

The pending transaction test records a known unresolved MVCC gap: a separate reader cannot see a negative raw row before commit. This is explicitly NOT safety acceptance. An agreed writer/reader fence covering receipt through commit, rollback and all entrypoints is required; provider generation is still unknown, and no reopening is authorized. A green test here is evidence of the gap, not proof it is fixed.

Production baseline ad65894f553d550d647341bf601e1ef92851b95a and pricing stack f000f5f0 diverge at b6b7e506687172a0b08441bb006013d131a19fcd. Do not wholesale merge research/operations stacks: the pricing baseline lacks prospective_manager_capture and pending_recovery_triage, while production lacks some pricing branch features. An explicit production-parity integration, schema compatibility check and rollback are prerequisites to release. No production changes or migrations are authorized.
