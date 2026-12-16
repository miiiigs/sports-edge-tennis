-- 0032: durable per-fixture acquisition pending projection.
--
-- The OddsPapi request ledger records billable attempts but carries no match id, so
-- it cannot answer "is this fixture still awaiting a price". This table is the
-- application-owned pending state: one row per (match, deadline), advanced by the
-- acquisition runtime from durable evidence only.
BEGIN;

CREATE TABLE acquisition_pending (
    acquisition_pending_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    match_id BIGINT NOT NULL REFERENCES matches(match_id),
    match_version_id BIGINT REFERENCES match_versions(match_version_id),
    deadline TIMESTAMPTZ NOT NULL,
    state TEXT NOT NULL CHECK (state IN
        ('PENDING','CAPTURED','EXPIRED','INVALIDATED','BUDGET_EXHAUSTED','ABANDONED')),
    attempt_count INTEGER NOT NULL DEFAULT 1 CHECK (attempt_count >= 0),
    last_attempt_at TIMESTAMPTZ NOT NULL,
    last_reason TEXT,
    evidence_sha256 TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_acquisition_pending_match_deadline UNIQUE (match_id, deadline),
    CONSTRAINT chk_acquisition_pending_captured_evidence
        CHECK (state <> 'CAPTURED' OR evidence_sha256 IS NOT NULL)
);

CREATE INDEX idx_acquisition_pending_state ON acquisition_pending (state, deadline);
CREATE INDEX idx_acquisition_pending_match ON acquisition_pending (match_id);

COMMIT;
