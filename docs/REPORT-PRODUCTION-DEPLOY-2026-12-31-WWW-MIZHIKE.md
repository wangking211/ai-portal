# REPORT — 生产部署记录（2026-12-31，知习行官网 `https://www.mizhike.com/`）

- 执行依据：用户明确指示“官网部署到 https://www.mizhike.com/”，并要求“使用统一的 portal 工程来进行处理”。
- 部署目标：`https://www.mizhike.com/`（统一 ai-portal 工程，`corporate` 站点）
- 应用服务器：`182.44.14.229`（内网 `10.0.0.49`），目录 `/opt/ai-portal`
- Web/TLS edge：`182.44.18.254`（内网 `10.0.0.62`），nginx + `/etc/nginx/ssl/mizhike` 通配证书 `*.mizhike.com`
- 执行时间：2026-12-31 22:09–22:15 CST

## 备份

- Portal DB 在线备份与 portal.env：`/opt/ai-portal-backups/predeploy-www-mizhike-20261231-220900/`
- Edge nginx 原配置：`/root/backup-www-mizhike-20261231-221011/`（`zz-ai-portal-mizhike.conf`、`teacher.mizhike.com.conf`）
- App nginx 与 portal.env 原配置：`/root/backup-www-mizhike-20261231-221035/`
- 后端 `portal_app.py` 原文件：`/root/backup-www-mizhike-portal-app/portal_app.py.bak`
- 生产 DNS：`www.mizhike.com`、`mizhike.com` 原已解析到 `182.44.18.254`，本次未修改 DNS。

## 实际执行

1. **内容发布（统一 Portal CMS 流程，不绕过发布门禁）**
   - 使用服务器已有 `content/website-v1/bundle.json`（SHA-256 `97d660b46aa60988aac3f670e1d55670112100e217de347155fed3ef62cd1fbb`，与仓库一致）。
   - 停止 `ai-portal-api` → `apply_website_bundle(mode=replace, base_published_revision=2)` 生成草稿 revision 3（28 页 / 153 区块 / 8 项导航 / theme `mizhike-blue`），移除 14 条 004a 旧路由。
   - `publish_issues=[]` → `submit_for_review` → `publish(expected_pointer=2)`，`corporate` 已发布指针 **version 3**（历史 revision 1/2 保留可回滚）。
2. **域名接入（同一 Portal 域名表 + 审计）**
   - `www.mizhike.com`：request → verify（`preauthorized=True`，管理员操作）→ `mark_tls_ready` → `activate_domain(primary=True, canonical_origin=https://www.mizhike.com)`。
   - `portal.mizhike.com`：保留已发布站点但设为非主域名，`canonical_origin=https://www.mizhike.com`、`redirect_policy=canonical`（308 跳转到 www）。
   - `sites.canonical_base`（corporate）更新为 `https://www.mizhike.com`。
3. **Edge nginx（182.44.18.254）**
   - `zz-ai-portal-mizhike.conf`：80/443 `server_name` 增加 `www.mizhike.com`（443 使用现有 `*.mizhike.com` 证书）；新增 `mizhike.com` 的 80 端口 301 → `https://www.mizhike.com$request_uri`。
   - `teacher.mizhike.com.conf`：从 80/443 `server_name` 移除 `www.mizhike.com`，避免与官网冲突。
   - `nginx -t` 通过并 `systemctl reload nginx`。
4. **App 服务器（182.44.14.229）**
   - `/etc/nginx/conf.d/ai-portal-internal.conf`：公共 18080 与 443 server 块的 `server_name` 增加 `www.mizhike.com`；`nginx -t` 通过并 reload。
   - `/opt/ai-portal/etc/portal.env`：`AI_PORTAL_FRONTEND_ORIGINS` 追加 `https://www.mizhike.com`。
   - **旧路由跳转修复**：生产 Next.js 页面经 `/api/public/canonical` 决定跳转，原后端仅返回 canonical 跳转不返回旧路由 301；将 commit `17d7ea4` 中 `portal_app.py` 的 canonical 扩展（旧路由 → 新目标绝对地址）热更新到 `/opt/ai-portal/src/ai_portal/portal_app.py`，`py_compile` 通过。
   - 期间发现 `ai-portal-web` 在 22:11:02 被停止，已重新启动；三服务 `ai-portal-auth` / `ai-portal-api` / `ai-portal-web` 均 `active`、`ExecMainStatus=0`。

## 部署后验证

- 服务与健康：三服务 `active`；`/health=200`、`/ready=200`、Auth `/health=200`；前端 `BUILD_ID=bM4fPGavp6dAsaeXphUPY`。
- Portal DB：24 条迁移，`PRAGMA integrity_check=ok`；`corporate` published pointer = 3；主题 `mizhike-blue`、品牌知习行、8 项导航（含主 CTA「预约演示」）。
- 公网（`https://www.mizhike.com/`）：
  - `/` 200（44,474 bytes），title `知习行｜让 AI 连接知识、学习、人才与业务`，`theme-mizhike-blue`，JSON-LD `Organization` + `WebSite`，canonical `https://www.mizhike.com/`。
  - `/products`、`/products/mindos`、`/products/aicourse`、`/solutions/education`、`/insights`、`/insights/knowledge-to-capability`、`/cases`、`/contact`、`/privacy`、`/terms`、`/api/public/site` 均 200。
  - `/sitemap.xml` 200（28 个 URL，全部 `https://www.mizhike.com/...`，含 privacy 与洞察详情）；`/robots.txt` 指向 `https://www.mizhike.com/sitemap.xml`。
  - `/contact` 为单表单（官网 `LeadForm` website 变体：`fullName`、`interests`、`consent` 字段存在）。
  - `/insights` 三个实践方法详情链接正常。
- 跳转：
  - `https://www.mizhike.com/products/ai-course` → 308 `https://www.mizhike.com/products/aicourse`
  - `/products/mind-os` → 308 `/products/mindos`；`/products/ai-platform` → 308 `/products`；`/solutions/k12` → 308 `/solutions/education`；`/partners` → 308 `/contact`
  - `https://portal.mizhike.com/` → 308 `https://www.mizhike.com/`；`http://www.mizhike.com/` → 308 https；`http://mizhike.com/` → 301 https://www.mizhike.com/
- 其他站点回归：`https://edu.mizhike.com/` 200、`https://youth.mizhike.com/programs/ai-literacy` 200、`https://auth.mizhike.com/health` 200、`https://admin.mizhike.com/admin` 307 登录、`https://app.mizhike.com/workspace` 307 登录。

## 边界与未完成

- 生产应用代码基线仍为 `2b44a98`（已含官网主题/结构化数据/联系表单结构化字段/024 迁移/旧路由配置），本次仅热更新 `portal_app.py`（`17d7ea4` 修复，与仓库该文件一致）；后续提交 `b132612`（case_study）与 `d985605`（insight）未部署到生产，前端未重建。官网 V1.0 当前内容与页面不依赖这两个新内容类型。
- 内容仍为配置包内置内容：正式 Logo/VI、联系方式/地址、ICP 备案号、真实产品截图与产品外链、真实授权案例、新闻稿件、隐私政策/用户协议法务定稿均未提供；页面中相关占位文本/“备案信息待配置”仍按原样展示，需在 CMS 中替换。
- `https://mizhike.com/`（apex HTTPS）证书仍不匹配：现有证书仅覆盖 `*.mizhike.com`，`http://mizhike.com/` 已 301 到 `https://www.mizhike.com/`；如需 apex HTTPS，需要单独签发含 `mizhike.com` 的证书。
- 本次未执行生产数据恢复演练；回退路径：恢复 `/opt/ai-portal-backups/predeploy-www-mizhike-20261231-220900/portal.sqlite`（需停 api）与 original `portal_app.py`、edge/app nginx 备份并 reload；CMS 可通过发布指针回滚到 revision 2。
