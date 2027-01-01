# content/website-v1 — 知习行官方网站 V1.0 配置包

来源：`知习行官方网站_OpenCode开发任务包_V1.0.zip`（主域名 `mizhike.com`）。
应用方式与审计结论见 `docs/website/AUDIT_REPORT.md`、`docs/website/IMPLEMENTATION_PLAN.md`。

## 包含内容

- `bundle.json`：符合 `portal.cms/v2` 严格 schema 的 CMS 草稿导入包（单站点 `corporate`，31 页、234 区块；含 `/downloads` 资料获取页、产品/方案/洞察常见问题、自查清单、交付路径与行业落地要点等；`/privacy` 与 `/terms` 已替换为 V1.0 正式文案：2027-01-01 生效，载明运营主体广州市知习行信息科技有限公司与官网「联系我们」联系渠道）。
  - 主题：`mizhike-blue`（`frontend/app/globals.css` 中的 `.site-shell.theme-mizhike-blue`）。
  - 导航：首页 / 产品 / 解决方案 / 行业应用 / 客户案例 / 新闻洞察 / 关于我们 / 预约演示（`/contact`，显示为头部主按钮）。
  - 路由：首页、`/about`、`/products`、10 个 `/products/<slug>`、`/solutions`、5 个 `/solutions/<slug>`、`/industries`、`/cases`、`/insights`、3 个 `/insights/<slug>` 实践方法详情、`/contact`、`/privacy`、`/terms`。
  - 洞察详情（实践方法，非虚构新闻，共 5 篇）：`/insights/knowledge-to-capability`、`/insights/role-capability-learning-path`、`/insights/enterprise-ai-collaboration-path`、`/insights/assessment-to-action`、`/insights/content-workflow-human-review`。
- `redirects.json`：`corporate` 站点旧路由（004a）→ 新路由的 301 受控映射（`portal.redirects/v1`，14 条）。仅当旧路由已从已发布页面移除且新目标路由已发布时公开路由才返回 301，新站发布前旧页面保持可访问；未知路径仍 404。
  - 产品 slug 对应任务包：`mindos`、`reading-intelligence`、`deeptutor`、`aicourse`、`assessment`、`aitalent`、`career-platform`、`content-intelligence`、`device-control`、`robot`。
  - 产品 `productId` 复用 `content/004a/config/products.json` 中的注册 ID（仅作引用校验，不复制主数据）。

## 不在配置包内（不得伪造）

- VI 定稿/商标签核、公司英文法定名称、联系方式/地址、ICP 备案与版权信息（Logo SVG 资产包 V1.0 已提供并集成，见 `docs/website/brand/` 与 `frontend/public/assets/brand/`，仍为非最终商标确认稿）；
- 真实产品截图/演示素材、产品正式访问 URL（外链）；
- 客户案例内容与授权：`case_study` 内容类型与授权门禁已提供（CMS「客户案例」页签，仅 `permissionsStatus=approved` 可发布公开）；当前无真实授权案例，`/cases` 为典型场景占位页；
- 真实新闻与行业洞察稿件：`insight` 内容类型已提供（CMS「新闻洞察」，含分类/搜索/加载更多列表与详情）；当前内置 5 篇通用实践方法 CMS 页面文章，不含虚构新闻/日期/作者，真实稿件待业务提供后录入发布；
- 隐私政策/用户协议如需列示统一社会信用代码、注册地址、专用联系邮箱等主体信息时的补充确认（页面已配置 V1.0 正式文案，2027-01-01 生效）；
- OG 分享图片、资料下载文件。

## 校验与应用

```powershell
cd E:\workSpace\AIProjectV2\ai-platform\products\ai-portal
# 仅校验 + 打印 diff（不写库）
python scripts/apply_website_bundle.py
# 写入草稿（不发布）
python scripts/apply_website_bundle.py --apply --mode replace --base-published 1
```

管理 API 等价入口：`POST /api/admin/sites/corporate/imports/validate` 与 `POST /api/admin/sites/corporate/imports/draft`（`mode=replace` 需 `confirmReplace=true`）。

> `mode=replace` 会移除该站点旧草稿中不在本包内的路由（例如 004a 的 `/products/ai-course`、`/products/mind-os`、`/solutions/k12` 等）。新站发布后这些旧路由由 `redirects.json` 返回 301；发布前仍由旧已发布版本提供页面。
