-- Durable settlement dispute events.
--
-- Promotes the verified private proposal
-- ops/validation/proposals/private_settlement_dispute_events.sql into the
-- ordered production manifest.
--
-- Background: when a second, conflicting result observation arrives for a match
-- that already settled a decision, the runtime must not silently re-settle or
-- overwrite the stored outcome. It records the dispute here and leaves the
-- original settlement untouched; unrelated settlements in the same cycle keep
-- progressing. The event is append-only so the audit trail cannot be rewritten.
--
-- Guarantees enforced by the database:
--   * the disputed decision and both result observations must exist;
--   * the stored status is one of the four settleable outcomes;
--   * a record cannot dispute itself;
--   * the same conflicting observation cannot be recorded twice for a decision;
--   * UPDATE and DELETE are refused.

BEGIN;

CREATE TABLE private_settlement_dispute_events (
    decision_id BIGINT NOT NULL
        REFERENCES decision_settlements (decision_id),
    original_result_id BIGINT NOT NULL
        REFERENCES match_result_observations (match_result_observation_id),
    conflicting_result_id BIGINT NOT NULL
        REFERENCES match_result_observations (match_result_observation_id),
    stored_status TEXT NOT NULL
        CHECK (stored_status IN ('WON', 'LOST', 'VOID', 'CANCELLED')),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (decision_id, conflicting_result_id),
    CHECK (original_result_id <> conflicting_result_id)
);

-- Supports "which decisions does this conflicting observation affect" audits.
CREATE INDEX ix_private_settlement_dispute_events_conflicting_result
    ON private_settlement_dispute_events (conflicting_result_id);

CREATE TRIGGER trg_private_settlement_dispute_events_append_only
    BEFORE UPDATE OR DELETE ON private_settlement_dispute_events
    FOR EACH ROW EXECUTE FUNCTION raise_append_only_mutation();

COMMIT;
