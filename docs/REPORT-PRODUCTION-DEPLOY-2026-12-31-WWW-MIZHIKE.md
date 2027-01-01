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

## 追加排查与根因修复（2026-12-31 22:19–22:26 CST）

用户反馈 `https://www.mizhike.com/` 似乎未指向官网。检查 edge 访问日志与配置后定位到两个原因：

1. **浏览器旧页面缓存**：22:05 的浏览器请求仍在加载部署前 `www.mizhike.com` 上的 teacher 平台资源（`/assets/TeacherCard-*`、`/api/v1/marketplace/*`）；22:10 切换后新请求（含外部 webfetch 校验）已返回官网 V1.0（`theme-mizhike-blue`、title「知习行｜让 AI 连接知识、学习、人才与业务」）。旧标签页需强制刷新/重新打开。
2. **apex `https://mizhike.com/` 落入 443 默认站点**：此前 `mizhike.com` 没有独立 443 server 块，被 nginx 默认站点（Assessment 管理页，467 bytes）接管；且现有 `*.mizhike.com` 通配证书不覆盖 apex。
   - 处理：在 edge 用 acme.sh webroot（`/var/www/acme`，apex 80 不跳转 `/.well-known/acme-challenge/`）为 `mizhike.com` 签发 Let's Encrypt 证书，安装到 `/etc/nginx/ssl/mizhike-apex/{fullchain.pem,privkey.pem}` 并配置 `acme.sh --cron` 自动续期（cron 已装）；在 `zz-ai-portal-mizhike.conf` 新增 `mizhike.com` 的 443 server 块返回 301 → `https://www.mizhike.com$request_uri`；80 端口保留 ACME 路径并 301 到 www。
   - 验证（curl 系统证书校验 `ssl_verify_result=0`）：`https://mizhike.com/` 301 → `https://www.mizhike.com/`；`http://mizhike.com/` 301；`http://www.mizhike.com/` 308；`https://portal.mizhike.com/` 308；`https://www.mizhike.com/` 200；`edu.mizhike.com` / `youth.mizhike.com/programs/ai-literacy` 200；`auth.mizhike.com/health` 200。
   - 注：为让 Next.js 生产页面上的旧路由（如 `/products/ai-course`）生效，`/api/public/canonical` 返回旧路由目标绝对地址，由 Next proxy 返回 308（直接访问 FastAPI 仍为 301）。

## 追加部署：品牌 SVG Logo 资产包（2027-01-01 00:34 CST）

- 资产来源：用户提供的 `知习行LOGO_SVG官网使用资产包_V1.0.zip`（6 个 SVG：横版/紧凑/图形/应用图标/反白/单色 + README）。
- 仓库落地：`frontend/public/assets/brand/zhixixing-*.svg`、`docs/website/brand/`（归档含 README）；提交 `3cbc6cd Integrate Zhixixing SVG logo asset pack into official website`。
- 视觉接入（仅 `theme-mizhike-blue` 官网主题，其他站点保持文本占位）：
  - 页头：`zhixixing-logo-compact.svg`（桌面/平板，高 44px）；≤640px 切换为 `zhixixing-symbol.svg`（高 36px）
  - 页脚（深色底）：`zhixixing-logo-reversed.svg`（高 48px，移动端 42px）
  - favicon：`frontend/app/icon.svg` 替换为 `zhixixing-app-icon.svg`
  - JSON-LD Organization 增加 `logo` 指向 `/assets/brand/zhixixing-app-icon.svg`
- 生产更新（app server 182.44.14.229）：
  - 备份：`/opt/ai-portal-backups/predeploy-logo-20270101-003412/`（改动前 4 个前端文件 + 旧 `.next` + build 日志）
  - 上传 `SiteChrome.tsx`、`layout.tsx`、`structuredData.ts`、`icon.svg`、`site-brand.css` 及 6 个 SVG 到 `/opt/ai-portal/frontend/`
  - 在 `node:22-bookworm-slim` 容器内 `next build` 成功，新 `BUILD_ID=Wcsfl7uTrIuqJQqUXw_5a`；重启 `ai-portal-web` 后三服务 active。
- 公网验证（`https://www.mizhike.com/`）：
  - HTML 含 `site-brand-logo-wide`（compact SVG）、`site-brand-logo-mark`（symbol SVG）、`site-footer-logo`（reversed SVG）、JSON-LD logo（app-icon SVG）
  - `/assets/brand/*.svg` 4 个关键文件与 `/icon.svg` 均 200 `image/svg+xml`，SHA-256 与资产包一致
- 资产说明：资产包 README 注明为初版可用矢量稿，不代表商标注册审查或最终品牌签字确认；正式印刷/商标申请前仍需品牌方确认，文字最终定稿可转曲。

## 追加部署：官网内容扩充（2027-01-01 01:02 CST）

- 仓库提交：`ced478d Enrich official website content and fix CJK card initials`。
- 内容扩充：官网 CMS 配置包由 28 页 / 153 区块扩充为 **30 页 / 208 区块**（`bundle.json` 校验通过）：
  - 首页新增「为什么选择知习行」「合作与交付路径」「常见问题」；
  - 10 个产品详情新增 3 问 FAQ（30 条）；
  - 5 个解决方案详情新增「典型应用场景」与 3 问 FAQ；
  - 产品中心新增「按场景组合产品」「如何选择产品」「选择与验证路径」；
  - 解决方案总览新增「方案设计原则」，行业应用新增「行业落地要点」「从场景识别到落地」；
  - 关于我们新增「我们如何推进合作」「合作方式」「常见问题」；
  - 客户案例新增「案例授权与发布流程」；联系我们新增「咨询后会发生什么」「常见问题」；
  - 新闻洞察新增 2 篇实践方法文章（`/insights/assessment-to-action`、`/insights/content-workflow-human-review`），5 篇文章统一补充「自查清单」「常见问题」。
- 前端展示修复：`ContentCards`/`CatalogDirectory` 的卡片占位字优先取中文标题前两个汉字，修复「企业 AI 与智能协作 / AI 电商与供应链协同」显示为「企A / A电」的问题。
- 生产发布（应用服务器）：
  - 备份：`/opt/ai-portal-backups/predeploy-content-20270101-010255/`（旧 bundle、DB、前端文件、build 日志）
  - 内容：通过 `apply_website_bundle(mode=replace, base_published_revision=3)` 生成 revision 4 → `publish_issues=[]` → 提交审核 → 发布（`corporate` published pointer = **4**），新增 2 页、变更 26 页、移除 0 页。
  - 前端重新构建成功，`BUILD_ID=HK7cz_A2BisLL_PHN1wkm`；三服务 active，`/health`、`/ready`、Auth `/health` 均 200。
- 公网验证（`https://www.mizhike.com/`）：
  - 首页 200（55,945 bytes）含「为什么选择知习行」「合作与交付路径」「常见问题」；
  - `/products/mindos` 含 FAQ 问题；`/solutions/education` 含「典型应用场景」「常见问题」；
  - `/insights` 列出 5 篇链接，新增 2 篇与原有文章均 200 且含「自查清单」「常见问题」；
  - `/contact` 单表单并含「咨询后会发生什么」；
  - `/products` 卡片占位字为「企业」「电商」等中文两字，`企A`/`A电` 已消失；
  - `/sitemap.xml` 30 个 URL，包含新增洞察页面。

## 追加部署：隐私政策/用户协议 V1.0 草案（2027-01-01 01:10 CST）

- 仓库提交：`32384bd Draft privacy policy and user agreement for official website`（bundle 更新为 30 页 / 230 区块）。
- 内容：
  - `/privacy` 隐私政策 12 节：适用范围与定义、收集的信息（表单字段/访问日志/登录会话/不主动收集项）、使用目的、存储与保护（境内、最短必要期限、加密与权限、撤回同意）、共享/转让/公开披露、您的权利（查阅复制/更正补充/删除/撤回同意/行使与响应）、Cookie 与同类技术、未成年人保护、第三方链接、跨境传输、政策更新、联系我们。
  - `/terms` 用户协议 12 节：协议范围与接受、服务内容（信息展示/咨询预约/服务边界/规划中能力）、用户行为规范、内容与知识产权、第三方链接与产品站点、信息与不构成承诺、服务变更中断与终止、免责声明与责任限制、个人信息保护、协议变更、法律适用与争议解决、联系我们。
  - 两页文末均注明：正式发布前由法务审核确认统一社会信用代码、注册地址、专用隐私联系邮箱/联系邮箱及生效日期等信息（未编造具体地址、邮箱或登记号）。
- 生产发布（应用服务器）：
  - 备份：`/opt/ai-portal-backups/predeploy-legal-20270101-011051/`（旧 bundle、DB）
  - `apply_website_bundle(mode=replace, base_published_revision=4)` 生成 revision 5（变更 `/privacy`、`/terms` 2 页，其余不变），`publish_issues=[]` → 提交审核 → 发布；`corporate` published pointer = **5**。
  - 三服务 active（`ai-portal-web` 期间被停止，已重新启动确认）。
- 公网验证：`https://www.mizhike.com/privacy` 200（47,013 bytes）、`/terms` 200（44,846 bytes），各节标题关键词全部存在；页脚隐私政策/用户协议链接正常；`/sitemap.xml` 30 个 URL 且含 `/privacy`、`/terms`。

## 追加部署：隐私政策/用户协议替换为生效版（2027-01-01 10:58 CST）

- 仓库提交：`c8b7cb1 Finalize privacy policy and user agreement effective date and operator details`。
- 替换内容：
  - `/privacy`、`/terms` 的「联系我们」块改为「运营主体与生效日期」：运营主体 `广州市知习行信息科技有限公司`、联系渠道 `https://www.mizhike.com/contact`，版本 V1.0，自 2027-01-01 起生效，移除“正式发布前由法务审核确认…”字样；
  - hero 文案补充「生效日期：2027-01-01」；
  - `/contact` 常见问题“隐私政策正式版本将由法务审核后发布”同步改为“具体处理规则见本站《隐私政策》”。
- 生产发布：`apply_website_bundle(mode=replace, base_published_revision=5)` → revision 6（变更 3 页，其余不变），`publish_issues=[]` → 提交审核 → 发布；备份 `/opt/ai-portal-backups/predeploy-legal-20270101-105813/`。
- `ai-portal-web` 在 `ai-portal-api` 停止后随之停止，已重新启动；三服务 active。
- 公网验证：`/privacy` 200（47,384 bytes）、`/terms` 200（45,001 bytes），均含生效日期与运营主体、且不再含“法务审核”字样；`/contact` 同步更新。

## 追加部署：体验/美观优化（2027-01-01 11:17–11:20 CST）

- 审计与建议清单：`docs/website/IMPROVEMENT_AUDIT_2027-01-01.md`（已随 `161d434` 提交）。
- 修复/优化内容：
  - 移动端底部导航改为「首页 / 产品 / 解决方案 / 预约演示」（修复 `/programs`、`/courses` 404）；移动端页头增加「知习行」品牌名；
  - 新增品牌化中文 404 页面（`frontend/app/not-found.tsx`）；
  - 生成 1200×630 默认 OG 分享图 `public/assets/brand/og-default.png` 并接入全部页面 `og:image` / `twitter:image`（`summary_large_image`）；
  - 官网主题无图 Hero 使用官方 symbol 作右侧装饰（低透明度，≤900px 隐藏；`3a45dca` 修正选择器优先级后移动端确实隐藏）；
  - 清理产品卡片 15 处「面向：面向」重复文案。
- 生产发布：bundle 应用为 revision 7（仅 `/`、`/products` 文案变更，`publish_issues=[]`）；前端两次重建（`161d434` → `BUILD_ID=rNS32Cy7M8DmJHjvynrDk`；`3a45dca` → `BUILD_ID=69QD7YyMcllto7OsSsARC`），三服务 active。
- 备份：`/opt/ai-portal-backups/predeploy-ux-20270101-111711/`、`/opt/ai-portal-backups/predeploy-css-20270101-112027/`。
- 公网验证：`og:image=https://www.mizhike.com/assets/brand/og-default.png`（PNG 200）；`/programs`、`/courses`、随机不存在路径返回 404 且显示中文品牌 404；移动端底部导航四项均有效；桌面 Hero 显示品牌图形装饰；390px 视口 `.site-hero-motif` computed display=none；产品页不再含「面向：面向」。

## 追加部署：结构化数据、页脚产品入口与视觉精细化（2027-01-01 11:52 CST）

- 仓库提交：`85d16f6 Add FAQ/Article/Product structured data, footer product links and visual polish`。
- 结构化数据（`frontend/lib/structuredData.ts`）：
  - 所有含「常见问题」区块的页面（首页、10 产品、5 方案、关于、洞察、联系等）输出 `FAQPage`（Question/Answer）；
  - `/insights/<slug>` 输出 `Article`（headline/description/articleSection/author/publisher/mainEntityOfPage）；
  - `/products/<slug>` 输出 `Product`（name/description/category/brand/url，不含价格/评分等未核验字段）；
  - `Organization.logo` 改为 512×512 PNG `zhixixing-app-icon-512.png`，新增 `apple-icon.png`（180×180）。
- 页脚：官网主题新增「产品」入口行（10 个产品链接，44px 触控高度），补充页脚信息与内部链接。
- 视觉：桌面 5 个重点产品卡片改为 3+2 居中平衡布局（6 列网格，实测行 2 居中）；卡片 hover 轻抬升；“典型工作流程”时间线增加箭头连接符（≥1024px）。
- 生产部署：前端重建成功 `BUILD_ID=3AAzlXPYH-uTa7_i8FK4A`，三服务 active；备份 `/opt/ai-portal-backups/predeploy-polish-20270101-115257/`（旧前端文件 + `.next` + build 日志）。
- 公网验证：首页 JSON-LD 含 Organization/WebSite/FAQPage；`/products/mindos` 含 Product/FAQPage/BreadcrumbList；`/insights/assessment-to-action` 含 Article/FAQPage/BreadcrumbList；`/contact` 含 FAQPage；`zhixixing-app-icon-512.png` 200（81,566 bytes）；`apple-touch-icon` 输出 `/apple-icon.png`；首页产品网格实测 6 列、3+2 居中；页脚产品入口 10 链接均有效。

## 追加部署：每页独立 OG 分享图（2027-01-01 12:22 CST）

- 仓库提交：`4499005 Generate per-page Open Graph images for official website routes`。
- 生成：`scripts/generate_og_images.mjs` 读取 `content/website-v1/bundle.json`，用官方 Logo/图形资产 + 页面标题/摘要/分类为 29 个非首页路由批量生成 1200×630 JPEG（`frontend/public/assets/brand/og/<slug>.jpg`，约 60–85 KB/张，合计约 1.9 MB）；首页沿用 `og-default.png`。
- 前端 metadata：`ogImagePath(path)`（首页 → og-default.png；其他 → `/assets/brand/og/<slug>.jpg`），`og:image` 与 `twitter:image` 均按页面输出。
- 生产部署：上传 3 个前端文件 + 29 张 JPG，`next build` 成功 `BUILD_ID=kuNKptxHHJT16Vwue1Eyg`，三服务 active；备份 `/opt/ai-portal-backups/predeploy-og-20270101-122259/`。
- 公网验证：`/` → `og-default.png`（200 PNG）；`/products/mindos` → `og/products-mindos.jpg`（200 JPEG）；`/solutions/education`、`/insights/assessment-to-action`、`/privacy`、`/about` 均返回各自 JPEG（200）。

## 追加部署：能力域统一图标与无障碍对比度修复（2027-01-01 12:57 CST）

- 仓库提交：`14e9889 Add capability-domain glyphs and fix contact submit contrast`。
- axe-core 4.10.2 审计（9 路由 × 1440/390）：修复前 `/contact` 仅 1 项 serious（`.btn` 白字对 `#b8612d` 对比度 4.38:1）→ `lead-form.css` 将官网表单提交按钮改为品牌蓝 `#0B5BFF` 白字（5.3:1）；复测 18 组页面 0 violations。
- 产品卡片：新增 `frontend/components/public/CategoryGlyph.tsx`，五大能力域统一几何占位图标（44px 浅蓝图标块，非官方产品 Logo）；`ContentCards` / `CatalogDirectory` 按分类渲染，其他卡片保留首字占位。
- 生产部署：前端重建 `BUILD_ID=UuDMwrI3f-_h68Sc4kOol`，三服务 active；备份 `/opt/ai-portal-backups/predeploy-glyph-20270101-125711/`。
- 性能基线（Playwright 实测线上）：桌面首页 LCP 580ms / CLS 0 / 传输约 175KB；移动首页冷启动 LCP 2100ms，其余移动页 396–592ms；CLS 全部 0。

## 追加部署：站内搜索、资料下载页、方案架构图与键盘走查（2027-01-01 13:26 CST）

- 仓库提交：`de5e5e1 Add site search, downloads page, solution architecture diagrams and keyboard focus styles`。
- 新增能力：
  - **站内搜索** `/search`：服务端检索当前站点全部已发布页面（标题/描述/区块正文/路由加权评分、多关键词 AND、最多 30 条），含空查询/无结果引导；`noindex,follow`；官网页头搜索入口（桌面图标+文字、≤1199px 仅图标、44px 触控）。
  - **资料获取页** `/downloads`：CMS 页面（31 页 / 234 区块），4 个区块，诚实说明当前暂无可直接下载文件，列出企业介绍/产品手册/解决方案说明/培训合作方案目录与获取流程；页脚按已发布路由输出「资料下载」链接；不提供虚假下载文件。
  - **解决方案架构示意图**：`SolutionBlueprint.tsx` 在 5 个方案页 Hero 后渲染四层能力架构（业务场景 → 产品能力 → 知识与数据 → 集成与治理），标注“通用能力架构示意，非具体项目交付图”；桌面横向箭头、≤960px 纵向箭头；仅 `mizhike-blue` 主题展示。
  - **键盘可达性**：`<main id="content" tabIndex={-1}>`；全站 `:focus-visible` 3px 品牌蓝轮廓（Hero/CTA/页脚为白色轮廓）；`/downloads` 生成专属 OG 图（30 张非首页 JPG）。
- 生产部署：bundle 应用为 revision 8（仅新增 `/downloads`，`publish_issues=[]`）；前端重建 `BUILD_ID=bDBM1eK4QJKdelTVve6na`，三服务 active；备份 `/opt/ai-portal-backups/predeploy-features-20270101-132637/`。
- 线上验证：
  - `/search?q=MindOS` 返回结果（首条 `/products/mindos`）；`/search?q=教育` 有结果；`/search?q=zzzz-no-result-xyz` 显示未找到引导；`/search` 空查询显示引导与快捷入口。
  - `/downloads` 200，H1「资料下载」；`/solutions/<slug>` 均含「方案架构示意」四层图；首页含搜索入口、页脚含「资料下载」；`/sitemap.xml` 31 个 URL。
  - Playwright 键盘走查：首个 Tab 聚焦「跳到内容」跳过链接，Enter 后焦点落在 `main#content`，下一次 Tab 到 Hero「预约产品演示」；移动端 Tab 到菜单按钮 → Enter 打开抽屉且焦点进入「收起」按钮 → Escape 关闭并返回焦点到菜单按钮；产品目录键盘输入 `MindOS` 状态更新为「显示 1 / 10 条」并可清除；联系表单字段 Tab 顺序正确，空格可勾选隐私同意。
  - axe-core 复测新增 5 条路由 × 1440/390 共 10 组页面：0 violations；新增路由 4 视口（1440/1024/390/360）无横向溢出、每页唯一 H1。

## 边界与未完成

- 生产应用代码基线仍为 `2b44a98`（已含官网主题/结构化数据/联系表单结构化字段/024 迁移/旧路由配置），本次仅热更新 `portal_app.py`（`17d7ea4` 修复，与仓库该文件一致）；后续提交 `b132612`（case_study）与 `d985605`（insight）未部署到生产，前端未重建。官网 V1.0 当前内容与页面不依赖这两个新内容类型。
- 内容仍为配置包内置内容：正式 Logo/VI、联系方式/地址、ICP 备案号、真实产品截图与产品外链、真实授权案例、新闻稿件、隐私政策/用户协议法务定稿均未提供；页面中相关占位文本/“备案信息待配置”仍按原样展示，需在 CMS 中替换。
- `https://mizhike.com/`（apex HTTPS）已追加修复：使用独立 Let's Encrypt 证书（SAN `DNS:mizhike.com`，有效期至 2027-03-31，acme.sh cron 自动续期）301 到 `https://www.mizhike.com/`。
- 本次未执行生产数据恢复演练；回退路径：恢复 `/opt/ai-portal-backups/predeploy-www-mizhike-20261231-220900/portal.sqlite`（需停 api）与 original `portal_app.py`、edge/app nginx 备份并 reload；CMS 可通过发布指针回滚到 revision 2。
