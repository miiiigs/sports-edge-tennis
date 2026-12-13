-- Migration 0031: policy-controlled two-sided offered-offer requirement.
--
-- A decision may only be supported by a *complete* observation of the offered
-- book: both sides, same book, same market, same observation, market open, not
-- crossed and inside the policy staleness window. The requirement is opt-in per
-- Market policy version so existing accepted policies keep their exact behaviour
-- and every decision records which contract it was evaluated under.
BEGIN;

ALTER TABLE market_policy_versions
    ADD COLUMN odds_two_sided_required BOOLEAN NOT NULL DEFAULT FALSE;

COMMIT;
