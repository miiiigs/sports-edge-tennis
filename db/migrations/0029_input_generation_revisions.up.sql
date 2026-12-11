-- Transactional input-generation revision counters.
--
-- Replaces the full-relation reference guard as the production path while
-- keeping the same correctness contract. The reference guard in
-- src/sports_edge_tennis/validation/reference_generation_guard.py hashes every
-- input-bearing relation and takes SHARE locks on the tables themselves; that is
-- correct but costs a full scan per capture and per guarded write. This
-- migration makes the same information cheap to obtain.
--
-- Model
--   * one row per input-bearing relation in input_generation_revisions;
--   * a statement-level AFTER trigger on each relation increments that row for
--     INSERT, UPDATE, DELETE and TRUNCATE;
--   * a capture reads all counters in one statement (one MVCC snapshot) and
--     digests them;
--   * a guarded write locks the counter rows FOR SHARE, re-reads them and
--     compares. Any committed mutation since capture is therefore visible and
--     rejected, and any mutation that starts later blocks until the write
--     finishes. Only ~22 narrow rows are locked, never the data relations.
--
-- Why this is equivalent to the content digest
--   The reference guard hashes (xmin, row) for every row, so it reacts to any
--   insert, update, delete or truncate, including updates that restore the same
--   value. A bumped counter reacts to exactly the same events, and additionally
--   ignores storage-only rewrites (VACUUM FULL / CLUSTER) that change xmin
--   without changing any content, which is a false positive in the reference
--   guard rather than a lost protection.
--
-- Restore and recovery
--   Counter values live in the database and are therefore restored with a dump.
--   A stale token captured before a restore would match after restoring that
--   same dump, exactly as the reference digest would. Recovering from an
--   arbitrary restore still requires the independent, externally witnessed
--   recovery epoch that the Python guard enforces; the epoch is not derivable
--   from anything in this schema.
--
-- Deadlock discipline
--   A statement bumps only the row for its own relation, so two transactions
--   that touch relations in opposite order can deadlock exactly as ordinary row
--   locking can. PostgreSQL detects and aborts one of them; the rejected write
--   is retried by the caller. Guarded readers lock every row in a single
--   ORDER BY relation_name statement so their own lock order is deterministic.

BEGIN;

CREATE TABLE input_generation_revisions (
    relation_name TEXT PRIMARY KEY
        CHECK (btrim(relation_name) <> ''),
    revision BIGINT NOT NULL DEFAULT 0
        CHECK (revision >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

-- Authoritative input-bearing superset for A1/A2/A3 and target resolution.
-- Keep in sync with REFERENCE_RELATIONS in
-- src/sports_edge_tennis/validation/reference_generation_guard.py; the Python
-- guard fails closed if this set and the guard's expectation differ.
INSERT INTO input_generation_revisions (relation_name) VALUES
    ('agent_config_versions'),
    ('identity_resolution_candidates'),
    ('identity_resolution_events'),
    ('ingest_runs'),
    ('manager_policy_versions'),
    ('match_result_observations'),
    ('match_source_ids'),
    ('match_stat_observations'),
    ('match_version_sources'),
    ('match_versions'),
    ('matches'),
    ('model_identity_bridge_events'),
    ('player_alias_versions'),
    ('player_aliases'),
    ('player_name_versions'),
    ('player_source_ids'),
    ('players'),
    ('provider_fixture_metadata'),
    ('tournament_editions'),
    ('tournament_source_ids'),
    ('tournaments');

CREATE OR REPLACE FUNCTION bump_input_generation_revision()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    -- SECURITY DEFINER keeps least privilege intact: an ingestion login may
    -- write the guarded relation without holding UPDATE on the counter table,
    -- and cannot bump or reset counters on its own. The search path is pinned
    -- and the target relation is schema-qualified.
    UPDATE public.input_generation_revisions
       SET revision = revision + 1,
           updated_at = clock_timestamp()
     WHERE relation_name = TG_TABLE_NAME;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING
            MESSAGE = format(
                'input generation relation %I is not registered',
                TG_TABLE_NAME
            );
    END IF;
    RETURN NULL;
END;
$$;

-- The function owner must be the migration role that owns the counter table.
REVOKE ALL ON FUNCTION bump_input_generation_revision() FROM PUBLIC;

-- Least-privilege locking read. The runtime role has SELECT only on the
-- counter table and cannot take a row-level UPDATE lock directly. PostgreSQL
-- requires UPDATE privilege for SELECT ... FOR SHARE, so this SECURITY DEFINER
-- function performs the deterministic locking read as the owner and returns
-- only names and counters. The caller's transaction still owns the locks.
CREATE OR REPLACE FUNCTION lock_input_generation_revisions()
RETURNS TABLE(relation_name TEXT, revision BIGINT)
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT r.relation_name, r.revision
    FROM public.input_generation_revisions AS r
    ORDER BY r.relation_name
    FOR SHARE;
$$;

REVOKE ALL ON FUNCTION lock_input_generation_revisions() FROM PUBLIC;

-- Statement-level: a bulk load of ten thousand statistics rows costs one bump,
-- not ten thousand. TRUNCATE has no row form, so statement level is required
-- for complete coverage anyway.
DO $$
DECLARE
    target_relation TEXT;
BEGIN
    FOR target_relation IN
        SELECT relation_name FROM input_generation_revisions ORDER BY relation_name
    LOOP
        EXECUTE format(
            'CREATE TRIGGER %I AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE '
            'ON public.%I FOR EACH STATEMENT '
            'EXECUTE FUNCTION bump_input_generation_revision()',
            'trg_' || target_relation || '_input_generation',
            target_relation
        );
    END LOOP;
END;
$$;

COMMIT;
