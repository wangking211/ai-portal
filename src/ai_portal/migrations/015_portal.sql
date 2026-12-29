-- AP-PORTAL-006A/R3 P0: generic content relations for backlinks and unpublish/revocation impact.
-- Derived index only (rebuildable from content_revisions); no source data is copied or changed.
-- Rollback: DROP TABLE content_relations; the rest of the content envelope is unaffected.

CREATE TABLE IF NOT EXISTS content_relations (
  from_entity_id TEXT NOT NULL,
  relation_type TEXT NOT NULL,
  target_type TEXT NOT NULL,
  to_ref TEXT NOT NULL,
  to_entity_id TEXT,
  owner_scope TEXT NOT NULL,
  revision INTEGER NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (from_entity_id, relation_type, to_ref)
);

CREATE INDEX IF NOT EXISTS idx_content_relations_target ON content_relations (owner_scope, target_type, to_ref);
CREATE INDEX IF NOT EXISTS idx_content_relations_entity ON content_relations (to_entity_id);
CREATE INDEX IF NOT EXISTS idx_content_relations_from ON content_relations (from_entity_id, relation_type);
