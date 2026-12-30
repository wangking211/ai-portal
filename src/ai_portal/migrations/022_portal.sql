-- B02B1 Showcase site-wide writer fence, terminal local safety withdrawal.
-- No new business tables. Existing listing cannot be restored/replaced after withdrawal.
BEGIN IMMEDIATE;
CREATE TRIGGER IF NOT EXISTS r3a_showcase_insert_fence
BEFORE INSERT ON showcase_listings
WHEN EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = NEW.site_id AND r.writer_mode <> 'LEGACY')
 OR EXISTS (SELECT 1 FROM showcase_listings x WHERE (x.listing_id = NEW.listing_id OR (x.site_id = NEW.site_id AND (x.slug = NEW.slug OR (x.owner_product = NEW.owner_product AND x.work_id = NEW.work_id AND x.revision_id = NEW.revision_id))))
   AND (x.state = 'withdrawn' OR EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = x.site_id AND r.writer_mode <> 'LEGACY')))
BEGIN
  SELECT RAISE(ABORT, 'showcase_writer_disabled_or_withdrawn');
END;
CREATE TRIGGER IF NOT EXISTS r3a_showcase_update_fence
BEFORE UPDATE ON showcase_listings
WHEN OLD.state = 'withdrawn'
 OR EXISTS (SELECT 1 FROM showcase_listings x WHERE x.listing_id <> OLD.listing_id AND (x.listing_id = NEW.listing_id OR (x.site_id = NEW.site_id AND (x.slug = NEW.slug OR (x.owner_product = NEW.owner_product AND x.work_id = NEW.work_id AND x.revision_id = NEW.revision_id))))
   AND (x.state = 'withdrawn' OR EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = x.site_id AND r.writer_mode <> 'LEGACY')))
 OR ((EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = OLD.site_id AND r.writer_mode <> 'LEGACY') OR EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = NEW.site_id AND r.writer_mode <> 'LEGACY'))
  AND NOT (NEW.state = 'withdrawn'
      AND NEW.published_at IS NULL AND NEW.edit_version = OLD.edit_version + 1
      AND NEW.listing_id IS OLD.listing_id AND
      NEW.site_id IS OLD.site_id AND
      NEW.tenant_id IS OLD.tenant_id AND
      NEW.organization_id IS OLD.organization_id AND
      NEW.slug IS OLD.slug AND
      NEW.title IS OLD.title AND
      NEW.summary IS OLD.summary AND
      NEW.category IS OLD.category AND
      NEW.owner_product IS OLD.owner_product AND
      NEW.work_id IS OLD.work_id AND
      NEW.revision_id IS OLD.revision_id AND
      NEW.digest IS OLD.digest AND
      NEW.grant_ref IS OLD.grant_ref AND
      NEW.grant_version IS OLD.grant_version AND
      NEW.author_subject_id IS OLD.author_subject_id AND
      NEW.public_profile_slug IS OLD.public_profile_slug AND
      NEW.institution_display_name IS OLD.institution_display_name AND
      NEW.review_kind IS OLD.review_kind AND
      NEW.preview_media_id IS OLD.preview_media_id AND
      NEW.preview_alt IS OLD.preview_alt AND
      NEW.creators_json IS OLD.creators_json AND
      NEW.featured IS OLD.featured AND
      NEW.sort_order IS OLD.sort_order AND
      NEW.created_by IS OLD.created_by AND
      NEW.created_at IS OLD.created_at))
BEGIN
  SELECT RAISE(ABORT, 'showcase_writer_disabled_or_withdrawn');
END;
CREATE TRIGGER IF NOT EXISTS r3a_showcase_delete_fence
BEFORE DELETE ON showcase_listings
WHEN OLD.state = 'withdrawn' OR EXISTS (SELECT 1 FROM site_activation_roots r WHERE r.site_id = OLD.site_id AND r.writer_mode <> 'LEGACY')
BEGIN
  SELECT RAISE(ABORT, 'showcase_writer_disabled_or_withdrawn');
END;
COMMIT;
