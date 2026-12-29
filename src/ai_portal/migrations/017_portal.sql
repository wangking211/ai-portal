-- AP-PORTAL-006B-01-R2 M01: store the exact approved dependency manifest in the immutable release snapshot.
-- Additive nullable column; historical releases keep NULL and are treated as legacy without manifest.
-- Rollback: restore pre-upgrade backup or drop column dependency_manifest on a copy.

ALTER TABLE content_site_releases ADD COLUMN dependency_manifest TEXT;
