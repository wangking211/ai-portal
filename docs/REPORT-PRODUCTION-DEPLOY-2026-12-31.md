# REPORT — 生产部署记录（2026-12-31，R4-02 代码）

- 部署目标：`portal.mizhike.com` 及已绑定门户域名
- 应用服务器：`182.44.14.229`（内网 `10.0.0.49`），目录 `/opt/ai-portal`
- Web/TLS edge：`182.44.18.254`（内网 `10.0.0.62`），本次未改 nginx/DNS/TLS
- 部署 SHA：`bcd35842ed246eb7006df4933654d9cc66e48468`（`origin/main` 最新；代码主体为 `2fc88e9` R4-02 实现，`bcd3584` 仅回填报告/验收矩阵）
- 执行时间：2026-12-31 07:13–07:14 CST（UTC 2026-12-30 23:13–23:14）
- 执行依据：用户明确指示“继续部署”。本记录只描述本次实际执行与观测，不改变产品/内容/安全门禁状态。

## 部署前状态

- 三个服务运行 `1d6993e` 部署版本，前端 `BUILD_ID=ZZi1AflD-qrVtgpng1KdC`。
- Portal DB 23 条迁移 / 40 张表 / 14 个 `r3a_%` 触发器；Identity DB 2 条迁移 / 8 张表；服务 active。
- `1d6993e..bcd3584` 差异：仅 `src/ai_portal/portal_app.py`（+23/-3，`/api/public/site` 补 layout/mobileNav/youthGate 与既有 profile 一致）、前端设计/组件、测试、脚本、CI 与文档；**无新增依赖、无新增迁移、无 `content/005` 数据改动**。

## 实际执行

1. 本地从 `HEAD` 生成发布包 `git archive --format=tar.gz HEAD`（13,886,672 bytes），上传并解压到应用服务器 `/tmp/ai-portal-release-bcd3584`（25 个迁移 SQL 校验）。
2. 保护性备份：`/opt/ai-portal-backups/predeploy-bcd3584/`（`var/` 与 `etc/`；未做恢复演练，不作为已验收回滚方案）。
3. 停止 `ai-portal-web`、`ai-portal-api`、`ai-portal-auth`；`rsync -a --delete` 同步 release 到 `/opt/ai-portal/`，保留生产 `etc/`、`var/`、`venv/` 及前端 `node_modules/`、`cache/`、`tsconfig.tsbuildinfo`，删除旧 `.next`。
4. 使用既有 `node:22-bookworm-slim` 镜像在容器内重建前端：`./node_modules/.bin/next build` 成功（Next.js 16.5.3，TypeScript/静态生成通过）。
5. 启动三个服务；`systemctl` 显示全部 `active`，`ExecMainStatus=0`，`ActiveEnterTimestamp=Thu 2026-12-31 07:14:14 CST`。

## 部署后观测

### 服务与构建

- `ai-portal-auth`、`ai-portal-api`、`ai-portal-web`：三个均 `active`，启动日志正常，未见 traceback/异常（仅启动前 `docker rm` 提示旧容器不存在，属既有 unit 的 `ExecStartPre=-` 正常行为）。
- 新前端 `BUILD_ID=LTa_isvMjJoBBuI5hYYmz`（旧 `ZZi1AflD-qrVtgpng1KdC`）。
- 本机健康检查：
  - `http://127.0.0.1:8080/health` → `200 {"status":"ok","service":"portal"}`
  - `http://127.0.0.1:8080/ready` → `200 {"status":"ready","catalogSources":["unverified-fail-closed"]}`
  - `http://127.0.0.1:8100/health` → `200 {"status":"ok","service":"auth"}`
- 应用机 `Host: portal.mizhike.com` 请求 `127.0.0.1:3010/` → 首页渲染正常，`theme-corporate-blue layout-institutional`，包含新移动底部导航结构；`/api/public/site` 返回包含 `layout=institutional`、`mobileNav=4`、`youthGate=false`（新后端一致性字段生效）。

### 数据库（只读校验）

- Portal DB：`schema_migrations=23`（`022_portal.sql`、`023_portal.sql` 在列），`40` 张表，`14` 个 `r3a_%` 触发器，`PRAGMA integrity_check=ok`。
- Identity DB：`2` 条迁移、`8` 张表，`integrity_check=ok`。
- 既有内容/指针计数保持不变：`content_site_releases=0`、`published_pointers=9`、`site_revisions=11`、`content_entities=0`；R4-01/R4-02 草稿未导入/未发布。

### 公网验证

- `https://portal.mizhike.com/` → `200 text/html`（38,199 bytes）
- `https://portal.mizhike.com/api/public/site` → `200 application/json`（55,233 bytes）
- `https://portal.mizhike.com/sitemap.xml` → `200 application/xml`；`/robots.txt` → `200 text/plain`
- `/products`、`/solutions` → `200`；`/media/hero` → `200 image/png`
- `https://auth.mizhike.com/health` → `200 application/json`
- `sitemap.xml` 中 **25 个 URL 全部 200**（0 失败）。

## 边界与未完成

- 本次未修改 nginx、DNS、TLS 证书、systemd 单元或生产环境密钥文件；未执行生产迁移（无新迁移），未激活 R4-01 editorial 内容或任何真实源。
- 部署的是 R4-02 代码增量；生产 `/ready` 仍为 `unverified-fail-closed`；真实源 `BLOCKED_REAL_SOURCE`、R4-01 owner 签核 `BLOCKED_OWNER`、真实招生/咨询联调、真实素材审批、B02C/B03–B08 等未完成项保持原有 `BLOCKED`/`NOT_RUN`/`NO_GO` 记录，不因代码部署变为通过。
- 同 SHA CI：代码提交 `2fc88e9` 的 run #60 与文档提交 `bcd3584` 的 run #61 均已观察 5 job 全部 success（frontend/python/staging/browser/tls）。
- 凭据：部署使用操作方提供的服务器 root 账号；仓库与本记录未写入密码/token。该凭据曾在此前对话中明文出现，建议尽快轮换并改用 SSH 密钥/非 root 部署账号。
