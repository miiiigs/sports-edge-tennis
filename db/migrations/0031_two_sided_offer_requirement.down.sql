-- Down for migration 0031.
--
-- The flag only tightens or relaxes a policy contract; dropped decisions are not
-- affected because the persisted decision keeps its own market_policy_version_id.
BEGIN;

ALTER TABLE market_policy_versions
    DROP COLUMN IF EXISTS odds_two_sided_required;

COMMIT;
