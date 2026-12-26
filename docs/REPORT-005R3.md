# REPORT-005R3 · Content Studio 运营 UI 与真实试点

- 日期：2026-12-26
- 任务包：`AP-PORTAL-005R3_Content_Studio_Operator_UI_and_Real_Pilot_TaskPack_V1.0.zip`
- 验收矩阵：`tests/acceptance-005r3.csv`（50 行实填）
- `frontend/AGENTS.md` 为未跟踪生成文件，不纳入交付。

## 基线与版本

| 项 | 值 |
| --- | --- |
| repo / 默认分支 | `wangking211/ai-portal` / `main` |
| baseline SHA | `9037250745056084776727c196b562da0ba1e47e`（005R2） |
| tested SHA | 工作区未提交改动，基于 baseline；提交后以新 SHA 为准 |
| deployment SHA | 无。未部署、未连接任何已部署环境 |
| owner / gate | 未指定 owner；无 GO 批准 |

本轮改动文件：

- 后端：`src/ai_portal/content_routes.py`、`src/ai_portal/content_store.py`、`src/ai_portal/log_redact.py`
- BFF/前端：`frontend/lib/proxy.ts`、`frontend/lib/studio.ts`（新）、`frontend/components/ContentAdmin.tsx`（重写）、`frontend/components/studio/*`（新：ReviewPanel、TypedPreview、SitePanel、EntityEditor、ModuleEditor、RefPicker、ConflictQueue、fields）、`frontend/components/public/TypedContent.tsx`、`frontend/app/globals.css`
- 测试与脚本：`tests/test_005r3.py`（新）、`scripts/e2e_005r3.mjs`（新）、`scripts/run_e2e.py`（新增 `AI_PORTAL_E2E_SCRIPT` 选择脚本）

无新表、无新 migration、无新 Runtime/Queue/Registry。新增 endpoint：无（只为已有 005R2 endpoint 加了代理白名单与 UI 消费者）。

## 执行与测试

环境：Windows 10 本地，Python 3.12.9，Node 24.15.0，Chromium（Playwright）。全部为 **fixture** 环境（`APP_ENV=test`、`DEMO_SEED=true`、本地 auth/portal/RP/Next 进程），结果最高计 `PASS_FIXTURE`，不计 `PASS_REAL`。

| 命令 | 结果 |
| --- | --- |
| `python -m pytest -q -p no:cacheprovider -W ignore`（全量） | 166 passed，exit 0（在第 7 个 005R3 用例加入前运行） |
| `python -m pytest -q tests/test_005r3.py` | 7 passed，exit 0 |
| `python -m pytest -q tests/test_005.py tests/test_005r1.py tests/test_005r2.py` | 36 passed，exit 0 |
| `cd frontend; npm run typecheck` / `npm run lint` / `npm run build` | 全部 exit 0 |
| `AI_PORTAL_E2E_SCRIPT=e2e_005r3.mjs python scripts/run_e2e.py` | 11/11 PASS_FIXTURE，exit 0；故意失败自检非零 |
| `python scripts/run_e2e.py`（003 回归） | 全部场景 PASS，evidence scan passed，exit 0（见下方说明） |
| `python scripts/scan_evidence.py` | evidence scan passed |

证据：`evidence/005r3-e2e-results.json`、`evidence/005r3-review-preview.png`、`evidence/005r3-preview-390.png`、`evidence/005r3-public-course.png`、`evidence/e2e_005r3-run-meta.json`。证据不含 preview handle、CSRF token 或密码（脚本自扫描 + 共享 scan）。

### R3-00 基线

- 旧 UI 行内“发布到本站”不带 `candidateDigest`，服务端已拒绝（409、无 release）；本轮移除该按钮，改为审核面板流程。没有为兼容旧 UI 放宽后端规则。
- migration 009/010/011 混绑演练沿用 005R2 drill（fixture），备份/恢复/重跑通过。
- 已部署环境只读核对：**BLOCKED**（无访问）。

### R3-01～03 浏览器实测（fixture）

`scripts/e2e_005r3.mjs`，平台管理员在 `admin.portal.test:3010` 真实点击：

1. Dry-run → 导入草稿：匿名 typed API 404。
2. 提交 → 批准：行状态 approved，匿名仍 404。
3. 站点覆盖编辑：未保存时“审核并发布”禁用；保存后可审核。
4. 审核面板：显示完整 `sha256:` 摘要、站点/语言/slug/修订/可见性/媒体/覆盖键/绑定与指针版本/当前线上与完整 diff；未生成预览前确认按钮禁用。取消期间 0 次 publish POST。
5. 私有预览：`private, no-store`；DRAFT 条；站点主题壳；预览内 0 个可点击链接；handle 不在 URL、localStorage、sessionStorage；390 宽度用容器查询正确折行。匿名与他租户 editor 读取 handle 均 404。
6. 第二浏览器会话修改同一绑定 → 第一会话确认发布得到 409，digest 变化，勾选清除且必须重新生成预览；匿名仍 404。
7. 重新预览 → 确认，双击只产生 1 次 POST（200）；匿名 API 200 且覆盖生效，公开课程页显示覆盖内容。
8. 代理：candidate 200；未列路径、错误方法、`%2F` 编码路径、非法 handle 均 404；无 CSRF 的 POST 403。
9. 冲突队列：平台管理员可见；site_editor 无入口、API 403、看不到 education 站，带 CSRF 直接 publish 403。
10. 慢响应切站：corporate 列表人为延迟 2.5s，切回 education 后旧响应未覆盖。

后端补充（`tests/test_005r3.py`）：已有绑定在无 `expectedVersion` 时覆盖返回 409；绑定行带 `currentReleaseId`；长 diff 带 `truncated` 与完整值；产品 registry/claims 只读、verified 能力只能原样沿用不可新造；师资档案源事实只读、简介可改；六类实体私有预览（no-store、noindex、CTA 禁用）与 handle 过期 404；access log 去除 preview handle 与 query。

### 003 回归

第一次回归运行中，003 的全部场景 PASS，但 runner 以 1 退出：共享 `scan_evidence.py` 把本轮新证据里的 `state=approved` 文本误判为 OAuth 参数。已把该字段改名为 `rowApproved`，并让 005R3 脚本使用同一敏感模式自扫描；重新生成证据后 scan 通过。003 干净重跑：全部场景 PASS，`evidence scan passed`，exit 0。

### R3-04～06

- 六类 editor（课程/方案/产品/角色/师资档案/项目）已实现：按 `sourceLocked` 只读源事实，引用只能从 options API 选择，模块使用随机稳定 ID。仅 typecheck/build 与服务端规则测试；**浏览器编辑流程 NOT_RUN**。
- 公开详情：只有课程详情在 fixture 中截图。八站、其余类型、宽度矩阵、SEO：NOT_RUN。
- 作品运营：本轮未执行，NOT_RUN。

### R3-07 真实源 manifest

AICourse / DeepTutor / Career 均无可用端点 manifest、部署版本与服务凭据：全部 **BLOCKED_REAL_SOURCE**。仅有 Memory/mock HTTP 适配器 fail-closed 测试，不计真实集成。未上传任何真实个人资料。

### R3-08 / R3-09

- 4 站试点：NO_GO（未执行，不声称上线）。八站 32 组合截图 NOT_RUN。真机 BLOCKED_DEVICE。
- 未改 DNS、issuer、SSO；未对部署环境核对。
- 线索交接、同候选 CI 5 jobs、三次 TLS：NOT_RUN（改动未提交/推送）。

## 发布判定

- **P0 失败**：无已知失败用例。P0 未完成：R3-00-03、R3-02-05、R3-03-02～04、R3-07-*、R3-08-04、R3-09-02～04。
- **fixture-only**：所有 PASS 均为 PASS_FIXTURE。
- **source blocked**：R3-07-01～06。
- **8 站分项**：未执行。
- **3 次同候选 TLS / maxRejectMs 对比 SLA**：未执行，无 SLA 证据。
- **owner 批准**：无。
- **migration 回滚**：本轮无新 migration；011 回滚沿用 005R2 drill 的 restore。
- **flags**：保持默认关闭，本轮未改默认值。
- **DNS、认证、真实公开资料授权**：未改动，未获授权。

| feature | 判定 |
| --- | --- |
| Content Studio 发布审核 UI（R3-01/02/03） | NO_GO（fixture 通过，无 owner 批准与同候选 CI/TLS） |
| 六类 editor（R3-04） | NO_GO（浏览器流程未跑） |
| 公开详情 / 作品（R3-05/06） | NO_GO |
| 真实源试点（R3-07/08） | NO_GO（BLOCKED_REAL_SOURCE） |
| 生产发布（R3-09） | NO_GO |

## 下一步

1. 提交本轮改动，跑同候选 CI（5 jobs）与三次 TLS，并把 `e2e_005r3.mjs` 接入 CI browser job。
2. 补浏览器用例：locale 精确匹配的发布/回滚、回滚未选择与撤回竞争、冲突四动作（需构造冲突 fixture）、六类 editor 编辑保存、模块增删。
3. 列表与 options 改为 SQL keyset 并做 10k fixture 计时（审计 A4）。
4. 由各源 owner 提供 AICourse / DeepTutor / Career 端点 manifest 与服务凭据后，才能进入 R3-07 真实联合验证。
5. 指定 Portal owner 进行 GO/NO_GO 签核。
