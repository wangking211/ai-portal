# AI Portal / 知习行

多站点公开站、工作台入口和运营后台。登录由独立 Auth 进程提供 OIDC authorization code + PKCE。Portal 与 Auth 均使用 FastAPI + Uvicorn；Portal 不访问身份库或密码哈希。

## 本地启动

```powershell
cd E:\workSpace\AIProjectV2\ai-platform\products\ai-portal
python -m pip install -e ".[test]"
cd frontend
npm install
cd ..
python scripts/run_local.py
```

- Auth: http://127.0.0.1:8100
- Portal API / Jinja fallback: http://127.0.0.1:8080
- Next 前端: http://127.0.0.1:3010
- 本地课程测试 RP: http://course.portal.test:8201
- 本地学习测试 RP: http://tutor.portal.test:8202

本机 `*.example.test` / `*.portal.test` 默认不解析。HTTP 测试使用 `Host` 头。浏览器用 Chromium `host-resolver-rules` 映射，不改全局 hosts。开发环境下，Next 通过带代理 token 的 `X-Portal-Site-Host` 把原始 Host 转给 FastAPI。未持有该 token 的 `X-Forwarded-Host` 仍被忽略。目录 token 与代理 token 分开存放。

本地演示账号仅 development/test，禁止用于生产：

| 用户 | 密码 | 租户 | 角色 |
|---|---|---|---|
| alice | PortalDemo!23 | demo-tenant-a | learner + aicourse |
| bob | PortalDemo!23 | demo-tenant-b | learner + deeptutor |
| editor | PortalDemo!23 | demo-tenant-a | site_editor |
| reviewer | PortalDemo!23 | demo-tenant-a | site_reviewer |
| operator | PortalDemo!23 | demo-tenant-a | operator |
| tenantadmin | PortalDemo!23 | demo-tenant-a | tenant_admin |

`APP_ENV=staging|production` 缺少真实配置时拒绝启动。

## AP-PORTAL-004A 品牌官网 CMS 内容（本地草稿）

- 候选配置与示意素材：`content/004a/config`、`content/004a/assets`（2 站点、41 页、12 产品、7 方案、7 课程方向、6 素材）。
- `APP_ENV=development` 且 `DEMO_SEED=true` 时，`AI_PORTAL_CATALOG_SEED` 默认为 true：服务启动时为 `corporate`、`education` 写入 rev2 CMS v2 草稿，保留已发布 rev1；`test/staging/production` 不自动写入。也可显式设置 `AI_PORTAL_CATALOG_SEED=false` 关闭。
- 种子素材状态为 `review_required`，草稿鉴权预览可见；审核员需在后台「素材库」批准素材后，草稿才能通过发布门禁。发布后公开站点与 `/api/public/pages?route=&locale=` 才返回新页面。
- 编辑器入口：登录 `admin.portal.test:3010/admin/sites/corporate`（editor 编辑/提交，reviewer 批准素材/发布/回滚）。执行回执与验收矩阵见 `docs/REPORT-004A.md`、`tests/acceptance-004a.csv`。

## 知习行官方网站 V1.0（mizhike.com）配置包

- 审查结论与实施计划：`docs/website/AUDIT_REPORT.md`、`docs/website/IMPLEMENTATION_PLAN.md`。
- CMS v2 草稿包：`content/website-v1/bundle.json`（`corporate` 站点 31 页、234 区块、主题 `mizhike-blue`、8 项导航含主 CTA“预约演示”；含 `/downloads` 资料获取页；隐私政策/用户协议为 V1.0 文案；另提供 `/search` 站内搜索与 5 个解决方案架构示意图），说明见 `content/website-v1/README.md`。
- 官网主题下 `/contact` 只展示 `LeadForm` 的 website 变体（姓名/公司/联系方式/关注方向/需求说明/隐私同意），结构化字段（`fullName`/`organization`/`interests`）经 `/api/public/leads` 写入 `leads` 表新增可空列（迁移 `024_portal.sql`），保留期清理同步清空。
- 旧 004a 路由在新官网发布后按 `content/website-v1/redirects.json` 返回 301；新站未发布前旧路由保持原状。
- 客户案例内容类型 `case_study`（CMS「客户案例」）：`permissionsStatus=approved` 才允许发布/回滚/公开；公开 `/cases`、`/cases/<slug>`、`/api/public/content/cases[/slug]`。
- 新闻洞察内容类型 `insight`（CMS「新闻洞察」）：分类/摘要/分节正文/标签/发布与更新日期/SEO；公开 `/insights`（分类筛选、搜索、加载更多）、`/insights/<slug>`、`/api/public/content/insights[/slug]`。
- 校验/应用（默认 dry-run，只写草稿，不绕过审核发布）：

```powershell
python scripts/apply_website_bundle.py
python scripts/apply_website_bundle.py --apply --mode replace --base-published 1
```

- 品牌 Logo：`知习行LOGO_SVG官网使用资产包_V1.0` 已落地到 `frontend/public/assets/brand/` 与 `docs/website/brand/`，官网主题页头/页脚/favicon 已使用；正式印刷与商标申请前仍需品牌方最终确认。
- 上线前仍需业务/法务/运维提供：VI 最终签核、联系方式与备案信息、真实产品截图与产品 URL、授权案例、文章内容，以及隐私政策/用户协议如需列示统一社会信用代码、注册地址、专用联系邮箱等主体信息时的补充确认。

## 测试

```powershell
python -m pytest -q
```

隔离 HTTPS 验收：`python scripts/e2e_tls/run.py`。使用本地测试 CA 与 TLS ingress，不改真实 DNS，不关闭证书校验。

本地 staging 访问控制：`python scripts/run_e2e_staging.py`。这是 staging profile 的 HTTP 与浏览器门禁，不是已批准的 staging 部署。

真实 AICourse / DeepTutor 接入、平台 registry pin、staging TLS 完成前，不得声称生产 SSO 已交付。
