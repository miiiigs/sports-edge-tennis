-- Authorized scope: December 7–10 restricted historical evidence only.
-- Addendum to research_role_minimum_select_grants_20261210.sql.
-- Execute only after backup/restore and credential-containment acceptance,
-- in the controlled administrator session against the primary railway DB.
-- Verify effective privileges first. Never grant access to other tables,
-- grant options, write rights, role membership or ownership here.
BEGIN;
DO $$
DECLARE
    relation_name text;
    relation_id oid;
BEGIN
    IF current_database() <> 'railway' THEN
        RAISE EXCEPTION 'unexpected database';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = 'tennis_research'
            AND rolcanlogin AND NOT rolsuper AND NOT rolcreaterole
            AND NOT rolcreatedb AND NOT rolreplication AND NOT rolbypassrls
    ) THEN
        RAISE EXCEPTION 'dedicated restricted login role required';
    END IF;
    IF has_schema_privilege('tennis_research', 'public', 'CREATE') THEN
        RAISE EXCEPTION 'research role has schema CREATE';
    END IF;
    FOREACH relation_name IN ARRAY ARRAY[
        'match_source_ids', 'raw_odds_observations',
        'odds_snapshots', 'provider_bookmaker_mappings'
    ]
    LOOP
        relation_id := to_regclass(format('public.%I', relation_name));
        IF relation_id IS NULL THEN
            RAISE EXCEPTION 'required relation missing: %', relation_name;
        END IF;
        IF has_table_privilege('tennis_research', relation_id,
            'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') THEN
            RAISE EXCEPTION 'unexpected research write capability: %', relation_name;
        END IF;
        IF NOT has_table_privilege('tennis_research', relation_id, 'SELECT') THEN
            EXECUTE format('GRANT SELECT ON TABLE public.%I TO tennis_research', relation_name);
        END IF;
        IF NOT has_table_privilege('tennis_research', relation_id, 'SELECT') THEN
            RAISE EXCEPTION 'research SELECT verification failed: %', relation_name;
        END IF;
    END LOOP;
END $$;
COMMIT;

-- Do not equate these effective privileges with an actual login check.
-- Use the actual dedicated role and PR447 three-slot CLI after provisioning.
-- Re-run the global read-only verification SQL after applying these grants.
