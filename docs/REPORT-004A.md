# AP-PORTAL-004A 执行记录（品牌官网与 CMS 内容建设）

- 日期：2026-12-25
- 任务包：`AP-PORTAL-004A_Brand_Website_CMS_Content_Configuration_TaskPack_V1.0.zip`
- 本地工作区：`E:\workSpace\AIProjectV2\ai-platform\products\ai-portal`
- 分支：`main`（基线 `5c382cfb75785e8f608b40a46ac094dae9c4aba2`，本轮未提交，无新 SHA / GitHub CI 结果）
- 环境：Windows 本地 HTTP、Next.js 16 production build、Playwright Edge。未改生产 DNS、未绕过 TLS/SSO。工作区原有的 003B-00R1 未提交改动保持原样，本记录不把它们算作 004A 交付。

## 已实现范围

### 内容与配置
- 任务包候选配置与 6 张示意素材复制到 `content/004a/config`、`content/004a/assets`，保留 `build_catalog.py` 生成的 `draft_bundle.json`（2 站点、41 页：公司站 25、教育站 16；12 产品内容池、7 方案、7 课程方向、6 素材）。
- `AI_PORTAL_CATALOG_SEED` 默认仅在 `APP_ENV=development` 且 `DEMO_SEED=true` 时开启：向公司站/教育站写入 rev2 v2 草稿，**不修改已发布的 rev1 与 published pointer，也不覆盖已有更高版本**。`staging/production` 禁止开启。
- 种子素材登记为 `review_required`，草稿预览可见；发布门禁要求 PNG/JPEG/WebP 媒体已由 `site.publish` 角色批准。

### CMS v2、导入与媒体
- `content_schema.py`：v2 判别联合（hero/cards/product_matrix/solutions/course_catalog/feature_split/feature_list/timeline/cta/lead_form），稳定块 ID、字段白名单、长度/数量/枚举校验、内部链接存在性、素材/产品 ID 校验、HTML 标记拒绝、危险协议/外部未批准域拒绝；v1 历史块保留兼容并生成确定性 ID。
- `005_portal.sql`：`site_revisions`/`page_revisions` 增加 `schema_version`，新增 `media_assets`（站点范围、MIME、大小、SHA-256、尺寸、alt、来源、授权、approvalState、创建/批准人、存储路径）。
- `PortalStore`：事务化草稿批量创建/修改/删除、站点配置持久化、CAS（expectedEditVersion/basePublishedRevision）、审核/发布/回滚沿用既有 pointer 模型；发布前检查死链、重复 SEO、hero 数量、导航路由、未批准素材。
- `cms_import.py` + `POST /api/admin/sites/{site_id}/imports/validate|draft`：严格 bundle 校验、字段级错误定位、dry-run diff；默认 merge，replace 必须显式 `confirmReplace=true`；不信任 proposedDomain/tenant，不跨站；不自动发布。
- 媒体：`POST/GET /api/admin/sites/{site_id}/media`、`POST .../media/{assetId}/approve`、同源 `GET /media/{assetId}`。仅接受 PNG/JPEG/WebP 栅格图，服务端校验魔数/尺寸/像素/大小（≤5MB），拒绝 SVG/HTML/GIF 与远端 URL；待审核素材匿名 404，仅鉴权预览（`preview=1`）可见。
- 公共 API：`/api/public/site` 与 `/api/public/pages?route=&locale=` 只返回 published revision，解析已批准素材映射；preview 保持 `private,no-store` / `noindex`；sitemap 仅包含已发布页面。

### 公共站点与后台
- `frontend/app/[...route]/page.tsx` 替代单层 `[route]`；拒绝保留前缀、非法段、编码/点段；未知 host/未发布页面 404。
- 组件拆分：`SiteChrome`、`Blocks`、`PublicHero`、`ProductGrid`、`SolutionEditorial`、`ContentCards`、`CatalogDirectory`、`FeatureSplit`、`Timeline`、`ContactCTA`；公共样式独立 `site-*` 前缀，避免影响 admin/workspace。
- 视觉：深蓝主视觉、白色内容区、科技蓝 CTA、真实场景示意图片、响应式 1440/768/390、系统字体栈（无在线字体）、图片 width/height/alt、hero eager/fetchpriority、其余 lazy。
- 产品中心支持搜索/分类筛选与全部详情跳转；课程详情不显示购买/价格/班期承诺；工作台入口仅来自服务端批准前端 origin（`workspaceUrl`），未配置时浏览器不渲染误导的相对 `/workspace` 链接。
- Metadata：title/description/canonical/语言 alternate/Open Graph/robots；非 production noindex。
- `CmsEditor`：三栏工作台（页面树/搜索/新建/复制/重命名/删除、中间同源鉴权预览桌面/平板/手机宽度、右侧属性表单/模板块/条目/CTA/素材选择/站点配置）、dirty 状态与切换确认、409 冲突保留本地并展示服务器版本、媒体上传与批准。
- Workspace 与 Admin Next 页面更新：组织切换、已授权应用分组、最近访问、可用/待接入状态、空态；后台按角色显隐模块入口。

## 本地验证结果

- `python -m pytest -q`：**97 passed**（294.67s，覆盖原有 90 项 + 新增 `tests/test_004a.py` 的 7 项）。随后又补了迁移备份恢复与 CMS 批次 CRUD 两项测试，单独运行 **2 passed**（9.99s）；当前收集总数 **99**（90 原 + 9 新增），均通过。完整单次 99 项运行未重跑。
- `cd frontend && npm run lint`：通过。
- `cd frontend && npm run build`：通过（Turbopack，动态 `[...route]`、`/media/[assetId]` 路由生成）。
- 本地 Playwright Edge（`APP_ENV=development` + `AI_PORTAL_CATALOG_SEED=true`，临时数据目录）15/15 场景通过：
  - 公司站初始公开 rev1 不被草稿覆盖；CMS 显示 25 页与 6 素材；鉴权预览渲染 v2 首页与 `/products/ai-course` 多级详情。
  - editor 提交审核 → reviewer 在素材未批准时发布会得到 `409 publish blocked`（列出未批准素材定位）→ 逐项批准 6 张素材 → 发布成功。
  - 发布后公开首页渲染 v2 主视觉/图片/导航，工作台入口只指向已批准 `http://app.portal.test:3010/workspace`，CTA 文字非白底白字；产品目录 12 卡搜索命中 `DeepTutor`；`/products/ai-course` 直达与刷新 200，未知与保留路径 404；390px 首页/产品列表无横向溢出；6/6 方案图片加载成功。
  - 教育站草稿未发布，其草稿路由匿名访问 404；另以 API 测试验证教育站 16 页草稿在媒体批准后可发布并返回课程详情。
  - 本地 Next HTML 核对：title/description/canonical/语言 alternate/og:title 存在；非 production `robots noindex, nofollow`；sitemap 仅含已发布路径。
- 未执行：新 SHA GitHub CI、完整 TLS 门禁（A22）、品牌/法务版权审批（A23）、生产索引与真实 IdP/对象存储接入。验收矩阵见 `tests/acceptance-004a.csv`。

## 已知边界
- 本地产物是开发/测试验证，不代表生产上线；种子素材仅为既有知习行示意场景，来源说明保留，未声称客户实拍或已获第三方授权。
- 导入接口接受 JSON bundle（不是任意 ZIP 解压）；生产对象存储、病毒扫描、EXIF 清除与 CDN 批准域名属于后续实施项。
- 路由重命名在发布后需要 301 重定向方案；本轮草稿阶段支持本地重命名并保留旧历史版本，未实现公开 301 表。
- 全量 SQLite 访问通过异步请求锁串行化以适配现有单连接 + 线程池模型；不影响 `/api/test/*` 限时测试端点。
