# AP-PORTAL-004A candidate content

Source: `AP-PORTAL-004A_Brand_Website_CMS_Content_Configuration_TaskPack_V1.0.zip`.

- `config/products.json`: 12 editorial product records (draft, unverified integration; not a launch registry).
- `config/solutions.json`: 7 solution scenarios referencing editorial product keys.
- `config/courses.json`: 7 planned course directions (`规划中`; no purchase/price claims).
- `config/sites.json`: two proposed site configs (brand/theme/navigation; proposedDomain is advisory only).
- `config/assets.json`: 6 generated scene images, `approval: review_required`, not customer photos.
- `config/draft_bundle.json`: generated 41-page v2 draft bundle (corporate 25, education 16).
- `assets/*.png`: source images used by local development seed; registered as `review_required` and served only through preview until a reviewer approves them and publishes the revision.

Local development seed is controlled by `AI_PORTAL_CATALOG_SEED` (defaults to true only when `APP_ENV=development` and `DEMO_SEED=true`). It never overwrites published revisions or existing higher revisions.
