-- Private prospective decision-lineage view (proposal; not in the migration
-- manifest and not applied to production).
--
-- The legacy decisions.decision_policy_version_id column is empty because the
-- historical combined policy registry (decision_policy_versions) was never
-- populated. Effective lineage already exists in two separate registries:
--   * manager_consensus_results.manager_policy_version_id -> manager policy;
--   * decisions.market_policy_version_id -> market/value policy.
-- This view exposes both without inventing a historical assignment.

CREATE OR REPLACE VIEW decision_lineage_v1 AS
SELECT
    d.decision_id,
    d.prediction_run_id,
    d.match_id,
    d.manager_consensus_result_id,
    mcr.manager_policy_version_id,
    mp.policy_key AS manager_policy_key,
    mp.policy_version AS manager_policy_version,
    d.market_policy_version_id,
    mkt.policy_version AS market_policy_version,
    d.decision_policy_version_id AS legacy_decision_policy_version_id,
    CASE
        WHEN mcr.manager_policy_version_id IS NULL THEN 'UNKNOWN'
        ELSE 'MANAGER_POLICY_PRESENT'
    END AS manager_lineage_status,
    CASE
        WHEN d.market_policy_version_id IS NULL THEN 'UNKNOWN'
        ELSE 'MARKET_POLICY_PRESENT'
    END AS market_lineage_status
FROM decisions d
LEFT JOIN manager_consensus_results mcr
       ON mcr.manager_consensus_result_id = d.manager_consensus_result_id
LEFT JOIN manager_policy_versions mp
       ON mp.manager_policy_version_id = mcr.manager_policy_version_id
LEFT JOIN market_policy_versions mkt
       ON mkt.market_policy_version_id = d.market_policy_version_id;
