CREATE TABLE IF NOT EXISTS sites (
  site_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  slug TEXT NOT NULL,
  status TEXT NOT NULL,
  locale TEXT NOT NULL,
  theme TEXT NOT NULL,
  canonical_base TEXT
);

CREATE TABLE IF NOT EXISTS site_domains (
  host TEXT PRIMARY KEY,
  site_id TEXT NOT NULL,
  verified_at TEXT,
  is_primary INTEGER NOT NULL DEFAULT 0,
  surface TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS site_revisions (
  site_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  state TEXT NOT NULL,
  locale TEXT NOT NULL,
  configuration TEXT NOT NULL,
  published_at TEXT,
  reviewer TEXT,
  PRIMARY KEY (site_id, version, locale)
);

CREATE TABLE IF NOT EXISTS page_revisions (
  site_id TEXT NOT NULL,
  route TEXT NOT NULL,
  revision INTEGER NOT NULL,
  locale TEXT NOT NULL,
  seo TEXT NOT NULL,
  blocks TEXT NOT NULL,
  PRIMARY KEY (site_id, route, revision, locale)
);

CREATE TABLE IF NOT EXISTS published_pointers (
  site_id TEXT NOT NULL,
  locale TEXT NOT NULL,
  version INTEGER NOT NULL,
  PRIMARY KEY (site_id, locale)
);

CREATE TABLE IF NOT EXISTS portal_sessions (
  session_id TEXT PRIMARY KEY,
  subject_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  organization_id TEXT NOT NULL,
  id_token TEXT,
  expires_at INTEGER NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0,
  csrf_token TEXT,
  issuer TEXT,
  sid TEXT
);

CREATE TABLE IF NOT EXISTS leads (
  lead_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  site_id TEXT NOT NULL,
  consent_at TEXT NOT NULL,
  source TEXT NOT NULL,
  contact_encrypted TEXT NOT NULL,
  purpose TEXT NOT NULL,
  status TEXT NOT NULL,
  external_ref TEXT,
  dedupe_key TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  created_at TEXT NOT NULL,
  payload_hash TEXT,
  consent_withdrawn_at TEXT,
  UNIQUE (tenant_id, site_id, idempotency_key),
  UNIQUE (tenant_id, site_id, dedupe_key)
);

CREATE TABLE IF NOT EXISTS handoff_attempts (
  lead_id TEXT NOT NULL,
  attempt INTEGER NOT NULL,
  state TEXT NOT NULL,
  error TEXT,
  next_retry_at TEXT,
  idempotency_key TEXT NOT NULL,
  attempt_id TEXT,
  PRIMARY KEY (lead_id, attempt)
);

CREATE TABLE IF NOT EXISTS lead_outbox (
  event_id TEXT PRIMARY KEY,
  lead_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  site_id TEXT NOT NULL,
  operation TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  state TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (tenant_id, site_id, operation, idempotency_key)
);

CREATE TABLE IF NOT EXISTS lead_rate_limits (
  bucket TEXT NOT NULL,
  occurred_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
  event_id TEXT PRIMARY KEY,
  actor TEXT,
  tenant_id TEXT,
  resource TEXT NOT NULL,
  action TEXT NOT NULL,
  trace_id TEXT NOT NULL,
  occurred_at TEXT NOT NULL,
  detail TEXT
);

CREATE TABLE IF NOT EXISTS oidc_login_states (
  state TEXT PRIMARY KEY,
  nonce TEXT NOT NULL,
  code_verifier TEXT NOT NULL,
  client_id TEXT NOT NULL,
  redirect_uri TEXT NOT NULL,
  return_to TEXT NOT NULL,
  expires_at INTEGER NOT NULL,
  host TEXT,
  surface TEXT,
  browser_id TEXT
);

CREATE TABLE IF NOT EXISTS recent_launches (
  subject_id TEXT NOT NULL,
  organization_id TEXT NOT NULL,
  product_id TEXT NOT NULL,
  launched_at TEXT NOT NULL,
  PRIMARY KEY (subject_id, organization_id, product_id)
);
