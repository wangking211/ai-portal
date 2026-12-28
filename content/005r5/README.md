# AP-PORTAL-005R5 planning configs

Source: `AP-PORTAL-005R5_Portal_Content_Operations_and_Multisite_Pilot_TaskPack_V1.0.zip`.

These JSON files are **planning inputs**, not a production seed. They must not be published or used to change production DNS, authentication, feature flags, or content. `portal_content_drafts.json` entries are `DRAFT_ONLY`; course references are `planned` with `sourceCourseId=null`; `source_manifest.json` sources are `BLOCKED_REAL_SOURCE` until each source owner signs off.

`scripts/r5_content_mapping.py` validates the 8 site planning drafts against the existing `content/005` typed catalog and `content/004b` bundles, and calls the existing read-only catalog dry-run for each site. It writes no database rows and never publishes.
