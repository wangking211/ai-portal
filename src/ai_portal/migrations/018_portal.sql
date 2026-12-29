-- AP-PORTAL-006B-01-R2A SH06: minimal durable shadow-migration ledger (no per-kind storage).
-- Generic run/checkpoint, item mapping/quarantine and site bundle manifest tables. Shadow-only;
-- legacy CMS/showcase remain the single write authority and no public pointer is created here.
-- Removal plan: R3 cutover/reconcile closes shadow runs; these ledger tables can then be dropped
-- after evidence export. Rollback: restore pre-upgrade backup or drop these three tables.

CREATE TABLE IF NOT EXISTS shadow_import_runs (
  run_id TEXT PRIMARY KEY,
  plan_hash TEXT NOT NULL,
  source_snapshot TEXT NOT NULL,
  target_baseline TEXT NOT NULL,
  schema_digest TEXT NOT NULL,
  site_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  status TEXT NOT NULL,
  checkpoint_index INTEGER NOT NULL DEFAULT 0,
  total_items INTEGER NOT NULL DEFAULT 0,
  counts_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shadow_import_items (
  run_id TEXT NOT NULL,
  legacy_key_hash TEXT NOT NULL,
  legacy_kind TEXT NOT NULL,
  stable_key TEXT NOT NULL,
  target_entity_id TEXT,
  legacy_version TEXT,
  source_digest TEXT NOT NULL,
  target_revision INTEGER,
  action TEXT NOT NULL,
  status TEXT NOT NULL,
  error_code TEXT,
  visibility TEXT,
  route TEXT,
  provenance_json TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL,
  PRIMARY KEY (run_id, legacy_key_hash)
);

CREATE TABLE IF NOT EXISTS shadow_site_bundles (
  site_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  legacy_version TEXT NOT NULL,
  config_digest TEXT NOT NULL,
  bundle_digest TEXT NOT NULL,
  manifest_json TEXT NOT NULL,
  run_id TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (site_id, locale, legacy_version, config_digest)
);

CREATE INDEX IF NOT EXISTS idx_shadow_items_run ON shadow_import_items (run_id, status, legacy_kind);
CREATE INDEX IF NOT EXISTS idx_shadow_runs_status ON shadow_import_runs (status, updated_at);
