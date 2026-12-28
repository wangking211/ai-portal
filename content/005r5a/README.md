# 005R5A browser-fixture config

Copied unchanged from the 005R5A task pack (`config/`), plus the pack acceptance matrix under
`tests/acceptance-005r5a.csv`:

- `config/site_fixture_matrix.json`: 8 allowlisted `siteId`s, isolated `.r5.portal.test` hosts and
  per-site hero/program/course/product/faculty planning anchors (`TEST_FIXTURE_ONLY`).
- `config/route_matrix.csv`: 128 route/viewport expectations (wave 1 = 4 sites, wave 2 = 4 sites).
  Rows are expectations, not proof that a route exists; statuses are filled only from executed
  evidence.
- `config/source_manifest.json`: 5 real sources with no owner/authority/routes; all remain
  `BLOCKED_REAL_SOURCE`. Reference names only, no secrets.

`r5_isolated_seed.py` remains draft-only (8 sites, 16 pages, 0 published pointers, 0 verified
domains). The browsable fixture harness is separate (`scripts/r5a_fixture_bootstrap.py`), requires
explicit test opt-in, a fresh temp directory and loopback-only hosts, and never writes these files
in place.
