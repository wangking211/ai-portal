# Deploy

Local development runs two processes:

- Auth (`ai-portal-auth`, FastAPI/Uvicorn) on `:8100`
- Portal (`ai-portal`, FastAPI/Uvicorn) on `:8080`

## Production deployment (mizhike)

- Web/TLS edge: `182.44.18.254` nginx -> `10.0.0.49:18080`
- App server: `182.44.14.229` / `10.0.0.49`, `/opt/ai-portal`
- Services: `ai-portal-auth` (FastAPI/Uvicorn `127.0.0.1:8100`), `ai-portal-api` (`127.0.0.1:8080`), `ai-portal-web` (Next `127.0.0.1:3010` in Docker)
- Domains: `www.mizhike.com` (官网 V1.0 主域名，canonical), `portal.mizhike.com` (301/308 到 www), `edu.mizhike.com`, `app.mizhike.com`, `admin.mizhike.com`, `auth.mizhike.com`, `engineer.mizhike.com`, `college.mizhike.com`, `youth.mizhike.com`, `skills.mizhike.com`, `global.mizhike.com`, `enterprise.mizhike.com`, `educator.mizhike.com`
- `career.mizhike.com` remains the Career Platform host and is reserved from Portal binding.
- nginx upload limit: `client_max_body_size 8m` on both edge and app nginx for 004A media uploads.

### Release / rollback

1. Before deploying, stop the three services and move `/opt/ai-portal` to `/opt/ai-portal-backup-<timestamp>/ai-portal`.
2. Extract the release archive, restore `venv`, `etc`, `var`, `frontend/node_modules`, and built `frontend/.next` when frontend is unchanged.
3. Start services and verify `/health`, `/ready`, `auth.mizhike.com/health`, OIDC login, public pages, CMS preview, media.
4. Rollback: stop services, move failed `/opt/ai-portal` aside, move backup `ai-portal` back, start services. Keep historical published revisions for content rollback via CMS pointer.

### Backups

`deploy/backup_production.sh` performs online SQLite backup (Portal + Identity), copies media/keys/env, and keeps 14 days under `/opt/ai-portal-backups`. Install as `/usr/local/bin/ai-portal-backup.sh` and schedule with a daily systemd timer. Recovery must be rehearsed on an isolated copy before relying on it in production.

Production still requires approved secret management, external IdP/registry snapshot governance, and offsite backup scheduling outside this repository revision.
