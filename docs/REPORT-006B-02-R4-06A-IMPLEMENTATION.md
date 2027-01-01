# R4-06A 作品中心与成长中心整合 — 实现报告

- 任务包：`AP-PORTAL-006B-02-R4-06A_Works_Center_Integration_V1.0.zip`
- 任务包 SHA-256：`0DC71DE4F44041D4DD4D405071FA3C3CE17DB6753EAB4FF427E09B8C15FFA749`
- 基线报告：`docs/REPORT-006B-02-R4-06A-BASELINE.md`
- 实现范围：Portal 侧复用 AP-INNOVATION-001 Showcase 的 Phase 1 集成与局部 Phase 3 时间线投影；另在独立仓库 `wangking211/ai-course` 完成 Phase 2 最小源端适配（提交 `f769913`）；未改 `ai-platform` Career/DeepTutor 源仓库
- 状态：**隔离测试、真实 PostgreSQL 源端集成测试与浏览器 fixture 验证完成；未部署、未打开生产 flag**

## 1. 实现摘要

### 1.1 后端（复用 Showcase，不新增表/迁移）

- `src/ai_portal/showcase_store.py`
  - 新增 `ShowcaseStore.update_listing`：仅允许 `draft`/`rejected` 更新 Portal 展示标题、摘要与分类；使用 `expectedEditVersion` 乐观锁，写审计 `showcase_update`，不修改来源 `work_id/revision_id/digest/grant_ref/grant_version`。
  - `admin_dict` 补充 `featured/sortOrder/createdAt/updatedAt/publishedAt` 供作者端与成长摘要在同一次响应中展示，不暴露给公开接口。
- `src/ai_portal/showcase_routes.py`
  - 工作台 `GET /api/workspace/works`：返回当前作者/租户 listing，补充逐项 `sourceStatus`、当前组织可用 `sites`，以及可导入源作品的最小核验信息（来源、work/revision、用途、成年/团队授权/导师评价状态）。
  - 新增 `PATCH /api/workspace/works/{listing_id}`：作者/租户、fresh session、CSRF 校验；仅草稿或被退回 listing 可编辑；冲突返回 409，非作者 403，发布/撤回态不可原地改动。
  - 新增 `GET /api/me/growth/works`：Portal BFF 只读聚合当前作者自己的 Showcase listing，返回：
    - 状态计数（草稿、审核中、已发布、待完善、授权失效）
    - 精选/代表作品（已发布，最多 5 项）
    - 最近更新（最多 5 项）
    - 待完善（draft/rejected，最多 5 项）
  - 聚合时逐项回源 `recheck`；来源 503 返回 503 且不返回任何旧标题/摘要，授权撤销或 revision/digest 不匹配的 listing 不计入展示；`Cache-Control: no-store`。
  - 导出 `showcase_lifecycle_events`：仅从 Portal `audit_events` 联表当前作者自己的 listing，投影 `showcase_draft/update/submit/approved/rejected/published/withdraw` 生命周期事件；不复制源作品正文/授权引用/审核人。
- `src/ai_portal/portal_app.py`
  - 成长总览和成长时间线在 `AI_PORTAL_SHOWCASE_ENABLED` 开启时合并上述 Portal 作品生命周期事件；关闭时不读取 Showcase。
  - 新增成长行动资源绑定 BFF：`GET/POST /api/me/growth/actions/{action_id}/bindings`，透传 Career CP-GROWTH 绑定的 `Idempotency-Key`、CSRF 与 scope 校验；不修改 Career 证据/绑定权威数据。
  - 修复成长时间线中目标/计划/行动/证据详情的中文占位符乱码。
- `src/ai_portal/showcase_source.py`
  - 将 `recruitment_share` 纳入显式 `PURPOSES` 常量，维持五种用途独立；公开 Showcase 仍只接受 `public_showcase`，`commercial` 在公开校验中继续拒绝。

### 1.2 前端（复用 `/workspace/works`，不新建第二套作品管理）

- `frontend/app/workspace/works/page.tsx`
  - 升级为统一工作台头的「作品中心」入口页面，加入返回工作台/我的成长与底部导航；不新增作者管理路由。
- `frontend/components/WorkspaceWorks.tsx`
  - 顶部操作：我的作品、创建作品、导入课程成果、返回我的成长。
  - 状态摘要：全部、草稿、审核中、已发布、待完善。
  - 精选作品 3–5 项（按已发布 listing，最多 5 项）、最近更新、分类/状态/来源筛选。
  - 来源筛选包含 AICourse、DeepTutor、Reading Intelligence、Content Intelligence、外部链接；后四类明确标注“未接入”，不编造数据。
  - 导入课程成果：站点选择、已授权源作品列表、导入前核验（来源、work/revision、用途、成年/团队授权/导师评价）、确认后仅创建 listing 草稿；来源不可用或关闭时禁用导入。
  - 作者操作：编辑草稿/退回作品（PATCH）、提交审核、查看公开页（仅已发布且来源可核验）、撤回；撤回后显示不可恢复说明。
  - 空状态引导从课程作业/实训项目导入；错误/状态使用 `role="alert"`/`role="status"`，所有输入有 label，主要操作满足 44px 触控高度，不使用本地存储或危险 HTML。
- `frontend/components/WorkspaceGrowth.tsx`
  - 成长总览新增「作品成果」模块：加载 `/api/me/growth/works`，展示状态摘要、精选/最近/待完善三列与「查看作品中心」；来源关闭/不可用时显示诚实状态且不展示缓存。
  - 成长页签加入「作品中心」链接；时间线来源筛选加入作品中心，事件徽标标明“Portal 审计记录”。
  - 在已生效计划的行动卡片中加入「引用作品（source_ref）」：只列出当前作者已发布且来源可回源核验的 work listing，经用户显式确认后调用 Career binding API（`provider=MANUAL`、`confirmed=true`，保存 `portal-work:{listingId}:revision:{revisionId}`）。界面明确标注这是人工确认引用，`verification=USER_CONFIRMED`，**不代表外部来源验证或能力证据**；真实 AICourse/Career provider 事件绑定仍保持 `BLOCKED_REAL_SOURCE`。
- `frontend/lib/works.ts`（新文件，供作品页与成长总览共享）
  - 作品/导入/摘要类型、状态/分类/来源/用途/来源状态中文标签与时间格式化。
- `frontend/lib/growth.ts`
  - 时间线来源名称补充 `works: 作品中心`。
- `frontend/lib/proxy.ts`
  - 代理白名单新增 `PATCH /api/workspace/works/{uuid}` 与 `POST /api/me/growth/actions/{uuid}/bindings`；沿用 `If-Match`/`Idempotency-Key` 透传。
- `frontend/app/workspace/page.tsx`、`services/page.tsx`、`growth/page.tsx`
  - 底部导航统一使用「作品中心」；移除工作台重复的“我的学习/我的成果”双入口歧义。
- `frontend/app/globals.css`
  - 新增 `.wc-*` 作品中心与 `.gr-works-*` 成长作品摘要样式，包含 1023px/600px 响应式单列与焦点可见样式；补充行动作品引用的复选框/下拉样式。
- `scripts/e2e_005r5a.mjs`
  - 同步升级隔离 fixture 浏览器测试到新作品中心（导入前核验、创建草稿、编辑摘要/分类、提交审核、运营发布、公开展示、撤回/撤权 hidden）。
  - 新增成长总览「作品成果」桌面/移动检查（无横向溢出、精选/最近/待完善、作品中心入口）与 grant 撤销后成长摘要不泄露旧作品标题检查。
  - 证据输出：`evidence/005r5a-*.png`、`evidence/005r5a-e2e-results.json`、`evidence/scan-summary-005r5a.json`（均为测试 fixture，不代表真实源）。

### 1.3 明确的未实现/边界

- **AICourse 源端适配（Phase 2 最小实现，独立仓库 `ai-course` 提交 `f769913`）**
  - 源作品复用已批改的 `HomeworkSubmission`；不可变 `revision_id`/`digest` 由作业内容、附件元数据、作业标题/说明、批改元数据与时间戳规范化派生；不返回正文、附件 URL、分数或导师私密评语。
  - 新增 additive 表 `ShowcasePurposeGrant`（迁移 `20270101090000_showcase_purpose_grant`）保存 `workId/revisionId/digest/purpose/state/version/grantRef` 及租户/身份绑定；新增 additive 表 `ShowcaseWorkContributor`（迁移 `20270101120000_showcase_work_contributor`）仅保存团队成员邀请与本人同意状态及身份快照，作为团队逐人授权门禁；未新增作品表、身份表或媒体存储。
  - 源端内部接口对齐 Portal 现有 `HttpShowcaseSource` 契约：
    - `GET /internal/innovation/v1/eligible`
    - `GET /internal/innovation/v1/publishable-projection`
    - 要求 `SHOWCASE_SOURCE_ENABLED`（默认关闭）、`AI_PORTAL_SHOWCASE_SERVICE_TOKEN` Bearer 与 `X-Portal-Audience: ai-course`；返回原始 JSON 且 `Cache-Control: no-store`，不信任浏览器 Cookie。
  - 作者 grant API（AICourse 会话认证）：`GET/POST /api/showcase/grants`、`POST /api/showcase/grants/{grantId}/revoke`、`GET /api/showcase/works`；创建前校验作业归属/租户、已批改（`graded` + `gradedById`）、`IdentityLink` active、组织成员成年生日（`>=18`）；未知年龄/缺 link/未批改/未同意团队贡献者 fail closed；撤销幂等并递增 version，使 Portal 固定版本失效。
  - 团队逐人授权 API：`GET /api/showcase/contributors`、`POST /api/showcase/works/{submissionId}/contributors`（同租户邮箱邀请）、`POST /api/showcase/contributors/{contributorId}/respond`（仅被邀请成员本人可同意/拒绝/撤回）；所有受邀成员完成身份映射、成年核验并本人同意前，创建 grant 与投影返回 `team_consent_incomplete` fail closed；成员或同意状态变化改变不可变 revision，旧 grant 自动失效。
  - 作者端 UI（`ai-course` 提交 `6026893` + `d3b4bac`）：个人中心 → 学习成果 →「作品授权」(`/user?tab=showcase-grants`) 列出已批改作业、诚实展示 `grant_required/grant_revoked/team_consent_incomplete/identity_link_required/age_verification_required` 状态、创建/撤回 `public_showcase` grant、邀请团队成员并处理团队授权邀请（同意/拒绝/撤回同意）；不展示正文/附件/成绩/私密评语。其他用途 UI、预览媒体/公开主页绑定仍未做。
  - 真实 PostgreSQL 16（隔离临时实例）验证：当前 baseline + 两个 additive 迁移、上一版 baseline 上增量应用 `ShowcaseWorkContributor` 迁移、双租户/双机构隔离、真实 route handler 输出、撤权、团队成员邀请/同意/拒绝与投影 creators；未运行生产迁移或真实 Portal HTTP 部署链条。
- **Portal ↔ AICourse HTTP 联调 / JOINT-01**：已完成隔离 loopback HTTP 联调：Portal `HttpShowcaseSource` 真实调用 AICourse route handler（真实 `NextRequest/NextResponse` + 隔离 PG16），完成 workspace eligible → 创建 listing → 提交/审核/发布 → 公开读取；随后将 grant 撤权后公开详情 404、列表隐藏、workspace `sourceStatus=DENIED`、成长摘要 `source_denied=1` 且无旧标题。尚未在完整 Next 生产构建 + staging 双租户/双机构 + Portal/Auth/AICourse 独立进程链路跑 JOINT-01；AICourse 作者端「作品授权」与团队逐人授权 UI 已实现（尚未做真实浏览器 E2E），`d3b4bac` 团队贡献者链路未重新跑 Portal loopback HTTP；其他 purpose UI、预览媒体审批/公开主页绑定未实现，整体仍为 `PARTIAL_FIXTURE`，真实 staging Gate 保持 `NOT_RUN`。
- **DeepTutor / Reading Intelligence / Content Intelligence / 外部链接**：无服务间最小投影契约，页面只展示“未接入”，不导入、不伪造。
- **导师分配/跨机构访问**：现有 Showcase 只实现作者/租户/机构/运营边界；导师按分配关系访问仍 `BLOCKED_REAL_SOURCE`。
- **完整 Phase 3 证据/任务绑定**：CP-GROWTH 有 `resource_ref` 与证据投影契约；本轮已接通行动 `MANUAL` 人工确认作品引用（只保存 `portal-work:{listingId}:revision:{revisionId}`，`USER_CONFIRMED`），但不把它当作来源验证或能力证据。AICourse→Career 真实 provider 绑定/证据事件联调未做，仍为 `BLOCKED_REAL_SOURCE`。
- **未做**：真实 staging/生产浏览器与用户/导师/机构走查、Portal↔AICourse live HTTP E2E、生产部署、生产迁移、生产 flag 开启、Robot 商品/订单联调、ADR-003 批准。

## 2. 验证记录

在 `E:\workSpace\AIProjectV2\ai-platform\products\ai-portal` 执行：

| 检查 | 命令 | 结果 |
|---|---|---|
| R4-06A 专项 | `python -m pytest tests/test_r406a_works_center.py -q` | **3 passed** |
| Showcase/成长/工作台回归 | `python -m pytest tests/test_r406a_works_center.py tests/test_r406_growth.py tests/test_006a_showcase.py tests/test_innovation_ap01.py tests/test_005.py tests/test_006b01r3a_b02b1.py tests/test_006b01r3a_b02b2b1.py tests/test_r402_visual_contract.py tests/test_r404_sso_workspace.py tests/test_r405_my_services.py -q` | **55 passed** |
| Portal 全量回归（Phase 1 提交 `fb600ff` 后） | `python -m pytest -q` | **429 passed, 5 skipped, 61 subtests passed**（本地 test 环境） |
| 前端类型 | `npm run typecheck` | 通过 |
| 前端构建 | `npm run build` | 通过；路由包含 `/workspace`、`/workspace/growth`、`/workspace/services`、`/workspace/works`、`/works`、`/works/[slug]` 等 |
| 隔离 fixture 浏览器 E2E（含 R4-06A） | `AI_PORTAL_E2E_SCRIPT=e2e_005r5a.mjs AI_PORTAL_E2E_SKIP_BUILD=1 python scripts/run_e2e.py` | **21 PASS_FIXTURE + 128 路由矩阵通过 + evidence scan passed（exit 0）**；输出 `005r5a-growth-works-desktop.png`、`005r5a-growth-works-mobile.png`、`005r5a-works-center-mobile.png` 等；fixture 不等同真实源 |
| AICourse showcase source / 作者 UI 单元测试（`f769913` + `6026893` + `2f08785` + `d3b4bac`） | `vitest run apps/pc/src/services/__tests__/showcase-source.service.test.ts apps/pc/src/app/user/_components/__tests__/nav-groups.test.ts apps/pc/src/app/user/_components/__tests__/showcase-grants-tab.test.tsx apps/pc/src/services/__tests__/showcase-source.integration.test.ts`（隔离 PG 环境变量） | **22 passed**（11 服务/路由 + 5 导航分组 + 4 作者授权/团队 UI 交互 + 2 真实 PG 集成） |
| AICourse 真实 PG 隔离集成（`d3b4bac`） | embedded PostgreSQL 16 + 临时库 `ai_course_test_r406a_team` + `SHOWCASE_INTEGRATION_GUARD=isolated-test` | **2 passed**：当前 baseline + 双 additive 迁移、双租户/双机构、grant 创建/解析/列表/撤权、真实 route handler、团队邀请/同意/拒绝及投影 creators；另验证上一版 baseline 增量应用 `ShowcaseWorkContributor` 迁移成功 |
| AICourse 类型/迁移检查（`d3b4bac`） | `tsc -p apps/pc/tsconfig.json --noEmit`、`prisma validate`、`check-migration-manifest`、`check-baseline`、eslint 修改/新增文件 | 全部通过；manifest 72 migrations，baseline 与 schema 一致 |
| Portal↔AICourse 隔离 loopback HTTP 联调 | Portal `HttpShowcaseSource` → 真实 AICourse route handler（loopback HTTP + 隔离 PG16）：eligible、创建/审核/发布、公开读取、撤权后 404/列表隐藏/workspace DENIED/growth source_denied=1 | **PASS_FIXTURE**（非完整 Next 构建/staging） |
| 生产级 JOINT-01 双租户/双机构 staging 联调 | 尚未启动 Portal/Auth/AICourse 独立部署进程链路与 ADR/安全评审 | **NOT_RUN / BLOCKED** |
| 真实浏览器 360/390/430/1440 各视口与用户走查 | 隔离 fixture 已完成作品中心/成长总览 1440 与 390；真实走查未执行 | **PARTIAL_FIXTURE**（remainder NOT_RUN） |
| 真实源授权撤销/超时 E2E | 隔离 fixture 与 AICourse 隔离 PG 已覆盖撤权后隐藏/拒绝；真实 live HTTP 未联调 | **PARTIAL_FIXTURE / NOT_RUN（真实）** |

## 3. 验收矩阵

详见 `tests/acceptance-006b02-r4-06a.csv`。真实源端已做隔离 PG 测试，但 Portal↔AICourse live HTTP/JOINT-01、导师分配、staging 浏览器与安全评审仍保留 `BLOCKED_REAL_SOURCE` / `PARTIAL_FIXTURE` / `NOT_RUN`，未宣称完整验收通过。

## 4. 上线前剩余门禁

1. 在隔离环境启动完整 Next 构建的 Portal + Auth + AICourse 独立进程（`SHOWCASE_SOURCE_ENABLED=true`、Portal `AI_PORTAL_SHOWCASE_ENABLED=true` 与 `AI_PORTAL_SHOWCASE_COURSE_BASE`/service token），完成 staging 级 JOINT-01 双租户双机构测试（当前仅完成 loopback HTTP route handler 联调）；继续补齐 AICourse 其他 purpose UI、预览媒体与公开主页绑定，对作者授权/团队逐人授权 UI 做真实浏览器 E2E，并在 `d3b4bac` 后重跑 Portal↔AICourse loopback/staging HTTP 联调（含团队贡献者链路）。
2. ADR-003 批准、安全负责人评审、真实租户/机构/导师分配测试；生产 `AI_PORTAL_SHOWCASE_ENABLED` 与服务端 flag 保持关闭直到门禁通过。
3. 真实 staging 浏览器 E2E 与 360/430/768 单独视口截图、用户走查；真实 AICourse→Career provider 证据引用与任务绑定验证。
4. 确认生产部署/迁移需另行明确授权，本任务未执行 Portal 或 AICourse 生产部署/生产迁移。
