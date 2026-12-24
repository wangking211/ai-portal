-- Identity authority (Auth process only)
CREATE TABLE IF NOT EXISTS users (
  subject_id TEXT PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  display_name TEXT NOT NULL,
  email TEXT,
  tenant_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  roles TEXT NOT NULL,
  entitlements TEXT NOT NULL,
  organizations TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS oauth_codes (
  code TEXT PRIMARY KEY,
  client_id TEXT NOT NULL,
  redirect_uri TEXT NOT NULL,
  scope TEXT,
  subject_id TEXT NOT NULL,
  nonce TEXT,
  code_challenge TEXT,
  code_challenge_method TEXT,
  auth_time INTEGER,
  expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS oauth_tokens (
  access_token TEXT PRIMARY KEY,
  refresh_token TEXT,
  client_id TEXT NOT NULL,
  subject_id TEXT,
  scope TEXT,
  expires_at INTEGER NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS auth_sessions (
  session_id TEXT PRIMARY KEY,
  subject_id TEXT NOT NULL,
  auth_time INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS used_nonces (
  client_id TEXT NOT NULL,
  nonce TEXT NOT NULL,
  PRIMARY KEY (client_id, nonce)
);

-- Portal business data
CREATE TABLE IF NOT EXISTS sites (
  site_id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL,
  slug TEXT NOT NULL,
  status TEXT NOT NULL,
  locale TEXT NOT NULL,
  theme TEXT NOT NULL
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
  revoked INTEGER NOT NULL DEFAULT 0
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
  UNIQUE (tenant_id, idempotency_key),
  UNIQUE (tenant_id, site_id, dedupe_key)
);

CREATE TABLE IF NOT EXISTS handoff_attempts (
  lead_id TEXT NOT NULL,
  attempt INTEGER NOT NULL,
  state TEXT NOT NULL,
  error TEXT,
  next_retry_at TEXT,
  idempotency_key TEXT NOT NULL,
  PRIMARY KEY (lead_id, attempt)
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
  expires_at INTEGER NOT NULL
);
