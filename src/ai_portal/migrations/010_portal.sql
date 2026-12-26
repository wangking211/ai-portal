-- AP-PORTAL-005R1: owner-scoped entities, immutable site releases, scoped import receipts.
-- Backup first. Python post-migration remaps global IDs and isolates mixed-tenant bindings.

CREATE TABLE IF NOT EXISTS content_entities_bak_009 AS SELECT * FROM content_entities;
CREATE TABLE IF NOT EXISTS content_revisions_bak_009 AS SELECT * FROM content_revisions;
CREATE TABLE IF NOT EXISTS content_site_bindings_bak_009 AS SELECT * FROM content_site_bindings;
CREATE TABLE IF NOT EXISTS content_import_receipts_bak_009 AS SELECT * FROM content_import_receipts;

CREATE TABLE IF NOT EXISTS content_entities_v2 (
  entity_id TEXT PRIMARY KEY,
  entity_type TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  organization_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  stable_slug TEXT NOT NULL,
  source_owner TEXT,
  source_id TEXT,
  current_revision INTEGER NOT NULL DEFAULT 1,
  state TEXT NOT NULL,
  availability TEXT NOT NULL DEFAULT 'planned',
  archived INTEGER NOT NULL DEFAULT 0,
  import_hash TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  owner_scope TEXT NOT NULL,
  edit_generation INTEGER NOT NULL DEFAULT 1,
  public_alias TEXT NOT NULL
);

INSERT OR IGNORE INTO content_entities_v2 (
  entity_id, entity_type, tenant_id, organization_id, locale, stable_slug, source_owner, source_id,
  current_revision, state, availability, archived, import_hash, created_at, updated_at,
  owner_scope, edit_generation, public_alias
)
SELECT
  entity_id, entity_type, tenant_id, organization_id, locale, stable_slug, source_owner, source_id,
  current_revision, state, availability, archived, import_hash, created_at, updated_at,
  tenant_id || ':' || organization_id, 1, entity_id
FROM content_entities;

DROP TABLE content_entities;
ALTER TABLE content_entities_v2 RENAME TO content_entities;

ALTER TABLE content_site_bindings ADD COLUMN state TEXT NOT NULL DEFAULT 'draft';
ALTER TABLE content_site_bindings ADD COLUMN approved_digest TEXT;
ALTER TABLE content_site_bindings ADD COLUMN media_refs TEXT NOT NULL DEFAULT '[]';
ALTER TABLE content_site_bindings ADD COLUMN draft_override TEXT;

CREATE TABLE IF NOT EXISTS content_entity_aliases (
  alias_id TEXT NOT NULL,
  owner_scope TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (alias_id, owner_scope)
);

CREATE TABLE IF NOT EXISTS content_site_releases (
  release_id TEXT PRIMARY KEY,
  site_id TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  entity_revision INTEGER NOT NULL,
  published_override TEXT NOT NULL,
  slug TEXT NOT NULL,
  visible INTEGER NOT NULL,
  ordering INTEGER NOT NULL,
  media_refs TEXT NOT NULL,
  reviewed_by TEXT NOT NULL,
  reviewed_at TEXT NOT NULL,
  approved_digest TEXT NOT NULL,
  previous_release_id TEXT,
  publish_event INTEGER NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_release_pointers (
  site_id TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  current_release_id TEXT,
  generation INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (site_id, entity_id, locale)
);

CREATE TABLE IF NOT EXISTS content_scope_conflicts (
  conflict_id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL,
  detail TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_import_proofs (
  dry_run_hash TEXT PRIMARY KEY,
  site_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  organization_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  actor TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_import_receipts_v2 (
  tenant_id TEXT NOT NULL,
  site_id TEXT NOT NULL,
  actor TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  dry_run_hash TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, site_id, actor, idempotency_key)
);

INSERT OR IGNORE INTO content_import_receipts_v2 (tenant_id, site_id, actor, idempotency_key, dry_run_hash, result_json, created_at)
SELECT '', site_id, actor, idempotency_key, dry_run_hash, result_json, created_at FROM content_import_receipts;

CREATE INDEX IF NOT EXISTS idx_content_entities_type ON content_entities (entity_type, state, archived);
CREATE UNIQUE INDEX IF NOT EXISTS idx_content_owner_slug ON content_entities (owner_scope, entity_type, locale, stable_slug);
CREATE INDEX IF NOT EXISTS idx_content_releases_site ON content_site_releases (site_id, locale, entity_id, created_at);
CREATE INDEX IF NOT EXISTS idx_content_alias_entity ON content_entity_aliases (entity_id);
CREATE INDEX IF NOT EXISTS idx_content_bindings_site ON content_site_bindings (site_id, locale, visible);
