# REPORT — 生产部署记录（2026-12-30）

- 部署目标：`portal.mizhike.com` 及已绑定门户域名
- 应用服务器：`182.44.14.229`（内网 `10.0.0.49`），目录 `/opt/ai-portal`
- Web/TLS edge：`182.44.18.254`（内网 `10.0.0.62`）
- 部署 SHA：`1d6993eaa02d0bd1317ab7d8b6c72880137c9e39`（`origin/main`，R4-01 合入后的最新提交）
- 执行时间：2026-12-30 21:45:52–21:46:39 CST（13:45:52–13:46:39 UTC）
- 执行依据：用户明确指示“不用考虑回滚，直接使用最新代码进行部署和改数据库”。本记录只描述本次实际执行与观测，不改变任何未完成的产品/安全验收门禁。

## 执行前状态（只读检查）

- 三个服务运行旧版本（最近启动 2026-12-26 15:38 CST），前端 `BUILD_ID=vzidjwrsxcuUTWweZnfmL`。
- `/opt/ai-portal/src/ai_portal/migrations` 只有 10 个 SQL：portal `001`–`008`、identity `001`–`002`。
- 生产 portal DB：`schema_migrations` 8 条、16 张表、0 个 `r3a_%` 触发器；identity DB：2 条迁移、8 张表。
- Web 服务器 nginx `ai-portal` 配置（`/etc/nginx/conf.d/zz-ai-portal-mizhike.conf`、应用机 `/etc/nginx/conf.d/ai-portal-internal.conf`）与 `deploy/README.md` 一致：80/443 → 应用机 `10.0.0.49:18080` → Next `127.0.0.1:3010` / FastAPI `127.0.0.1:8080` / Auth `127.0.0.1:8100`。

## 实际执行

1. 在本地从 `HEAD` 生成发布包 `git archive --format=tar.gz HEAD`（13,848,631 bytes），上传并解压到应用服务器 `/tmp/ai-portal-release-1d6993e`。
2. 对比依赖差异：新版本 `requirements.lock` / `pyproject.toml` 新增 `jsonschema==4.26.0`（以及 `schemas/*.json` package-data）；在 `/opt/ai-portal/venv` 安装 `jsonschema==4.26.0`（同时安装依赖 `attrs`、`jsonschema-specifications`、`referencing`、`rpds-py`），验证 `import jsonschema` 成功。
3. 停止服务前做了保护性拷贝：`/opt/ai-portal-backups/predeploy-1d6993e/`（`var/` 与 `etc/`，约 130M；未做恢复演练，不作为已验收回滚方案）。
4. 停止 `ai-portal-web`、`ai-portal-api`、`ai-portal-auth`（21:45:52 CST），用 `rsync -a --delete` 同步 release 到 `/opt/ai-portal/`，排除并保留生产 `etc/`、`var/`、`venv/` 以及前端 `node_modules/`、`.next/`、`cache/`、`tsconfig.tsbuildinfo`。
5. 前端重新构建：
   - 应用宿主机 `npm run build` 失败：宿主机 glibc 缺少 `GLIBC_2.29`，`@next/swc-linux-x64-gnu` 无法加载，且 config 加载报 `__dirname is not defined`；
   - 改用既有 `node:22-bookworm-slim` 镜像在容器内构建：`docker run --rm --user 0:0 -v /opt/ai-portal/frontend:/app -w /app -e NEXT_TELEMETRY_DISABLED=1 -e HOME=/tmp node:22-bookworm-slim ./node_modules/.bin/next build`，构建成功；
   - 新 `BUILD_ID=ZZi1AflD-qrVtgpng1KdC`（旧值 `vzidjwrsxcuUTWweZnfmL`，已变化）。
6. 启动 `ai-portal-auth`、`ai-portal-api`、`ai-portal-web`（21:46:39 CST 全部启动）。

## 部署后观测

### 服务与健康检查（应用服务器本机）

- `systemctl is-active ai-portal-auth ai-portal-api ai-portal-web` → 三个均 `active`，`ActiveEnterTimestamp=Wed 2026-12-30 21:46:39 CST`，`ExecMainStatus=0`。
- `http://127.0.0.1:8080/health` → `200 {"status":"ok","service":"portal"}`。
- `http://127.0.0.1:8080/ready` → `200 {"status":"ready","catalogSources":["unverified-fail-closed"]}`。
- `http://127.0.0.1:8100/health` → `200 {"status":"ok","service":"auth"}`。
- `Host: portal.mizhike.com` 请求应用机 `127.0.0.1:3010/` → `200 text/html`（35,866 bytes）。
- 日志：三个服务启动正常；`journalctl` 未见迁移/启动 traceback 或异常。

### 数据库迁移与数据

- portal DB（`/opt/ai-portal/var/portal/portal.sqlite`）：
  - `schema_migrations`：**23 条**（`001_portal.sql` … `023_portal.sql`）
  - 业务表：**40 张**（部署前 16 张）
  - `r3a_%` 触发器：**14 个**（部署前 0 个）
  - `showcase_revocation_receipts` 表存在；`schema_migrations.checksum` 23 条均非空；`PRAGMA integrity_check` → `ok`
  - 既有内容/指针计数：`content_site_releases=0`、`published_pointers=9`、`site_revisions=11`、`content_entities=0`（R4-01 新增草稿内容仅作为发布文件存在，未自动导入/发布；既有指针未被清空或改写）
- identity DB（`/opt/ai-portal/var/identity/identity.sqlite`）：**2 条**迁移（`001_identity.sql`、`002_identity.sql`）、8 张表，保持原状。

### 公网入口验证（从本机/公网请求）

- `https://portal.mizhike.com/` → `200 text/html`，包含站点标题与既有首页内容
- `https://portal.mizhike.com/api/public/site` → `200 application/json`（55,034 bytes）
- `https://portal.mizhike.com/sitemap.xml` → `200 application/xml`；`/robots.txt` → `200 text/plain`
- `/products`、`/solutions`、`/about`、`/contact`、`/products/ai-course`、`/solutions/k12`、`/media/hero` → 均 `200`
- `edu.mizhike.com/`、`engineer.mizhike.com/`、`skills.mizhike.com/` → 均 `200 text/html`
- `https://auth.mizhike.com/health` → `200 application/json`
- `https://admin.mizhike.com/admin`、`/admin/content` → `307` 到 `https://admin.mizhike.com/auth/login?...`；`https://admin.mizhike.com/auth/login` → `302` 到 `https://auth.mizhike.com/oauth/authorize?...`（client_id=portal-bff）
- `https://app.mizhike.com/workspace` → `307` 到 `https://app.mizhike.com/auth/login?...`
- R4-01 草稿未公开：`/api/public/content/courses|programs|products` → `404 {"detail":"not found"}`；`/api/public/pages?route=/courses` → `404 {"detail":"page not found"}`；`/courses`、`/courses/gen-101` → `404`
- `portal.mizhike.com/auth/login` 与公共 host 下 `/api/me` 等返回 `404 {"detail":"unknown host"}` 是既有 host/surface 安全设计：公共站 surface 仅允许公开路径，`/auth` 与后台 `/api` 只在 `admin.mizhike.com` / `app.mizhike.com` 等 surface 开放；已验证 admin 域登录跳转正常。

## 边界与未完成

- 本次未修改 nginx、DNS、TLS 证书、系统 systemd 单元或生产环境密钥文件内容。
- 部署的是仓库最新代码（含 R4-01 草稿内容/编辑蓝图与尚未通过真实源门禁的候选模块）；生产 `/ready` 仍为 `unverified-fail-closed`，R4-01 审批/真实来源/真实素材/师资签核、R4-02 视觉移动浏览器验收、B02C/B03–B08 等未完成项保持原有 `BLOCKED`/`NOT_RUN`/`NO_GO` 记录，不因本次部署变为通过。
- 未执行真实浏览器移动/桌面视觉验收、真实 AICourse 招生/咨询联调、真实媒体/隐私/再授权验证。
- 保护性备份存在但未做恢复演练；用户已指示不考虑回滚。
- 凭据说明：部署使用操作方提供的服务器 root 账号完成；仓库与本记录未写入密码或 token。该凭据曾在对话中明文出现，建议尽快轮换并改用 SSH 密钥/非 root 部署账号。
- 同 SHA CI：提交 `1d6993e` 的 GitHub Actions run #57（`52761016248`）已观测 frontend/python/staging/browser/tls 5 个 job 全部 success；生产部署成功不等于所有验收矩阵通过。
