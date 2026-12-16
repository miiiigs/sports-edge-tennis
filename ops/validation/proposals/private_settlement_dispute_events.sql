-- SUPERSEDED: promoted to
-- db/migrations/0028_private_settlement_dispute_events.up.sql. Retained as the
-- original private proposal for audit. Do not apply this file to a migrated
-- database; the manifest is the canonical source.
--
-- Private settlement acceptance schema. Deployment requires coordinated
-- migration numbering, role grants and rollback review on the integrated branch.
CREATE TABLE private_settlement_dispute_events (
    decision_id BIGINT NOT NULL REFERENCES decision_settlements(decision_id),
    original_result_id BIGINT NOT NULL REFERENCES match_result_observations(match_result_observation_id),
    conflicting_result_id BIGINT NOT NULL REFERENCES match_result_observations(match_result_observation_id),
    stored_status TEXT NOT NULL CHECK (stored_status IN ('WON','LOST','VOID','CANCELLED')),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (decision_id, conflicting_result_id),
    CHECK (original_result_id <> conflicting_result_id)
);
CREATE TRIGGER trg_private_settlement_disputes_append_only
    BEFORE UPDATE OR DELETE ON private_settlement_dispute_events
    FOR EACH ROW EXECUTE FUNCTION raise_append_only_mutation();
