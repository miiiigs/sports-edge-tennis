-- Down for migration 0032.
--
-- Pending acquisition state is disposable runtime evidence: captured prices live in
-- odds_snapshots and attempts live in the request ledger. A downgrade refuses while
-- captured rows exist so the link to a capture cannot be discarded silently.
BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM acquisition_pending WHERE state = 'CAPTURED') THEN
        RAISE EXCEPTION 'refusing to drop acquisition_pending with captured rows';
    END IF;
END $$;

DROP TABLE acquisition_pending;

COMMIT;
