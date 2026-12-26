# AP-PORTAL-004B 执行回执

- 日期：2026-12-26
- 任务包：`AP-PORTAL-004B_Mizhike_MultiTalent_Portal_Mobile_Design_TaskPack_V1.0.zip`
- repo / 基线 SHA / 新 SHA / 分支：`wangking211/ai-portal` / 当前 `main` HEAD `1bf56a3d98b8308c8c1d11aede6e20d24c975c01` / 尚未提交 / `main`
- 环境：Windows 本地 HTTP、隔离 HTTPS（443/80）、staging 门禁。未改 DNS，未发布生产，未对生产数据执行自动脚本。
- 历史报告保留：004A 见 `docs/REPORT-004A.md`，003B-00R1 见根目录 `REPORT.md`。本轮矩阵见 `tests/acceptance-004b.csv`。
- `frontend/AGENTS.md` 仍为未跟踪生成文件，不纳入交付。

## 范围

一个 Portal 工程、多站点。education `siteId` 未重建、未覆盖历史发布。教师培养门户提案域名为 `educator.mizhike.com`。`teacher/mtutor/read/mindos.mizhike.com` 保持保留。`app/auth/admin.mizhike.com` 仍只是提案，当前验证 origin 未切换。Auth 仍是唯一登录 authority。

试点顺序仍是工程师、职教、企业人才。工厂只创建草稿，不自动验证域名，不自动发布。

## 已实现

- 域名状态：提案、TXT/预授权验证、TLS ready、platform_admin 激活/停用。未知、未验证、草稿 host 404。
- 生产 `create_site` 不自动验证或发布；test/dev 仍可按既有种子自动激活。
- Next `proxy.ts` 用精确批准 host，不再用 `app.`/`admin.` 前缀。公共 GET/HEAD 别名可通过 `/api/public/canonical` 做 308，营销参数走 allowlist。
- 七套 theme/layout token、移动抽屉 + 4 项底栏、ResponsiveMedia、LeadForm 同一次提交复用 idempotency key。
- CMS 培养门户模板向导与域名面板。education 首页只列出已激活且已发布的培养门户；草稿不出现跳转。
- 004B 七个单站 bundle 共 127 页放入 `content/004b/`。导入校验仍不接受 mobile/brand token 字段。
- 旧种子 v1 页面在保存路径规范化为 v2，修复 CMS `pages/batch` 400。

## 本地验证

- `python -m pytest -q`：**115 passed**
- `python -m pytest -q tests/test_004b.py`：**11 passed**
- `cd frontend && npm run lint` / `typecheck` / staging 与 TLS 触发的 `next build`：通过。HTTP E2E 使用 build `y_gJUed1iz6fJ3yYioVgQ`
- HTTP E2E `python scripts/run_e2e.py`：原场景 + `mobile-overflow-drawer` 全部 PASS。CMS 保存回执为“草稿已保存”
- TLS E2E `python scripts/e2e_tls/run.py`：10 个场景 PASS。`ignoreHTTPSErrors=false`，默认信任拒绝测试证书，未认证浏览器探测匹配 `ERR_CERT_AUTHORITY_INVALID`。Windows 正向浏览器用 SPKI pin，未改用户信任库。`tls-login-surfaces` 之后 `www.portal.test` 导航成功，撤权样本齐全
- staging `python scripts/run_e2e_staging.py`：无 token 401，robots Disallow，**contentAvailable=false**，不写成已发布内容

锁文件：

- `requirements.lock` sha256 `aee6a86322836bc93f198588bf6986069d237bc0367f84f6874fe63f0b4873a5`
- `frontend/package-lock.json` sha256 `32d4cd072466dcff11f2721bfeb591264a014f3a308e080bc1779833559f3389`

以上是本地证据，不是同 SHA GitHub CI，也不是生产 GO。

## 明确未跑 / 阻塞

- 新 SHA 的 GitHub python/frontend/browser/tls/staging
- 真实 DNS、证书、ingress、生产发布
- 七主题桌面 / 390 / 768 视觉截图（草稿站未公开）
- 127 页发布后的浏览器直达
- iOS / Android / 微信真机
- Lighthouse / RUM
- 品牌、课程、未成年人流程的人工运营审核

B16、B20、B25 保持 `NOT_RUN`。
