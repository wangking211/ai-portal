-- 知习行官网 V1.0 contact form structured lead fields (additive, nullable).
-- Existing lead protocol (contact/purpose/consent) stays valid; fields are blanked on retention purge.
BEGIN IMMEDIATE;
ALTER TABLE leads ADD COLUMN full_name TEXT;
ALTER TABLE leads ADD COLUMN organization TEXT;
ALTER TABLE leads ADD COLUMN interests TEXT;
COMMIT;
