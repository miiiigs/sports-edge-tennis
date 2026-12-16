-- PROTOTYPE ONLY. Not a manifest migration or a production authorization.
-- Test database only. Never use this to enable publication.
CREATE TABLE pending_market_gate_prototype (
    match_id bigint NOT NULL,
    bookmaker text NOT NULL,
    generation bigint NOT NULL CHECK (generation > 0),
    state text NOT NULL CHECK (state IN ('PENDING','HELD','VERIFIED')),
    evidence_ref text,
    PRIMARY KEY (match_id,bookmaker),
    CHECK (state <> 'VERIFIED' OR (evidence_ref IS NOT NULL AND btrim(evidence_ref) <> ''))
);

-- Unknown or wider fixture membership: serialize broad and narrow work by book.
-- A broad hold invalidates previous fixture evidence; disposition never reopens.
CREATE TABLE pending_book_scope_prototype (
    bookmaker text PRIMARY KEY,
    generation bigint NOT NULL CHECK (generation >= 0),
    state text NOT NULL CHECK (state IN ('IDLE','PENDING')),
    scope_id uuid,
    CHECK (state <> 'PENDING' OR scope_id IS NOT NULL)
);
CREATE INDEX pending_book_scope_prototype_scope_idx ON pending_book_scope_prototype(scope_id);
