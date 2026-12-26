CREATE TABLE IF NOT EXISTS content_entities (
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
  UNIQUE (entity_type, locale, stable_slug, tenant_id)
);

CREATE TABLE IF NOT EXISTS content_revisions (
  entity_id TEXT NOT NULL,
  revision INTEGER NOT NULL,
  edit_version INTEGER NOT NULL DEFAULT 1,
  source_revision TEXT,
  source_digest TEXT,
  field_provenance TEXT NOT NULL,
  typed_payload TEXT NOT NULL,
  actor TEXT NOT NULL,
  state TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (entity_id, revision)
);

CREATE TABLE IF NOT EXISTS content_site_bindings (
  site_id TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  pinned_revision INTEGER NOT NULL,
  published_pointer INTEGER,
  approved_override TEXT,
  visible INTEGER NOT NULL DEFAULT 1,
  ordering INTEGER NOT NULL DEFAULT 0,
  slug TEXT NOT NULL,
  edit_version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (site_id, entity_id, locale)
);

CREATE TABLE IF NOT EXISTS content_import_receipts (
  idempotency_key TEXT PRIMARY KEY,
  dry_run_hash TEXT NOT NULL,
  site_id TEXT NOT NULL,
  actor TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS showcase_org_halls (
  slug TEXT PRIMARY KEY,
  site_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  organization_id TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_content_entities_type ON content_entities (entity_type, state, archived);
CREATE INDEX IF NOT EXISTS idx_content_bindings_site ON content_site_bindings (site_id, locale, visible);
CREATE UNIQUE INDEX IF NOT EXISTS idx_content_bindings_slug ON content_site_bindings (site_id, locale, slug);
