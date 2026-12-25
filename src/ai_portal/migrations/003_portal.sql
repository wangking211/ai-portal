ALTER TABLE portal_sessions ADD COLUMN surface TEXT;
ALTER TABLE portal_sessions ADD COLUMN host TEXT;
ALTER TABLE portal_sessions ADD COLUMN client_id TEXT;
ALTER TABLE site_revisions ADD COLUMN edit_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE leads ADD COLUMN notice_version TEXT;
ALTER TABLE leads ADD COLUMN receipt_token_hash TEXT;
ALTER TABLE leads ADD COLUMN consent_state TEXT;
