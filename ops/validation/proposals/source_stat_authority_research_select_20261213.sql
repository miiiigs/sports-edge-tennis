-- PROPOSAL ONLY — do not execute without explicit owner authorization.
--
-- Restricted research replay on the migration-0030 schema needs SELECT on the
-- receipt ledger so a contested fixture can be reproduced at its original
-- cutoff. The authority objects are owner-provisioned and are deliberately not
-- part of the default research matrix (39 tables). Granting this would make 40.
--
-- Preconditions before an owner applies this:
--   1. migration 0030 applied and verified;
--   2. an approved operational reason for replaying receipt decisions;
--   3. the declared RESEARCH_TABLES matrix in ops/security updated in the same
--      reviewed change, with a source-reference test for each new read path;
--   4. restricted-role write denial re-verified after the grant.
--
-- The author of the 2026-12-13 private change did not apply this grant and did
-- not modify production.

GRANT SELECT ON public.source_stat_receipt_history TO tennis_research;
