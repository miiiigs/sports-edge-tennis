-- Owner-managed source-stat authority state (migration 0030).
--
-- Replaces the former runtime CREATE TABLE IF NOT EXISTS path in
-- src/sports_edge_tennis/data/source_revision_authority.py. The runtime only
-- verifies these objects; it must never create schema.
--
-- The receipt history is the point-in-time record of every admission decision.
-- It is append-only (row UPDATE/DELETE refused) and is bound to the 0029 input
-- generation counters so that a contest or its resolution can never be invisible
-- to the reference guard even when no statistics row changes.
--
-- Ownership and grants are provided by the owner-managed role tooling
-- (ops/security), not here. The down path refuses to discard evidence and
-- requires an approved recovery point.

BEGIN;

CREATE TABLE source_stat_receipt_state (
    match_id BIGINT NOT NULL,
    source_system TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    accepted_revision BIGINT NOT NULL CHECK (accepted_revision >= 1),
    source_revision BIGINT,
    order_basis TEXT NOT NULL
        CHECK (order_basis IN ('SOURCE_REVISION', 'SOURCE_EFFECTIVE_TIME', 'LOCAL_RECEIPT')),
    receipt_observed_at TIMESTAMPTZ NOT NULL,
    receipt_as_of TIMESTAMPTZ NOT NULL,
    bundle_digest TEXT NOT NULL,
    player_1_id BIGINT NOT NULL,
    player_2_id BIGINT NOT NULL,
    accepted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (match_id, source_system, source_record_id),
    CHECK (player_1_id <> player_2_id)
);

CREATE TABLE source_stat_receipt_history (
    source_stat_receipt_history_id BIGSERIAL PRIMARY KEY,
    match_id BIGINT NOT NULL,
    source_system TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    revision BIGINT NOT NULL,
    source_revision BIGINT,
    receipt_observed_at TIMESTAMPTZ NOT NULL,
    receipt_as_of TIMESTAMPTZ NOT NULL,
    bundle_digest TEXT NOT NULL,
    accepted BOOLEAN NOT NULL,
    classification TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE source_stat_conflict_quarantine (
    source_stat_conflict_id BIGSERIAL PRIMARY KEY,
    match_id BIGINT NOT NULL,
    source_system TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    accepted_revision BIGINT NOT NULL,
    incoming_digest TEXT NOT NULL,
    accepted_digest TEXT NOT NULL,
    incoming_observed_at TIMESTAMPTZ NOT NULL,
    incoming_as_of TIMESTAMPTZ NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE source_stat_contest (
    match_id BIGINT NOT NULL,
    source_system TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    accepted_revision BIGINT NOT NULL,
    reason TEXT NOT NULL,
    contested_digest TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    resolved_at TIMESTAMPTZ,
    PRIMARY KEY (match_id, source_system, source_record_id)
);

CREATE TABLE reference_invalidation_generation (
    population TEXT PRIMARY KEY,
    generation BIGINT NOT NULL CHECK (generation >= 1),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

-- Point-in-time visibility: the newest recorded decision at or before a cutoff.
CREATE INDEX source_stat_history_pit_idx ON source_stat_receipt_history
(match_id, source_system, source_record_id, created_at DESC, source_stat_receipt_history_id DESC);
CREATE INDEX source_stat_history_match_idx ON source_stat_receipt_history
(match_id, created_at DESC);
CREATE INDEX source_stat_contest_active_idx ON source_stat_contest (match_id) WHERE active;

-- Evidence ledgers are append-only for row mutations. TRUNCATE remains an
-- owner/test-harness reset primitive, exactly as for the other 0005 ledgers.
CREATE TRIGGER trg_source_stat_receipt_history_append_only
AFTER UPDATE OR DELETE ON source_stat_receipt_history
FOR EACH ROW EXECUTE FUNCTION raise_append_only_mutation();
CREATE TRIGGER trg_source_stat_conflict_quarantine_append_only
AFTER UPDATE OR DELETE ON source_stat_conflict_quarantine
FOR EACH ROW EXECUTE FUNCTION raise_append_only_mutation();

-- The 0029 guard must see a contest-only mutation, even when no stat row changes.
INSERT INTO input_generation_revisions (relation_name)
VALUES ('source_stat_receipt_history');
CREATE TRIGGER trg_source_stat_receipt_history_input_generation
AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON source_stat_receipt_history
FOR EACH STATEMENT EXECUTE FUNCTION bump_input_generation_revision();

COMMIT;
