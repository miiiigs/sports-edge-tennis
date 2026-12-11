-- Rollback for 0029_input_generation_revisions.
--
-- Dropping the counters removes a protection, so it is only safe when no
-- revision-guarded private write is in flight. Triggers are removed by iterating
-- the same registered list the forward migration used.
BEGIN;

DO $$
DECLARE
    target_relation TEXT;
BEGIN
    FOR target_relation IN
        SELECT relation_name FROM input_generation_revisions ORDER BY relation_name
    LOOP
        EXECUTE format(
            'DROP TRIGGER IF EXISTS %I ON public.%I',
            'trg_' || target_relation || '_input_generation',
            target_relation
        );
    END LOOP;
END;
$$;

DROP FUNCTION bump_input_generation_revision();
DROP FUNCTION lock_input_generation_revisions();
DROP TABLE input_generation_revisions;

COMMIT;
