-- R3A-B01A: preserve expired approval history and allow renewal with a new immutable ID.
-- Existing service transaction serializes issuance; active time window is checked in code.
-- No new permanent tables. Idempotent rebuild if migration ledger write is interrupted.
BEGIN IMMEDIATE;
CREATE TABLE site_activation_approvals_r3a_new (
  approval_id TEXT PRIMARY KEY,
  candidate_id TEXT NOT NULL,
  candidate_digest TEXT NOT NULL,
  actor TEXT NOT NULL,
  decision TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL
);
INSERT INTO site_activation_approvals_r3a_new
  (approval_id,candidate_id,candidate_digest,actor,decision,expires_at,created_at)
SELECT approval_id,candidate_id,candidate_digest,actor,decision,expires_at,created_at
  FROM site_activation_approvals;
DROP TABLE site_activation_approvals;
ALTER TABLE site_activation_approvals_r3a_new RENAME TO site_activation_approvals;
CREATE INDEX idx_site_activation_approvals_candidate ON site_activation_approvals (candidate_id,candidate_digest);
COMMIT;
