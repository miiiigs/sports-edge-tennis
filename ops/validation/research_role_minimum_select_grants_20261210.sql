-- PREPARED ONLY. DO NOT APPLY WITHOUT EXPLICIT OWNER APPROVAL.
-- Minimum SELECT surface for the dedicated tennis_research role.
-- Scope: the strict Agent 2 original-support recovery path at 34c49d6
-- (manager_c_original_source, manager_c_challenger_history,
--  manager_c_identity_comparison, agent1_history, model_identity) plus the
-- publication-control HALT status read.
-- This file grants no INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES or TRIGGER.
-- It does not create or alter a role, password or database.
--
-- Apply only after the credential-rotation authorization and only as an
-- owner/administrator in a controlled session. Replace nothing below.

BEGIN;

GRANT CONNECT ON DATABASE railway TO tennis_research;
GRANT USAGE ON SCHEMA public TO tennis_research;

GRANT SELECT ON TABLE
    public.predictions,
    public.prediction_runs,
    public.prediction_run_targets,
    public.matches,
    public.match_versions,
    public.match_result_observations,
    public.match_stat_observations,
    public.manager_consensus_results,
    public.tournament_editions,
    public.rating_snapshots,
    public.players,
    public.player_source_ids,
    public.ingest_runs,
    public.model_identity_bridge_events,
    public.player_name_versions,
    public.player_alias_versions,
    public.player_aliases,
    public.match_version_sources,
    public.agent_config_versions,
    public.publication_control_events
TO tennis_research;

COMMIT;

-- After applying, run research_role_grant_verification_20261210.sql as an
-- administrator and verify every SELECT is true and every write privilege is
-- false. Then connect as tennis_research and run the strict preflight:
--   python -m sports_edge_tennis.ops.publication_control status
--   python ops/validation/a2_original_support_reconciliation_exec_20261210.py
-- The second command must reject any non-tennis_research session.
