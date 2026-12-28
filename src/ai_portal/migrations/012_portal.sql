-- AP-PORTAL-005R4: admin catalog keyset order (entity_type, stable_slug, entity_id) and per-entity binding lookups.
-- Indexes only; no data changes. Rollback: DROP INDEX for both, then delete this row from schema_migrations.

CREATE INDEX IF NOT EXISTS idx_content_entities_catalog ON content_entities (entity_type, stable_slug, entity_id);
CREATE INDEX IF NOT EXISTS idx_content_bindings_entity ON content_site_bindings (entity_id, site_id, locale);
