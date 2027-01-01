# 知习行官方网站 V1.0（mizhike.com）· ai-portal 仓库审查报告

- 日期：2026-12-31
- 审查对象：`知习行官方网站_OpenCode开发任务包_V1.0.zip`（10 份 Markdown）
- 审查仓库：`E:\workSpace\AIProjectV2\ai-platform\products\ai-portal`
- 仓库基线：`dab1031`（`main`）；工作区存在用户未提交改动（`frontend/lib/proxy.ts`、`src/ai_portal/config.py`、`hosts.py`、`portal_app.py`，以及未跟踪的 `growth.py`、`tests/test_r406_growth.py`、`frontend/AGENTS.md` 等），本轮**未改动、未覆盖**这些文件。

## 1. 结论

**可以使用 ai-portal 配置完成，不需要另起一套官网工程。** 现有 ai-portal 已具备官网所需的核心能力：

- 多站点 CMS v2（页面、区块、草稿/审核/发布/回滚、素材审核、站点配置），Next.js 渲染公开站点，未知 Host 404；
- 已有 `corporate` 公司站（`content/004a`）与完整发布门禁、导入接口（`cms_import.validate_bundle` + `POST /api/admin/sites/{site_id}/imports/*`）；
- 线索表单 `/contact`（服务端校验、CSRF、真实受理回执）、SEO（title/description/canonical/hreflang/OG/robots/sitemap）与响应式设计系统。

但任务包与 ai-portal 现状存在**结构性差异**，仅靠现有 `content/004a` 草稿不能直接交付任务包 V1.0：

| 维度 | 任务包 V1.0 | ai-portal 现状（审查时） | 判断 |
|---|---|---|---|
| 主域名 | `mizhike.com` | 站点配置 `proposedDomain` 为建议值，实际 Host 来自 `site_domains` 白名单（示例为 `www.example.test` / `.portal.test`） | 需运维在后台登记并验证 `mizhike.com`，不能由内容包自动信任 |
| 站点定位 | 企业品牌与解决方案门户（母公司官网） | `corporate` 公司站 + 教育站等 8 站并存 | 复用 `corporate` 站点 ID，按官网 V1.0 重配页面与导航 |
| 主导航 | 首页/产品/解决方案/行业应用/客户案例/新闻洞察/关于我们 + 主 CTA「预约演示」 | 旧草稿导航为首页/产品中心/解决方案/关于我们/合作咨询；头部 CTA 文案写死「咨询」 | **已改进**：导航项指向 `/contact` 时作为主 CTA 按钮（标签即按钮文案），内容包设为「预约演示」 |
| 路由 | 10 个 `/products/<slug>`（mindos、reading-intelligence、deeptutor、aicourse、assessment、aitalent、career-platform、content-intelligence、device-control、robot）、5 个 `/solutions/<slug>`、`/industries`、`/cases`、`/insights`、`/privacy`、`/terms` 等 | `content/004a` 草稿：12 个产品路由（多 AI Platform / Skill Seekers，slug 为 `ai-course`、`deeptutor-platform`、`mind-os`、`ai-talent`），7 个方案（K12、高校等），无行业/案例/洞察/隐私/协议页 | **已改进**：新增 `content/website-v1/bundle.json`（25 页、138 区块），完整覆盖任务包路由；旧 004a 保留不动 |
| 产品矩阵 | 10 个产品，按 5 个能力域分组 | 004a 候选产品 12 个（可作为展示层素材），CMS 页面区块为自由卡片 | 内容包按任务包 10 个产品重写；`/products` 使用 `directory` 变体复用搜索/分类筛选 |
| 解决方案结构 | 业务挑战 → 解决路径 → 产品组合 → 业务流程 → 可衡量结果建议 → 咨询 CTA | 页面区块可组合出该结构 | 内容包 5 个方案页均按该结构配置，结果指标仅写“衡量建议”，并显式声明不构成效果承诺 |
| 品牌视觉 | 品牌蓝 `#0B5BFF`、辅助 `#00B2FF`、海潮 `#6AD4FF`、橙 `#FF8A00`、文字 `#102B59`/`#334155`、浅底 `#F3F8FF`、边框 `#DCE8F7` | 仅有 `corporate-blue`（`#102749`/`#1760c7`）等主题；`DESIGN.md` 记录的是青绿体系 | **已改进**：新增 `theme-mizhike-blue`（全部 token 落 CSS 变量，校验 AA 对比度），CMS 主题下拉可选 |
| 客户案例 | 仅发布授权案例；`permissions_status=approved` 才能公开 | CMS 页面可写任意卡片，但没有案例内容类型与授权字段/门禁 | **已补齐内容类型与门禁**：新增 `case_study` 内容类型（复用统一内容信封，无新表），字段按任务包建模并校验；`permissionsStatus` 仅允许 `pending/approved/withdrawn`，发布门禁（发布/回滚）与公开投影双层拒绝非 `approved` 案例，公开 payload 不含授权状态字段；公开路由 `/cases`（发布任一授权案例后由 `case_study_list` 覆盖官网占位页）与 `/cases/<slug>`、API `/api/public/content/cases[/slug]` 仅返回已授权案例。当前无真实授权案例，`/cases` 仍展示“典型应用场景（非客户案例）”占位页，不编造案例 |
| 新闻与洞察 | 列表/详情/分类/搜索/分页、草稿+预览+发布+下线 | 通用 `article` 类型处于 `fixture_only`（需 fixture 开关），未作为正式官网内容启用；CMS 页面系统可建列表页与详情页 | **已补齐内容类型**：新增正式 `insight` 类型（无新表），字段含 `title/category/excerpt/author/body 分节/tags/publishedAt/updatedAt/seoTitle/seoDescription`，严格校验（拒绝 HTML 标记、非法日期、未知字段）；公开 `/insights` 列表（分类筛选、搜索、每页 9 条“加载更多”）、`/insights/<slug>` 详情、`/api/public/content/insights[/slug]`；CMS「新闻洞察」页签编辑；发布任一 `insight` 后由 `insight_list` 覆盖官网 `/insights` 占位页。当前未录入真实稿件，仍展示配置包内 3 篇实践方法详情页 |
| 表单 | 姓名、公司、邮箱/电话、关注方向、需求说明、隐私同意；未接后端时标注演示状态 | `/contact` 已有 `LeadForm` + 服务端线索 API；原有表单仅含联系方式、咨询目的、隐私同意；同页还固定渲染 `PublicConsult`（咨询匹配表单） | **已改进**：`mizhike-blue` 主题下 `/contact` 仅保留 `LeadForm` 的 website 变体，按任务包提供姓名（必填）、公司/机构（选填）、工作邮箱或电话（必填）、关注方向（多选 7 项，服务端白名单校验）、需求说明、隐私同意；后端 `/api/public/leads` 新增可选结构化字段 `fullName`/`organization`/`interests`，由迁移 `024_portal.sql` 在既有 `leads` 表增加 3 个可空列（不新增表），幂等哈希、管理端 `GET /api/admin/leads` 与保留期清理（`purge_expired_leads`）同步覆盖；旧协议（仅 contact/purpose/consent）保持兼容；其他主题表单行为不变 |
| SEO | 唯一 title/description/canonical、OG、sitemap、robots、Organization/WebSite/BreadcrumbList、`zh-CN` | title/description/canonical/hreflang/OG/robots/sitemap 已有；**无 JSON-LD 结构化数据**；无 OG image 资产 | **已改进**：首页输出 Organization + WebSite，内页输出 BreadcrumbList（安全序列化）；OG image 待真实品牌素材 |
| 页脚 | 公司全称、联系方式、导航、产品入口、隐私/协议、备案、官方社交账号 | 品牌、导航、ICP、版权；无隐私/协议入口 | **已改进**：仅当站点已发布 `/privacy`、`/terms` 时在页脚输出链接；ICP/版权/默认 SEO 仍由 CMS 站点配置维护 |
| 法务页面 | 隐私政策、用户协议需法务审核 | 无 | **已替换 V1.0 正式文案（2027-01-01 生效）**：隐私政策 12 节（适用范围、收集信息、使用目的、存储保护、共享披露、用户权利、Cookie、未成年人、第三方链接、跨境、更新、联系我们）；用户协议 12 节（接受、服务内容、行为规范、知识产权、第三方链接、不构成承诺、变更中断、免责与责任限制、个人信息、协议变更、法律适用、联系我们）。运营主体：广州市知习行信息科技有限公司；联系渠道：官网「联系我们」页面；未列示统一社会信用代码/注册地址/专用邮箱，如需展示可后续在 CMS 中补充 |
| Logo / 截图 / 资料下载 | 正式 SVG Logo、真实产品截图、真实文件 | 已收到 `知习行LOGO_SVG官网使用资产包_V1.0`（6 个 SVG：横版/紧凑/图形/应用图标/反白/单色） | **Logo 已集成**：官网主题页头使用紧凑横版（移动端用独立图形）、页脚使用反白版、站点图标应用图标，并登记于 `docs/website/brand/`；真实产品截图与资料下载仍缺，不生成假截图/假下载 |
| 真实产品外链 | 仅核准 URL 显示 | 现有外链白名单/未核准不展示机制 | 内容包不含任何外链；待业务逐项核准后再配置 |
| 部署 | DNS、HTTPS、备案、CI、回滚 | 已有隔离 TLS 脚本、staging 门禁、生产部署报告与回滚逻辑 | 未执行生产发布；本轮只提交草稿配置包与代码 |

## 2. 复用项（不重写）

- 前端：`frontend/app/[...route]/page.tsx`、`app/page.tsx`、`Sitemap`、`robots.txt`、`Blocks.tsx` 及 `components/public/*`（Hero、ContentCards/CatalogDirectory、SolutionEditorial、FeatureSplit、Timeline、ContactCTA、PublicLink、ResponsiveMedia）。
- 后端：`cms_import.validate_bundle`、`POST /api/admin/sites/{site_id}/imports/validate|draft`、`PortalStore.apply_draft_changes/submit_for_review/publish/rollback`、`/api/public/site`、`/api/public/pages`、`/sitemap.xml`、`/robots.txt`。
- 设计系统：`globals.css` 中 `.site-shell` 作用域 token、8 站 layout、44px 触控、`prefers-reduced-motion`、移动底部导航。
- 线索：`LeadForm`、`PublicConsult`、线索受理与 outbox 相关既有实现。
- 约束：遵守 `AGENTS.md`（草稿匿名不可读、发布原子切换、管理权限服务端校验、未知 Host 404、不新增表/运行时）。线索表单结构化字段仅通过迁移 `024_portal.sql` 在既有 `leads` 表追加 3 个可空列（additive、nullable，保留期清理同步清空），无新表。

## 3. 本轮已落地的改进

| 文件 | 改进 |
|---|---|
| `content/website-v1/bundle.json` | 官网 V1.0 CMS v2 草稿配置包：`corporate` 站点、`theme: mizhike-blue`、`proposedDomain: mizhike.com`、8 项导航、31 页（首页/关于/产品中心/10 产品详情/解决方案总览/5 方案详情/行业应用/客户案例/新闻洞察/5 篇实践方法详情/联系我们/资料下载/隐私政策/用户协议）、234 个区块（含隐私政策与用户协议各 14 个区块的 V1.0 正式文案），全部通过严格 schema 校验；2027-01-01 内容扩充：首页新增「为什么选择知习行」「合作与交付路径」「常见问题」，10 个产品页新增 FAQ，5 个方案页新增「典型应用场景」与 FAQ，产品中心/解决方案总览/行业应用/关于我们/客户案例/联系我们补充选型、落地要点、合作方式、授权流程与咨询说明，洞察新增 2 篇并补充自查清单与 FAQ |
| `frontend/app/globals.css` | 新增 `.site-shell.theme-mizhike-blue`：任务包全部品牌色 token（CSS 变量），Hero 渐变、主按钮、eyebrow 适配；不改全局 admin/workspace 样式 |
| `frontend/components/CmsEditor.tsx` | 主题下拉新增 `mizhike-blue` 及现有 8 个 talent 主题，CMS 可正确回显/切换 |
| `frontend/components/SiteChrome.tsx` | 头部主 CTA 由“指向 `/contact` 的导航项”驱动（无配置时回退“咨询”）；页脚支持按已发布路由渲染隐私政策/用户协议链接 |
| `frontend/lib/structuredData.ts`、`frontend/app/page.tsx`、`frontend/app/[...route]/page.tsx` | 新增 JSON-LD（首页 Organization + WebSite；内页 BreadcrumbList），`<`/`>`/`&`/U+2028/U+2029 转义；Open Graph `locale` 规范为 `zh_CN`/`en_US`；补齐 `twitter.summary` 卡片元信息；页脚法务链接仅在路由已发布时输出 |
| `frontend/components/LeadForm.tsx`、`frontend/components/Blocks.tsx`、`frontend/app/lead-form.css` | 官网主题联系表单 website 变体：姓名/公司/关注方向/需求说明/隐私同意；结构化字段直传后端；`/contact` 官网主题仅保留一个表单；其余主题默认表单不变 |
| `src/ai_portal/migrations/024_portal.sql`、`src/ai_portal/portal_app.py`、`src/ai_portal/lead_handoff.py` | `leads` 表追加 `full_name`/`organization`/`interests` 可空列；`/api/public/leads` 校验并保存结构化字段（未成年人站点拒绝）、幂等哈希覆盖新字段、管理端列表返回、保留期清理清空 |
| `src/ai_portal/website_config.py`、`scripts/apply_website_bundle.py` | 复用严格导入校验与草稿写入的 CLI（默认 dry-run，只写草稿，不绕过审核发布） |
| `src/ai_portal/website_redirects.py`、`content/website-v1/redirects.json`、`src/ai_portal/portal_app.py` | 官网旧路由 301 映射（14 条）：schema 校验（禁止循环/链式/外部/保留前缀路径）；仅在新站已发布、旧路由已移除且目标路由存在时生效；仅作用于 `corporate` 站点、GET/HEAD、非 API/管理路径 |
| `content_types.py`、`content_authz.py`、`content_registry.py`、`content_store.py`、`content_public.py`、`content_routes.py`、`ContentAdmin.tsx`、`EntityEditor.tsx`、`TypedContent.tsx` | 新增 `case_study` 客户案例内容类型（复用既有内容表，无迁移）：字段校验、授权状态门禁（发布/回滚 + 公开投影 fail-closed）、公开列表/详情 API 与页面、CMS「客户案例」编辑页签与渲染组件 |
| `tests/test_case_study.py` | 案例校验、授权门禁（pending 发布 409、公开 404、篡改修订仍 fail-closed）、站点隔离、公开 allowlist（不含 permissionsStatus）、前后端契约测试 |
| `content_types.py`、`content_authz.py`、`content_registry.py`、`content_public.py`、`content_routes.py`、`ContentAdmin.tsx`、`EntityEditor.tsx`、`TypedContent.tsx` | 新增 `insight` 新闻与洞察内容类型（无迁移）：分节正文/分类/标签/日期校验与 HTML 标记拒绝；审核发布后公开列表（分类/搜索/加载更多）与详情、公开 API；CMS「新闻洞察」编辑与前端详情渲染 |
| `tests/test_insight.py` | 洞察字段校验（含 HTML 拒绝、日期顺序、未知字段）、未发布不公开、审核发布后列表/详情/API、站点隔离、前后端契约测试 |
| `frontend/public/assets/brand/zhixixing-*.svg`、`frontend/components/SiteChrome.tsx`、`frontend/app/site-brand.css`、`frontend/app/icon.svg` | 引入 `知习行LOGO_SVG官网使用资产包_V1.0`：官网主题（`mizhike-blue`）页头使用紧凑横版 SVG（≤640px 切换独立图形标志）、页脚使用反白版、favicon 使用应用图标；结构化数据 Organization 增加 logo；其他站点继续使用文本占位品牌 |
| `tests/test_website_v1.py` | 4 项测试：配置包与任务包一致性/合规约束、导入→审核→发布→公开 API/sitemap、CLI 模块 dry-run/apply、主题 token 与 SEO 契约 |

## 4. 资产缺口（上线前必须由业务/法务/运维提供）

| 资产 | 状态 | 处理方式（本轮） |
|---|---|---|
| 正式 LOGO SVG（横版/竖版/反白） | 已收到 V1.0 资产包（初版矢量稿） | 已落地到 `frontend/public/assets/brand/zhixixing-*.svg` 与 `docs/website/brand/`；页头紧凑横版、移动端图形标志、页脚反白版、`app/icon.svg` 应用图标；仍为非最终商标签核稿，正式印刷/注册前需品牌方确认 |
| 正式 VI 色值 / 字体授权 | 草案 | 使用任务包暂定色值并集中在 `theme-mizhike-blue`，正式 VI 确认后仅改 token |
| 公司英文法定名称 | 待核准 | 未在页面展示英文名 |
| 联系方式、地址、商务联系人 | 待提供 | 仅使用咨询表单，不写虚构邮箱/电话/地址 |
| ICP 备案号、版权信息 | 待提供 | CMS 站点配置 `icp`/`copyright` 现为默认占位 |
| 产品正式访问 URL | 待逐项核准 | 内容包不含任何外链按钮 |
| 真实产品截图/演示素材 | 缺失 | 不使用 `assetId`；页面标注“截图与演示材料将在真实素材审核确认后提供” |
| 客户案例与授权 | 无真实授权案例 | `case_study` 类型与授权门禁已上线；当前 `/cases` 仍显示“典型应用场景（非客户案例）”与发布原则，待业务取得客户授权后在 CMS「客户案例」录入并发布 |
| 新闻/洞察文章 | 无真实稿件 | `insight` 内容类型已上线；`/insights` 当前展示配置包内 5 篇通用实践方法文章（CMS 页面）；真实新闻、行业洞察与作者署名待业务提供后经 CMS「新闻洞察」录入发布 |
| 企业介绍/解决方案/产品资料下载文件 | 无 | 不出现下载入口 |
| 隐私政策/用户协议 | 已发布 V1.0（2027-01-01 生效） | 各 12 节，运营主体与官网联系渠道已写明；统一社会信用代码、注册地址、专用联系邮箱未列示，如需展示可后续补充 |
| OG 图片 | 缺失 | 仅输出文本 OG 元信息，待设计提供 1200×630 素材 |
| `mizhike.com` DNS/HTTPS/备案 | 待运维 | 未修改 DNS / 未写入受信域名 |

## 5. 风险与注意事项

1. **旧路由 301（已实现受控映射）**：若生产 `corporate` 站已发布过 `content/004a` 的页面，`replace` 导入会删除旧路由；现由 `content/website-v1/redirects.json` + `website_redirects.py` 在公开路由层返回 301：仅当旧路由已不在已发布页面且目标路由已发布时生效（新站发布前旧页面保持 200，不提前跳转），不在映射表中的未知路径仍 404。上线前仍需核对映射表（如 `/products/skillseekers`、`/products/ai-platform` 暂导向 `/products`）是否符合业务预期。
2. **域名**：`proposedDomain` 仅作建议，不会写入 Host 白名单；需管理员在后台域名管理中将 `mizhike.com`/`www.mizhike.com` 绑定到 `corporate` 站点并完成验证，否则按设计返回 404。
3. **案例授权/文章发布**：`case_study` 已有 `permissionsStatus=approved` 的字段级门禁（发布、回滚、公开投影均强制校验），未授权案例不能被发布或公开；正式文章类型（含分类/搜索/分页）仍未启用，`/insights` 目前是 CMS 页面配置的 5 篇实践方法。真实案例与新闻稿件到位前不得把场景说明包装成客户案例或正式新闻。
4. **双表单（已对官网主题处理）**：`/contact` 原本同时渲染 `PublicConsult`（公开咨询匹配表单）与 `LeadForm`（咨询留资表单）。现已在 `[...route]/page.tsx` 对 `theme-mizhike-blue` 隐藏教育向的公开咨询匹配模块，官网只保留咨询留资表单；其他既有站点/主题行为不变。若官网后续也需要咨询匹配模块，可再按站点配置开启。
5. **品牌 Logo 与站点图标**：已替换为 `知习行LOGO_SVG官网使用资产包_V1.0` 的 `zhixixing-app-icon.svg`（`frontend/app/icon.svg`）；官网主题页头/页脚使用同一资产包的紧凑横版/图形/反白 SVG。资产包 README 注明其为初版可用矢量稿，不代表商标注册审查或最终品牌签字确认，正式印刷/商标申请前需确认。
6. **证据等级**：本轮验证为本地自动化测试 + 本地 Next 生产构建与 Playwright 浏览器核对，不等于生产上线、真实 VI/法务审批或真实 AICourse/DeepTutor 接入。
