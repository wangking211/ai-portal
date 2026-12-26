ALTER TABLE site_domains ADD COLUMN owner TEXT;
ALTER TABLE site_domains ADD COLUMN verification_state TEXT NOT NULL DEFAULT 'unverified';
ALTER TABLE site_domains ADD COLUMN challenge_hash TEXT;
ALTER TABLE site_domains ADD COLUMN challenge_expires_at TEXT;
ALTER TABLE site_domains ADD COLUMN tls_state TEXT NOT NULL DEFAULT 'pending';
ALTER TABLE site_domains ADD COLUMN canonical_origin TEXT;
ALTER TABLE site_domains ADD COLUMN last_checked_at TEXT;
ALTER TABLE site_domains ADD COLUMN redirect_policy TEXT NOT NULL DEFAULT 'none';

UPDATE site_domains
SET verification_state = 'verified',
    tls_state = 'ready',
    last_checked_at = verified_at
WHERE verified_at IS NOT NULL AND verified_at != '';
