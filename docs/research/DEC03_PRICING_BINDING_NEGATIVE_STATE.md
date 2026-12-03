# Narrow Dec3 pricing correction

Stacked on PR429 component probe. Compare explicit repeated ordered roster,
tournament/sport IDs and equivalent UTC schedule instants before board merge.
Hold all represented books on identity conflict, and conflicting versions of
the same bookmaker within an unordered batch. Preserve a local hold marker
and conflicting payloads; do not fabricate a provider flag or quote. Persist
returned book observations without normalized pairs, and recognize the local
hold at the existing raw-lineage read guard. Do not create observations for
absent books. Existing sparse discovery/cache contract is unchanged.

No claim of end-to-end safety: the warm-cache reconciliation can still reject
an event before raw storage; absent response scope, alternative merge helper,
per-book receipt clocks, trustworthy provider generation ordering, pending
commit visibility, actual same-book complete reopening and concurrent
publication require further acceptance. In particular receive-time order is
not provider generation order. Do not deploy or reopen offers. No threshold
changes, schema changes, provider calls or production writes.
