-- Immutable Agent 2 request-time input evidence.
--
-- Promotes the verified private proposal
-- ops/validation/proposals/private_agent2_input_evidence.sql into the ordered
-- production manifest. The evidence row binds one-to-one to the immutable
-- prediction it explains and retains the exact bytes the model consumed, so an
-- original-input replay never has to re-read current tables or current code.
--
-- Guarantees enforced here rather than by convention:
--   * one evidence row per prediction (primary key + foreign key);
--   * the bound match version must exist;
--   * payload is bounded and non-empty;
--   * payload_sha256 must equal the digest of the stored payload, so a partial
--     or forged write is rejected by the database itself;
--   * the row is write-once: UPDATE and DELETE are refused by the shared
--     0005_append_only_enforcement_and_lock_guards trigger function.
--
-- The table is additive and touches no existing relation, so it is forward-safe
-- on a populated database and its rollback is a plain DROP.

BEGIN;

CREATE TABLE private_agent2_input_evidence (
    prediction_id BIGINT PRIMARY KEY
        REFERENCES predictions (prediction_id),
    match_version_id BIGINT NOT NULL
        REFERENCES match_versions (match_version_id),
    payload BYTEA NOT NULL
        CHECK (octet_length(payload) BETWEEN 1 AND 1048576),
    payload_sha256 TEXT NOT NULL
        CHECK (payload_sha256 = encode(sha256(payload), 'hex')),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

-- Supports "which evidence rows exist for this match version" audits without a
-- sequential scan of the evidence payloads.
CREATE INDEX ix_private_agent2_input_evidence_match_version
    ON private_agent2_input_evidence (match_version_id);

CREATE TRIGGER trg_private_agent2_input_evidence_append_only
    BEFORE UPDATE OR DELETE ON private_agent2_input_evidence
    FOR EACH ROW EXECUTE FUNCTION raise_append_only_mutation();

COMMIT;
