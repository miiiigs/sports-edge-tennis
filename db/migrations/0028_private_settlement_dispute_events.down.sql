-- Rollback for 0028_private_settlement_dispute_events.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM private_settlement_dispute_events) THEN
        RAISE EXCEPTION 'refusing to drop recorded settlement disputes';
    END IF;
END $$;
DROP TABLE private_settlement_dispute_events;
COMMIT;
