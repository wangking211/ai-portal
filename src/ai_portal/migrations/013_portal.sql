-- AP-PORTAL-006A-R1: outbox lease/fencing + lead consent version/retention support (reuses existing tables).
-- Columns only; no data rewrite. Rollback: restore pre-upgrade backup or drop the added columns on a copy.
-- Existing rows keep NULL lease fields, consent_id NULL (fallback lead_id), consent_version default 1 and no retention deadline.

ALTER TABLE lead_outbox ADD COLUMN lease_owner TEXT;
ALTER TABLE lead_outbox ADD COLUMN lease_expires_at TEXT;
ALTER TABLE lead_outbox ADD COLUMN fencing_token INTEGER NOT NULL DEFAULT 0;
ALTER TABLE lead_outbox ADD COLUMN updated_at TEXT;
ALTER TABLE leads ADD COLUMN consent_id TEXT;
ALTER TABLE leads ADD COLUMN consent_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE leads ADD COLUMN retention_expires_at TEXT;
ALTER TABLE leads ADD COLUMN retention_purged_at TEXT;

CREATE INDEX IF NOT EXISTS idx_lead_outbox_due ON lead_outbox (state, lease_expires_at, created_at);
