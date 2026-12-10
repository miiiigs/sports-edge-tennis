-- SUPERSEDED: promoted to db/migrations/0027_private_agent2_input_evidence.up.sql.
-- Retained as the original private proposal for audit. Do not apply this file
-- to a migrated database; the manifest is the canonical source.
--
-- Isolated acceptance only. Extends the evidence architecture without changing
-- the first-issued forward_originals contract or the production manifest.
-- Review roles, retention, backup and schema migration before activation.
CREATE TABLE private_agent2_input_evidence (
    prediction_id BIGINT PRIMARY KEY REFERENCES predictions(prediction_id),
    match_version_id BIGINT NOT NULL REFERENCES match_versions(match_version_id),
    payload BYTEA NOT NULL CHECK (octet_length(payload) BETWEEN 1 AND 1048576),
    payload_sha256 TEXT NOT NULL CHECK (payload_sha256 = encode(sha256(payload), 'hex')),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER trg_private_agent2_input_append_only
    BEFORE UPDATE OR DELETE ON private_agent2_input_evidence
    FOR EACH ROW EXECUTE FUNCTION raise_append_only_mutation();
