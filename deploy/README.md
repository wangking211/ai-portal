# Deploy

Local development runs two processes:

- Auth (`ai-portal-auth`, FastAPI/Uvicorn) on `:8100`
- Portal (`ai-portal`, FastAPI/Uvicorn) on `:8080`

Production still needs DNS, TLS, reverse-proxy Host allowlist, secret manager, and a single `auth.zxixing.com` issuer. Those steps are not executed in this repository revision.

Rollback: keep historical product logins; set `PORTAL_SSO_ENABLED=false`; restore `data/` from backup. Migrations are expand-only (`001_init.sql`).
