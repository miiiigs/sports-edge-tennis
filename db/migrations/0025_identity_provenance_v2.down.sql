-- Reverse 0025_identity_provenance_v2.
--
-- Preserve identity provenance and version history. After activation, prefer
-- disabling the new runtime over removing the additive schema. An empty
-- clean-room database may still be downgraded for compatibility tests.
BEGIN;

DO $identity_guard$
BEGIN
    IF EXISTS (SELECT 1 FROM identity_resolution_provenance)
       OR EXISTS (SELECT 1 FROM player_name_versions)
       OR EXISTS (SELECT 1 FROM player_alias_versions) THEN
        RAISE EXCEPTION 'refusing to drop collected identity provenance or version history';
    END IF;
END $identity_guard$;

DROP TABLE IF EXISTS identity_resolution_provenance;

DROP TRIGGER IF EXISTS trg_player_aliases_identity_guard ON player_aliases;
DROP FUNCTION IF EXISTS guard_player_alias_identity();

DROP TRIGGER IF EXISTS trg_player_aliases_version_after_insert ON player_aliases;
DROP FUNCTION IF EXISTS capture_player_alias_version();

DROP TRIGGER IF EXISTS trg_players_name_version_after_update ON players;
DROP TRIGGER IF EXISTS trg_players_name_version_after_insert ON players;
DROP FUNCTION IF EXISTS capture_player_name_version();

DROP TABLE IF EXISTS player_alias_versions;
DROP TABLE IF EXISTS player_name_versions;

COMMIT;
