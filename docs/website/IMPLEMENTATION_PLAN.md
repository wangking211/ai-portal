# 知习行官方网站 V1.0 · 实施计划与配置操作说明

依据：`docs/website/AUDIT_REPORT.md`。总原则：复用 ai-portal 现有 CMS、发布门禁、线索表单与 Next.js 公共渲染，不新建官网工程、不新增表、不伪造客户/数据/资产。线索结构化字段仅通过 `024_portal.sql` 在既有 `leads` 表追加可空列。

## Phase 0 仓库审查与资产盘点（本轮已完成）

- 输出 `docs/website/AUDIT_REPORT.md`（能力对照、复用项、缺口、资产清单、风险）。
- 未覆盖工作区已有未提交修改。

## Phase 1 基础框架与设计系统（本轮已完成）

- `theme-mizhike-blue`：任务包暂定品牌色全部落为 `.site-shell` 作用域 CSS 变量；主按钮/标题/正文对比度满足 WCAG AA（测试计算验证）。
- CMS 主题下拉补齐 `mizhike-blue` 与既有 8 个主题。
- 头部主 CTA 支持由导航配置（`/contact` 导航项）驱动；页脚法务链接按已发布路由出现。
- SEO 结构化数据：首页 Organization + WebSite，内页 BreadcrumbList。

## Phase 2 官网 MVP 配置（本轮已完成，草稿态）

`content/website-v1/bundle.json`（CMS v2 严格 schema 校验通过）：

- 站点：`corporate`，品牌“知习行”，主题 `mizhike-blue`，语言 `zh-CN`，建议域名 `mizhike.com`。
- 导航（8）：首页、产品、解决方案、行业应用、客户案例、新闻洞察、关于我们、预约演示（`/contact`，渲染为头部主按钮）。
- 30 页 / 230 区块（2027-01-01 内容扩充：隐私政策/用户协议替换为 V1.0 正式文案（各 12 节，2027-01-01 生效）；首页「为什么选择知习行」「合作与交付路径」「常见问题」，10 产品 FAQ，5 方案典型场景+FAQ，产品中心选型指引，解决方案设计原则，行业落地要点，关于我们合作方式与推进路径，客户案例授权流程，联系我们咨询流程与 FAQ，洞察 2 篇新文章 + 自查清单/FAQ）：
  - 首页（Hero 按任务包主文案 + 客户挑战 + 整体能力链 + 5 个重点产品 + 5 个解决方案 + 交付与生态能力 + 典型应用场景 + CTA）；
  - 关于我们、产品中心（`directory` 搜索/分类筛选，10 个产品）、10 个产品详情（统一个人模板：定位/痛点/关键能力/流程/场景/协同/CTA）；
  - 解决方案总览 + 5 个方案详情（业务挑战→解决路径→产品组合→业务流程→可衡量结果建议→咨询 CTA）；
  - 行业应用、客户案例（无授权案例时仅展示典型场景与发布原则）、新闻与洞察列表 + 5 篇通用实践方法详情页（不编造新闻/日期/作者）、联系我们（官网主题仅保留 `LeadForm`，并说明咨询流程与常见问题）、隐私政策/用户协议（V1.0 正式文案，2027-01-01 生效，运营主体与官网联系渠道已写明）。
- 合规约束：无虚构客户/案例/数据/百分比/绝对化用语；无未核准外链；无 `assetId`/假截图；结果指标均为客户可配置的衡量建议。

### 应用到本地/目标环境

> 导入/应用只会生成**草稿**。发布仍须编辑器提交审核 + 审核员发布（reviewer 门禁不被绕过）。

方式 A：CLI（读取 `AI_PORTAL_DATA` / `AI_PORTAL_IDENTITY_DATA` 等现有配置，默认 dry-run）：

```powershell
cd E:\workSpace\AIProjectV2\ai-platform\products\ai-portal
python scripts/apply_website_bundle.py
# 首次应用（新库仅 rev1 已发布内容）：
python scripts/apply_website_bundle.py --apply --mode replace --base-published 1
# 开发环境中已存在 004a rev2 草稿时，先查当前 editVersion 后传入：
python scripts/apply_website_bundle.py --apply --mode replace --base-published 1 --expected-edit-version <当前草稿editVersion>
```

方式 B：既有管理 API（推荐远程/共享环境）：`POST /api/admin/sites/corporate/imports/validate` 校验，再 `POST /api/admin/sites/corporate/imports/draft`：

```json
{"bundle": <bundle.json>, "mode": "replace", "confirmReplace": true, "basePublishedRevision": 1, "expectedEditVersion": <当前草稿editVersion，如存在>}
```

导入后：编辑器在后台预览/提交审核 → 审核员发布 → 公开站点生效（可回滚到上一版本）。

### 域名接入（上线前由运维完成）

1. 在管理后台域名管理中新增并验证 `mizhike.com`、`www.mizhike.com` → 站点 `corporate`；未验证域名按现有设计返回 404。
2. 配置规范域名重定向、TLS 证书、DNS 与 ICP 备案信息（`icp`/`copyright` 在 CMS 站点配置填写真实值）。
3. 旧路由 301：`content/website-v1/redirects.json` 已配置 14 条 004a → 官网 V1.0 映射（如 `/products/ai-course → /products/aicourse`、`/solutions/k12 → /solutions/education`、`/partners → /contact`）。公开路由仅在新站发布后、旧路由已不在已发布页面且新目标已发布时返回 301；发布前旧页面保持原状。上线前由业务确认映射（`/products/ai-platform`、`/products/skillseekers` 暂导向 `/products`）。

## 2027-01-01 体验优化（已完成）

- 修复官网移动端底部导航死链（原 `/programs`、`/courses`），改为首页/产品/解决方案/预约演示；移动端页头显示「知习行」品牌名。
- 新增品牌化中文 404 页面（`frontend/app/not-found.tsx`）。
- 生成 1200×630 默认 OG 分享图并接入全部页面 metadata；`twitter:card=summary_large_image`。
- 官网主题 Hero 无真实截图时使用官方图形标志作装饰（低透明度、装饰性、移动端隐藏）。
- 清理产品卡片重复「面向：面向」文案（15 处）。
- 审计明细与后续建议见 `docs/website/IMPROVEMENT_AUDIT_2027-01-01.md`。

## Phase 3 内容与案例（类型与门禁已完成，待真实内容）

- **客户案例 `case_study`（已完成）**：复用统一内容信封（无新表），字段含 `title/summary/clientName/industry/challenge/solution/productRefs/outcomes/quote/permissionsStatus/publishedAt/seoTitle/seoDescription`；`permissionsStatus=approved` 才可发布、回滚与公开，公开 payload 不包含授权状态字段；公开 `/cases`（有授权案例发布后由 typed 列表覆盖占位页）、`/cases/<slug>` 与 `/api/public/content/cases[/slug]`；CMS 内容后台新增「客户案例」页签与编辑分区。当前无真实授权案例，`/cases` 仍为典型场景占位页。
- **新闻与洞察 `insight`（已完成）**：字段含 `title/category/excerpt/author/body`（分节：可选小标题 + 段落数组）`/tags/publishedAt/updatedAt/seoTitle/seoDescription`；拒绝 HTML 标记、非法日期（`updatedAt` 早于 `publishedAt` 报错）、未知字段；公开 `/insights`（分类筛选、搜索、每页 9 条“加载更多”）、`/insights/<slug>`、`/api/public/content/insights[/slug]`；CMS「新闻洞察」页签。发布任一 `insight` 后 `/insights` 由 `insight_list` 覆盖；未录入前仍展示配置包内 3 篇实践方法详情。
- 待业务/法务提供真实授权案例、新闻/洞察稿件、产品截图与演示资料；经 CMS 录入、审核、发布后替换占位页，并保持旧 URL 可访问（重定向或沿用 slug）。

## Phase 4 转化与集成（部分具备，待业务确认）

- `/contact` 表单已有服务端校验与线索受理；官网主题（`mizhike-blue`）已只保留 `LeadForm` 留资表单，教育向 `PublicConsult` 仅在其他主题展示（其他站点行为不变）。
- 任务包要求的“姓名（必填）/公司机构（选填）/工作邮箱或电话/关注方向（多选）/需求说明/隐私同意”已由 `LeadForm` 的 website 变体采集；后端 `/api/public/leads` 接受并校验结构化字段 `fullName`/`organization`/`interests`，写入迁移 `024_portal.sql` 为既有 `leads` 表新增的可空列（`full_name`/`organization`/`interests`）；旧协议请求保持兼容。
- 真实联系方式/商务联系人、隐私同意文案法务版本、CRM/线索外发对接。
- 产品正式访问 URL 逐项核准后，通过 CMS 配置外链（仅允许白名单 https 域）。

## Phase 5 质量与上线（待实施）

- 真实素材替换与品牌/法务签核；Lighthouse/真实设备回归与 360/390/768/1024/1440 截图归档。
- OG 图片（1200×630）；Logo SVG 资产包 V1.0 已集成（仍待品牌方最终商标签核/文字转曲定稿）。
- 生产配置、HTTPS、域名、监控、回滚演练与上线记录。

## 本轮验证证据

- `python -m pytest tests/test_website_v1.py -q` → 4 passed。
- `python -m pytest tests/test_website_v1.py tests/test_r402_visual_contract.py tests/test_004a.py -q` → 17 passed（含 004a 既有官网回归）。
- `cd frontend && npm run lint` → 通过；`npm run typecheck` → 通过；`npm run build` → 通过。
- 本地临时数据目录 + Next 生产构建实测：导入发布后 `/`、`/products`、`/products/mindos`、`/products/aicourse`、`/solutions/enterprise-ai`、`/cases`、`/insights`、`/contact`、`/privacy`、`/terms` 返回 200；HTML 含 `theme-mizhike-blue`、`application/ld+json`（Organization/WebSite/BreadcrumbList）、头部“预约演示”、页脚隐私政策/用户协议；旧路由 `/products/ai-course` 返回 404。
- Playwright（本机 Edge/Chromium headless，真实 Next 生产构建）18 个代表路由（含 2 篇洞察详情）× 5 视口（1440/1024/768/390/360）共 90 次页面检查：0 问题——无横向溢出、每页唯一 H1、无重复 ID、触控目标 ≥44px、无破图、无控制台错误、头部 CTA 为“预约演示”、JSON-LD 类型正确；`/contact` 在官网主题下仅 1 个表单。
- 元信息核对：`og:locale=zh_CN`、`twitter:card/title/description` 输出正确；`/insights` 五张卡片链接到 5 篇实践方法详情页并进入 sitemap。
- 联系表单（自动化 API 测试）：`fullName`/`organization`/`interests` 写入 `leads.full_name`/`organization`/`interests`（JSON 数组），`purpose` 保持原始需求说明；同幂等键同载荷返回同一 leadId、不同载荷 409；未知关注方向/类型错误 400；旧协议无结构化字段仍 202；管理端 `GET /api/admin/leads` 返回结构化字段；`purge_expired_leads` 同时清空联系人、需求说明与结构化字段。旧版浏览器提交“姓名：…”合并文本到 purpose 的兼容路径仍可正常入库（作为普通 purpose 文本）。
- 旧路由 301 自动化测试：新站发布前 `/partners` 仍 200、`/products/ai-course` 404；发布后 `/partners`→`/contact`、`/products/ai-course`→`/products/aicourse`、`/products/mind-os`→`/products/mindos`、`/products/deeptutor-platform`→`/products/deeptutor`、`/products/ai-talent`→`/products/aitalent`、`/products/skillseekers`→`/products`、`/solutions/k12`→`/solutions/education`、`/solutions/enterprise-talent`→`/solutions/enterprise-learning`、`/solutions/knowledge-ai`→`/solutions/knowledge-intelligence` 均返回 301；映射校验拒绝循环、链式、外部 URL 与保留前缀。
- 客户案例自动化测试（`tests/test_case_study.py`，3 passed）：字段校验拒绝非法授权状态/未知字段/非法日期；`pending` 案例发布返回 409 且公开页面/API 404；`approved` 案例发布后 `/cases` 列表与 `/cases/<slug>`、`/api/public/content/cases[/slug]` 正常返回且不含 `permissionsStatus`；教育站无泄漏；篡改修订为 `pending` 后公开投影仍 fail-closed；CMS/渲染器源码契约通过。相关回归（内容注册表、清单、服务套餐、契约）共 12 passed。
- 新闻洞察自动化测试（`tests/test_insight.py`，3 passed）：字段校验拒绝未知字段/HTML/空分节/非法日期与更新日期早于发布日期；未发布洞察公开 404 且不出现在列表；审核发布后 `/insights` 返回 `insight_list`（分类/摘要/href）、`/insights/<slug>` 与 `/api/public/content/insights[/slug]` 返回完整分节正文与标签；教育站无泄漏；CMS/渲染器契约（含“加载更多”）通过。相关回归（案例、服务套餐、内容注册表、清单）共 13 passed；前端 `npm run lint`/`npm run build` 通过。
- 未执行：生产部署、真实 DNS/TLS/备案、法务与品牌审批、真实产品素材与案例/稿件录入。
