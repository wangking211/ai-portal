-- AP-PORTAL-006B-01-R3 A02-A04: unified release candidates, approvals, immutable activation snapshots
-- and the single per-scope activation root (pointer). Generic only; no per-kind tables/CRUD.
-- Rollback: restore pre-upgrade backup or drop these four tables on a copy after evidence export.
-- Existing legacy CMS/Showcase tables and R2A 018 shadow ledger are untouched.

CREATE TABLE IF NOT EXISTS site_activation_candidates (
  candidate_id TEXT PRIMARY KEY,
  candidate_digest TEXT NOT NULL UNIQUE,
  scope_key TEXT NOT NULL,
  site_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  organization_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  mode TEXT NOT NULL,
  shadow_run_id TEXT NOT NULL,
  source_snapshot TEXT NOT NULL,
  legacy_site_version TEXT,
  config_digest TEXT NOT NULL,
  schema_digest TEXT NOT NULL,
  bundle_digest TEXT NOT NULL,
  target_baseline TEXT NOT NULL,
  expected_generation INTEGER NOT NULL,
  manifest_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'prepared',
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS site_activation_approvals (
  approval_id TEXT PRIMARY KEY,
  candidate_id TEXT NOT NULL,
  candidate_digest TEXT NOT NULL,
  actor TEXT NOT NULL,
  decision TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (candidate_id, candidate_digest)
);

CREATE TABLE IF NOT EXISTS site_activations (
  activation_id TEXT PRIMARY KEY,
  scope_key TEXT NOT NULL,
  site_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  organization_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  generation INTEGER NOT NULL,
  kind TEXT NOT NULL,
  prior_activation_id TEXT,
  candidate_id TEXT,
  approval_ref TEXT,
  idempotency_key TEXT NOT NULL,
  reason TEXT,
  writer_mode TEXT NOT NULL,
  manifest_json TEXT NOT NULL,
  manifest_digest TEXT NOT NULL,
  config_digest TEXT NOT NULL,
  schema_digest TEXT NOT NULL,
  source_snapshot TEXT NOT NULL,
  legacy_site_version TEXT,
  bundle_digest TEXT NOT NULL,
  activated_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (scope_key, generation),
  UNIQUE (scope_key, idempotency_key)
);

CREATE TABLE IF NOT EXISTS site_activation_roots (
  scope_key TEXT PRIMARY KEY,
  site_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  organization_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  writer_mode TEXT NOT NULL,
  generation INTEGER NOT NULL,
  activation_id TEXT,
  manifest_digest TEXT,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_site_activation_candidates_scope ON site_activation_candidates (scope_key, status);
CREATE INDEX IF NOT EXISTS idx_site_activations_scope_gen ON site_activations (scope_key, generation DESC);
CREATE INDEX IF NOT EXISTS idx_site_activation_approvals_candidate ON site_activation_approvals (candidate_id, candidate_digest);
