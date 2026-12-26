-- AP-PORTAL-005R2: scope conflicts become an operator worklist. Conflicted bindings stay isolated
-- from public reads until a human resolves them; nothing is merged automatically.

ALTER TABLE content_scope_conflicts ADD COLUMN site_id TEXT;
ALTER TABLE content_scope_conflicts ADD COLUMN kind TEXT NOT NULL DEFAULT 'mixed_scope';
ALTER TABLE content_scope_conflicts ADD COLUMN state TEXT NOT NULL DEFAULT 'open';
ALTER TABLE content_scope_conflicts ADD COLUMN resolution TEXT;
ALTER TABLE content_scope_conflicts ADD COLUMN resolved_by TEXT;
ALTER TABLE content_scope_conflicts ADD COLUMN resolved_at TEXT;

CREATE INDEX IF NOT EXISTS idx_content_conflicts_open ON content_scope_conflicts (state, entity_id, site_id);
