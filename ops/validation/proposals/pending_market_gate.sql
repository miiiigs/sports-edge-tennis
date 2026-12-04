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
