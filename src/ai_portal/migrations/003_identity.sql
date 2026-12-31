CREATE TABLE IF NOT EXISTS account_invitations (
  invite_id TEXT PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,
  username TEXT NOT NULL,
  display_name TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  roles TEXT NOT NULL,
  entitlements TEXT NOT NULL,
  organizations TEXT NOT NULL,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at INTEGER NOT NULL,
  used_at TEXT,
  used_subject_id TEXT,
  revoked_at TEXT
);

CREATE INDEX IF NOT EXISTS ix_account_invitations_username ON account_invitations(username);
CREATE INDEX IF NOT EXISTS ix_account_invitations_state ON account_invitations(expires_at, used_at, revoked_at);
