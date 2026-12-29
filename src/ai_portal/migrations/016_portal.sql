-- AP-PORTAL-006B-01-R1 F06: per-revision schema version (nullable for historical revisions).
-- Legacy NULL rows keep their original payload/digest and are interpreted via the registered legacy adapter.
-- Rollback: restore pre-upgrade backup or drop column schema_version on a copy.

ALTER TABLE content_revisions ADD COLUMN schema_version TEXT;
