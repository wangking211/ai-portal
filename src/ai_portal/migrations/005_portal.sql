ALTER TABLE site_revisions ADD COLUMN schema_version TEXT NOT NULL DEFAULT 'portal.cms/v1';
ALTER TABLE page_revisions ADD COLUMN schema_version TEXT NOT NULL DEFAULT 'portal.cms/v1';

CREATE TABLE IF NOT EXISTS media_assets (
  site_id TEXT NOT NULL,
  asset_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  filename TEXT NOT NULL,
  mime TEXT NOT NULL,
  size INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  width INTEGER NOT NULL,
  height INTEGER NOT NULL,
  alt TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  license TEXT NOT NULL DEFAULT '',
  approval_state TEXT NOT NULL DEFAULT 'pending',
  created_by TEXT,
  approved_by TEXT,
  approved_at TEXT,
  created_at TEXT NOT NULL,
  storage_path TEXT NOT NULL,
  PRIMARY KEY (site_id, asset_id)
);

CREATE INDEX IF NOT EXISTS idx_media_assets_site_sha ON media_assets (site_id, sha256);
