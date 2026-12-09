-- PREPARED ONLY. Read-only verification; run as an administrator after the
-- minimum grants are approved and applied. This file changes nothing.

-- 1. Connection and schema-level sentinels.
SELECT
    has_database_privilege('tennis_research', 'railway', 'CONNECT') AS connect_ok,
    has_schema_privilege('tennis_research', 'public', 'USAGE') AS schema_usage_ok,
    has_schema_privilege('tennis_research', 'public', 'CREATE') AS schema_create_should_be_false;

-- 2. Required SELECT surface. Absent relations are explicit schema gaps,
-- not permission passes. Report them without aborting the remaining checks.
WITH expected(table_name) AS (
    VALUES
        ('predictions'), ('prediction_runs'), ('prediction_run_targets'),
        ('matches'), ('match_versions'), ('match_result_observations'),
        ('match_stat_observations'), ('manager_consensus_results'),
        ('tournament_editions'), ('rating_snapshots'), ('players'),
        ('player_source_ids'), ('ingest_runs'), ('model_identity_bridge_events'),
        ('player_name_versions'), ('player_alias_versions'), ('player_aliases'),
        ('match_version_sources'), ('agent_config_versions'),
        ('publication_control_events'), ('match_source_ids'),
        ('raw_odds_observations'), ('odds_snapshots'), ('provider_bookmaker_mappings')
), resolved AS (
    SELECT table_name, to_regclass(format('public.%I', table_name)) AS relation_id
    FROM expected
)
SELECT table_name,
       relation_id IS NOT NULL AS relation_exists,
       CASE WHEN relation_id IS NULL THEN NULL
            ELSE has_table_privilege('tennis_research', relation_id, 'SELECT') END AS select_ok,
       CASE WHEN relation_id IS NULL THEN 'MISSING_RELATION'
            WHEN has_table_privilege('tennis_research', relation_id, 'SELECT')
                 THEN 'SELECT_GRANTED'
            ELSE 'SELECT_DENIED' END AS verification_status
FROM resolved
ORDER BY table_name;

-- 3. Write-privilege census. Every write flag must be false.
SELECT c.relname,
       has_table_privilege('tennis_research', c.oid, 'INSERT') AS insert_ok,
       has_table_privilege('tennis_research', c.oid, 'UPDATE') AS update_ok,
       has_table_privilege('tennis_research', c.oid, 'DELETE') AS delete_ok,
       has_table_privilege('tennis_research', c.oid, 'TRUNCATE') AS truncate_ok,
       has_table_privilege('tennis_research', c.oid, 'REFERENCES') AS references_ok,
       has_table_privilege('tennis_research', c.oid, 'TRIGGER') AS trigger_ok
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relkind IN ('r', 'p', 'v', 'm')
ORDER BY c.relname;

-- 4. Negative test, executed as the actual tennis_research login (not SET ROLE
--    from an owner session):
--    SET default_transaction_read_only = on;
--    SELECT count(*) FROM public.decisions;
--    Expected: ERROR 42501 permission denied for table decisions.
--    Record only the SQLSTATE and boolean rejection, never the credential.
