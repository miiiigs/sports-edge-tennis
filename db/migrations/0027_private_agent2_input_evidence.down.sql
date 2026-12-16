-- Rollback for 0027_private_agent2_input_evidence.
--
-- Declared evidence is an audit asset: refuse to discard collected rows in the
-- same way 0026 refuses to drop collected forward evidence. An operator must
-- archive and empty the table explicitly before downgrading.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM private_agent2_input_evidence) THEN
        RAISE EXCEPTION 'refusing to drop collected Agent 2 input evidence';
    END IF;
END $$;
DROP TABLE private_agent2_input_evidence;
COMMIT;
