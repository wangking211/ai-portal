# REPORT — 生产部署记录（2026-12-31，Portal `ae2bfd2`）

- 执行依据：用户明确指示“部署到服务器”。
- 部署目标：`portal.mizhike.com`、`edu.mizhike.com`、`youth.mizhike.com` 等既有 Portal 域名
- 应用服务器：`182.44.14.229`（内网 `10.0.0.49`），目录 `/opt/ai-portal`
- Web/TLS edge：`182.44.18.254`（内网 `10.0.0.62`），本次未改 nginx/DNS/TLS
- 首次部署 SHA：`ae2bfd2a2f3e9ff9c5da7580f09d9f7467469df9`（`origin/main`）
- 最终部署 SHA：`2b44a98e6586d6d2e48bcd6e575d1434e4c9f324`（`origin/main`，额外包含 `4273b65` 官网旧路由 301 重定向与本部署记录；见文末追加）
- 部署时间：2026-12-31 21:45–21:50 CST

## 本次包含的变更

- 知习行官网 V1.0 代码与 CMS 配置包（`content/website-v1/`、`website_config.py`、主题/结构化数据/页面适配）
- 官网联系表单结构化字段代码与迁移 `024_portal.sql`（`leads.full_name`、`organization`、`interests`）
- R4-06 Portal「我的成长」隔离原型（BFF、`/workspace/growth` 页面、CP-GROWTH 契约适配）
- 文档与测试更新

## 部署前状态

- 三个服务 `active`；旧前端 `BUILD_ID=Nc2CHkSD59KghefBn_lfK`
- Portal DB 23 条迁移，Identity DB 3 条迁移
- 生产备份：`/opt/ai-portal-backups/predeploy-ae2bfd2/`（`var/`、`etc/`，131 MB）

## 实际执行

1. 从 `HEAD` 生成 `ai-portal-release-ae2bfd2.tar.gz`（14,051,396 bytes）并上传服务器。
2. 停止 `ai-portal-web`、`ai-portal-api`、`ai-portal-auth`；备份 `var/`、`etc/`。
3. `rsync` release（保留 `etc/`、`var/`、`venv/`、`frontend/node_modules/`、`frontend/cache/`），删除旧 `.next`。
4. 在 `node:22-bookworm-slim` 容器内执行 `next build`，构建成功（含 `/workspace/growth`、`/workspace/services` 等路由）。
5. 启动三个服务；Portal 启动时自动应用 `024_portal.sql`。

## 部署后观测

- 三个服务均为 `active/running`，`ExecMainStatus=0`，启动时间 2026-12-31 21:46:30 CST
- 新前端 `BUILD_ID=bM4fPGavp6dAsaeXphUPY`
- 健康检查：`127.0.0.1:8080/health=200`、`/ready=200`、`127.0.0.1:8100/health=200`
- Portal DB：**24 条迁移**，末尾 `024_portal.sql`；`leads` 新列 `full_name`、`organization`、`interests` 存在；`integrity_check=ok`；当前 `leads` 0 条
- Identity DB：**3 条迁移**，`integrity_check=ok`
- 公网检查：
  - `https://portal.mizhike.com/` 200（39269 bytes）
  - `https://portal.mizhike.com/contact` 200
  - `https://portal.mizhike.com/products` 200
  - `https://edu.mizhike.com/` 200
  - `https://youth.mizhike.com/programs/ai-literacy` 200
  - `https://auth.mizhike.com/login` 200
  - `https://admin.mizhike.com/admin` 307 → `/auth/login?return_to=/admin`
  - `https://app.mizhike.com/workspace` 307 → `/auth/login?return_to=/workspace`
  - `https://app.mizhike.com/workspace/growth` 307 → `/auth/login?return_to=/workspace/growth`

## 边界与未完成

- **官网 V1.0 CMS 配置包尚未应用到生产并发布**：本次只部署代码与配置包；`https://portal.mizhike.com/insights` 仍返回 404，需按既有 CMS 审核流程执行 `apply_website_bundle.py`（仅生成草稿）并发布后才生效。未修改生产 CMS 草稿/发布指针。
- **R4-06 个人成长中心未在生产启用**：生产未配置 `AI_PORTAL_CAREER_SOURCE_*`，且该配置在非开发环境按设计 fail-closed；`/workspace/growth` 登录后会显示成长数据源不可用，不会伪造数据。Career CP-GROWTH 未部署。
- 本次未改 Career 仓库（`ai-platform`），未部署 `ai-platform` CP-GROWTH；`ai-platform/main` 当前 `63880641`（仅产品注册行文档提交）。
- 未执行官网域名 DNS/TLS/ICP、法务与品牌审批；`https://mizhike.com/` 证书/绑定状态本次未变更，`https://www.mizhike.com/` 返回 200（687 bytes）。
- 备份目录为保护性拷贝，未做恢复演练；失败回退路径：停止三服务，恢复 `/opt/ai-portal-backups/predeploy-ae2bfd2/` 的 `var/`/`etc/` 并回退旧 release。

## 追加部署（`2b44a98`，2026-12-31 21:49 CST）

- `origin/main` 在首次部署期间新增 `4273b65 Add controlled legacy-route 301 redirects for website V1.0`；随后将包含该代码与本部署记录的 `2b44a98` 追加部署到生产。
- 备份：`/opt/ai-portal-backups/predeploy-2b44a98/`（`var/`、`etc/`，131 MB）。
- 仅后端/配置/文档变化，保留已构建前端 `BUILD_ID=bM4fPGavp6dAsaeXphUPY`（`frontend/.next` 未重建）。
- 三服务 `active/running`、`ExecMainStatus=0`，启动时间 2026-12-31 21:49:20 CST；`/health=200`、`/ready=200`、Auth `/health=200`。
- Portal 24 条迁移（末尾 `024_portal.sql`）、Identity 3 条迁移、两库 `integrity_check=ok`。
- 公网复查：`portal.mizhike.com/`、`/contact`、`edu.mizhike.com/`、`youth.mizhike.com/programs/ai-literacy`、`auth.mizhike.com/login` 均 200。
- 官网 CMS V1.0 配置包仍未应用/发布，`/insights` 仍为 404；R4-06 成长源仍未配置、生产 fail-closed。
