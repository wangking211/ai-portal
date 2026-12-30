-- Proposed B02B2B1 technical inbox. Apply only after 022 and B02B2A.
-- A receipt is a scoped irreversible veto for an EXACT source grant version.
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS showcase_revocation_receipts (
    source_product TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    work_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    grant_ref TEXT NOT NULL,
    grant_version INTEGER NOT NULL CHECK(typeof(grant_version)='integer' AND grant_version > 0),
    received_at TEXT NOT NULL,
    PRIMARY KEY(source_product,tenant_id,event_id)
);
CREATE INDEX IF NOT EXISTS idx_showcase_revocation_scope ON showcase_revocation_receipts
    (source_product,tenant_id,work_id,revision_id,grant_ref,grant_version);
CREATE TRIGGER IF NOT EXISTS r3a_showcase_revoked_grant_insert
BEFORE INSERT ON showcase_listings
WHEN EXISTS(SELECT 1 FROM showcase_revocation_receipts r
    WHERE r.source_product=NEW.owner_product AND r.tenant_id=NEW.tenant_id
    AND r.work_id=NEW.work_id AND r.revision_id=NEW.revision_id
    AND r.grant_ref=NEW.grant_ref AND r.grant_version=NEW.grant_version)
BEGIN
    SELECT RAISE(ABORT,'showcase_source_grant_revoked');
END;
CREATE TRIGGER IF NOT EXISTS r3a_showcase_revoked_grant_update
BEFORE UPDATE ON showcase_listings
WHEN NEW.state <> 'withdrawn'
 AND EXISTS(SELECT 1 FROM showcase_revocation_receipts r
    WHERE r.source_product=NEW.owner_product AND r.tenant_id=NEW.tenant_id
    AND r.work_id=NEW.work_id AND r.revision_id=NEW.revision_id
    AND r.grant_ref=NEW.grant_ref AND r.grant_version=NEW.grant_version)
BEGIN
    SELECT RAISE(ABORT,'showcase_source_grant_revoked');
END;
COMMIT;
