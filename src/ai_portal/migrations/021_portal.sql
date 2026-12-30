-- R3A-B02A: enforce legacy CMS single-writer ownership at SQLite DML boundary.

-- No new permanent tables. Scope = siteId + locale. Unknown modes fail closed.

BEGIN IMMEDIATE;

CREATE TRIGGER IF NOT EXISTS r3a_cms_site_revisions_insert
BEFORE INSERT ON site_revisions
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = NEW.site_id AND r.locale = NEW.locale AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'legacy_writer_disabled_in_unified_mode');
END;

CREATE TRIGGER IF NOT EXISTS r3a_cms_site_revisions_update
BEFORE UPDATE ON site_revisions
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = OLD.site_id AND r.locale = OLD.locale AND r.writer_mode <> 'LEGACY') OR EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = NEW.site_id AND r.locale = NEW.locale AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'legacy_writer_disabled_in_unified_mode');
END;

CREATE TRIGGER IF NOT EXISTS r3a_cms_site_revisions_delete
BEFORE DELETE ON site_revisions
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = OLD.site_id AND r.locale = OLD.locale AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'legacy_writer_disabled_in_unified_mode');
END;

CREATE TRIGGER IF NOT EXISTS r3a_cms_page_revisions_insert
BEFORE INSERT ON page_revisions
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = NEW.site_id AND r.locale = NEW.locale AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'legacy_writer_disabled_in_unified_mode');
END;

CREATE TRIGGER IF NOT EXISTS r3a_cms_page_revisions_update
BEFORE UPDATE ON page_revisions
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = OLD.site_id AND r.locale = OLD.locale AND r.writer_mode <> 'LEGACY') OR EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = NEW.site_id AND r.locale = NEW.locale AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'legacy_writer_disabled_in_unified_mode');
END;

CREATE TRIGGER IF NOT EXISTS r3a_cms_page_revisions_delete
BEFORE DELETE ON page_revisions
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = OLD.site_id AND r.locale = OLD.locale AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'legacy_writer_disabled_in_unified_mode');
END;

CREATE TRIGGER IF NOT EXISTS r3a_cms_published_pointers_insert
BEFORE INSERT ON published_pointers
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = NEW.site_id AND r.locale = NEW.locale AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'legacy_writer_disabled_in_unified_mode');
END;

CREATE TRIGGER IF NOT EXISTS r3a_cms_published_pointers_update
BEFORE UPDATE ON published_pointers
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = OLD.site_id AND r.locale = OLD.locale AND r.writer_mode <> 'LEGACY') OR EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = NEW.site_id AND r.locale = NEW.locale AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'legacy_writer_disabled_in_unified_mode');
END;

CREATE TRIGGER IF NOT EXISTS r3a_cms_published_pointers_delete
BEFORE DELETE ON published_pointers
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = OLD.site_id AND r.locale = OLD.locale AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'legacy_writer_disabled_in_unified_mode');
END;

COMMIT;
