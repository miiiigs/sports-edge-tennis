-- Down for migration 0030.
--
-- Refuses to destroy receipt evidence. A nonempty authority ledger is an
-- admission record, not disposable schema: restore an approved recovery point
-- instead. The authority tables are private (no production deployment used this
-- path), so an empty ledger is the only automatic downgrade.

BEGIN;

DO $$
DECLARE
    evidence BIGINT;
BEGIN
    IF to_regclass('public.source_stat_receipt_history') IS NULL THEN
        RETURN;
    END IF;
    SELECT count(*) INTO evidence FROM source_stat_receipt_history;
    IF evidence = 0 AND to_regclass('public.source_stat_receipt_state') IS NOT NULL THEN
        SELECT count(*) INTO evidence FROM source_stat_receipt_state;
    END IF;
    IF evidence = 0 AND to_regclass('public.source_stat_conflict_quarantine') IS NOT NULL THEN
        SELECT count(*) INTO evidence FROM source_stat_conflict_quarantine;
    END IF;
    IF evidence = 0 AND to_regclass('public.source_stat_contest') IS NOT NULL THEN
        SELECT count(*) INTO evidence FROM source_stat_contest;
    END IF;
    IF evidence > 0 THEN
        RAISE EXCEPTION
            'Nonempty source-stat authority ledger (% rows): restore an approved recovery point; no destructive downgrade',
            evidence;
    END IF;
END $$;

DROP TABLE IF EXISTS source_stat_receipt_history;
DELETE FROM input_generation_revisions
 WHERE relation_name = 'source_stat_receipt_history';
DROP TABLE IF EXISTS source_stat_contest;
DROP TABLE IF EXISTS source_stat_conflict_quarantine;
DROP TABLE IF EXISTS source_stat_receipt_state;
DROP TABLE IF EXISTS reference_invalidation_generation;

COMMIT;
