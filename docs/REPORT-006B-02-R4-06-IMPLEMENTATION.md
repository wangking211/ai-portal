# R4-06 统一个人成长中心 — 隔离实现报告

- 任务包：`AP-PORTAL-006B-02-R4-06_Personal_Growth_Center_TaskPack_V1.0.zip`
- 基线报告：`docs/REPORT-006B-02-R4-06-BASELINE.md`
- 运行模式：**隔离开发/测试（isolated_test_only_until_security_gates_pass）**
- 状态：**Portal 隔离原型提交并推送；Career 草稿未推送；未生产部署**
- 生产结论：**不改变任何真实 Gate；R4-04/R4-05 与 R4-06 生产安全门禁仍为 BLOCKED**

## 重要：上游基线更新与适配边界（2026-12-31 晚）

提交前检查远端发现 `ai-platform` 的 `main` 已前进 55 个提交，并且已存在由 CP-GROWTH 任务实现的个人成长闭环：

- 当前 Career 迁移头 `0037_career_service_commercialization`；
- 已有 `career_api/growth/*`（profile/goals/plans/revisions/actions/evidence/grants/portfolio 等）及迁移 `0020_career_personal_growth_loop` 等；
- 其读写 scope 为 `career:growth:read/write`，由 `CAREER_GROWTH_ENABLED`（默认 false）控制；
- 本文件第 1 节记录的 Career 旧基线草稿（本地新增表/`/v1/growth/profile` 等简化契约）与上游 CP-GROWTH 目录、迁移和 API 形状冲突，**未提交、未推送**，仅作为隔离草案设计留档于本地临时备份，不应覆盖上游实现。

因此本次实际提交/推送的范围是 **Portal 侧 R4-06 隔离原型**（其 `MemoryGrowthSource` 测试不依赖 Career 进程）。Portal `HttpGrowthSource` 与前端表单目前按本文第 2/3 节的简化契约编写，**尚未与上游 CP-GROWTH API 对齐**，仅在 `development/test` 显式配置时启用，生产默认 fail-closed；下一步需以 CP-GROWTH 的 profile/goals/plans/actions/evidence/grants 契约为准重写适配层和页面字段，不能直接启用本地集成。

## 已实现范围

### 1. Career Platform（`ai-platform/products/career-platform`，旧基线草稿，未提交）

- 新增领域表迁移 `0020_career_growth_center`（8 张表，均声明 `ENABLE/FORCE ROW LEVEL SECURITY` 与 tenant policy）：
  - `career_growth_profile`
  - `career_growth_goal` / `career_growth_goal_revision`
  - `career_growth_plan` / `career_growth_plan_revision`
  - `career_growth_plan_phase`
  - `career_growth_plan_milestone`（任务以校验后的 JSON 保存于里程碑，携带最小来源引用）
  - `career_growth_consent`
- 成长档案与现有 `career_talent_profile` 分离：避免把教育经历、兴趣、自评扩张到匹配/公开档案表面
- `/v1/growth` API：
  - 能力说明 `GET /capabilities`（明确 isolated、production_ready=false、AI 报告关闭）
  - 档案 `GET/PATCH /profile`（ETag + `If-Match`、版本递增、内容白名单）
  - 目标 `GET/POST/PATCH /goals`、`GET /goals/{id}/history`（Idempotency-Key、ETag、版本快照、审计、归档）
  - 计划 `GET/POST/PATCH /plans`、`GET /plans/{id}/history`
  - 计划结构：阶段、里程碑（负责人/日期/状态/复盘/证据摘要）、任务（负责人/日期/状态/来源引用）；`POST /plans/{id}/milestones`、`PATCH /plans/{id}/milestones/{milestone_id}` 使用计划级 `If-Match`
  - 来源引用仅允许 `aicourse/assessment/deeptutor/project/portfolio/manual` 的 opaque ref + 可选安全链接，不复制源系统对象原文
  - 时间线 `GET /timeline`：Career 目标/计划/里程碑 + 作品引用 + 已授权 Assessment 最小引用；AICourse/DeepTutor 返回 `not_connected`
  - 能力证据 `GET /evidence`：仅 `self_reported` / `assessment_verified` 等来源标签；不含分数、答案、聊天原文
  - 授权 `GET/POST /consents`、`DELETE /consents/{id}`；被授权人只读 `GET /v1/growth/subjects/{subject_id}/overview`，撤回后立即 404；顾问/教师角色与 scope 受约束
  - 总览 `GET /overview`：档案完整度、活跃目标/计划、最多 5 项下一步待办、最近动态、证据摘要与来源同步状态
- 安全/审计：
  - 复用 `CareerActor`、owner+tenant 过滤、`audit()` 写 `CareerAuditEvent`
  - 所有写接口防止越权/跨租户；`CareerConfig` 生产仍由既有安全层 fail closed
  - Assessment 引用继续走现有 `assessment_token_exchange` / `fetch_career_result_grants`，失败被隔离为 `temporarily_unavailable/unavailable`，不拖垮成长首页
- 测试：`tests/test_growth_api.py` **7 passed**（SQLite/ATTACH schema + PostgreSQL migration DDL 静态执行含 RLS 检查）
- 说明：运行 Career 全量套件时发现既有环境依赖不匹配（`Hs256TokenCodec.issue()` 在当前环境的 foundation-auth 不接受 `audience` 参数，导致 `test_assessment_grant_bind.py` 失败），与本轮 growth 代码无关；本轮未修改该依赖。

### 2. AI Portal BFF（`ai-platform/products/ai-portal`，未提交）

- `src/ai_portal/growth.py`
  - `HttpGrowthSource`：服务端调用 Career API，按当前会话 scope 铸造短生命周期集成 token；只允许 `development/test`，staging/production 由 `build_growth_source` 返回 fail-closed `UnavailableGrowthSource`
  - 校验 source base（https/loopback + allowlist）、超时、响应大小、状态映射；只透传允许的 ETag
  - `MemoryGrowthSource` 仅测试使用
- `src/ai_portal/portal_app.py` 新增 BFF 路由：
  - `GET /api/me/growth/overview`
  - `GET/PATCH /api/me/growth/profile`
  - `GET/POST /api/me/growth/goals`、`PATCH /goals/{id}`、`GET /goals/{id}/history`
  - `GET/POST /api/me/growth/plans`、`GET/PATCH /plans/{id}`、`GET /plans/{id}/history`
  - `POST /plans/{id}/milestones`、`PATCH /plans/{id}/milestones/{milestone_id}`
  - `GET /timeline`、`GET /evidence`、`GET/POST/DELETE /consents`
  - 写请求强制 session fresh + CSRF/Origin 校验，拒绝审计 `growth_denied`
  - Portal 不落任何成长业务表；source 不可用返回 503，拒绝返回 403，不伪造空数据
- `config.py` 增加 development/test 专用 `AI_PORTAL_CAREER_SOURCE_*` 配置；非开发环境配置即启动失败（fail closed）
- `hosts.py`：`/api/me/growth` 明确归 workspace surface，public 保持 404，admin 禁止访问成长 API
- `frontend/lib/proxy.ts`：代理白名单加入 growth GET/POST/PATCH/DELETE 并透传 `If-Match`

### 3. Portal 前端「我的成长」

- `frontend/components/WorkspaceGrowth.tsx` + `frontend/lib/growth.ts` + `frontend/app/workspace/growth/page.tsx`
- 8 个页签：成长总览 / 个人档案 / 我的目标 / 成长计划 / 成长时间线 / 能力证据 / 成长报告 / 授权与隐私
- 功能：
  - 总览：阶段、完整度、活跃目标/计划/待办、证据摘要、来源状态徽标
  - 档案：分组编辑基本信息、兴趣、目标偏好、教育/学习经历、技能自评
  - 目标：创建、状态变更、版本历史
  - 计划：创建、阶段/里程碑/任务查看、任务状态、里程碑状态、复盘与证据摘要、添加里程碑、版本历史
  - 时间线：来源筛选、来源与验证状态
  - 证据：来源/验证状态，未审核不显示为已认证
  - 报告：仅基于已加载数据的规则摘要，明确 AI 生成关闭
  - 授权：创建/撤回顾问/教师授权
- 文案与错误态：来源不可用显示错误面板；`not_connected` 明确标注未接入，不显示假 0%；错误/成功使用 `role="alert"/"status"`；无 `localStorage`/`document.cookie`/危险 HTML
- 工作台底部导航与服务页导航加入「我的成长」
- 前端 `npm run typecheck`、`npm run build` 通过；`/workspace/growth` 路由构建成功

## 测试与验证记录

| 检查 | 结果 |
|---|---|
| Career `PYTHONPATH=src pytest tests/test_growth_api.py -q` | **7 passed** |
| Portal `pytest tests/test_r406_growth.py tests/test_r405_my_services.py tests/test_r404_sso_workspace.py tests/test_r402_visual_contract.py -q` | **21 passed**（之后新增前端契约断言后 `test_r406_growth.py` 3 passed） |
| Portal 全量回归（账号部署前） | **414 passed, 5 skipped, 61 subtests passed** |
| Frontend `npm run typecheck` | 通过 |
| Frontend `npm run build` | 通过（含 `/workspace/growth`） |
| PostgreSQL RLS 真实验证 | **NOT_RUN**（未连接真实 Postgres） |
| 真实浏览器 360/390/430/1440 套件 | **NOT_RUN** |
| 真实用户/顾问/教师走查 | **NOT_RUN** |

## 验收矩阵结论

详见 `tests/acceptance-006b02-r4-06.csv`：

- 功能验收 1–10：大多为 **PARTIAL_FIXTURE**（隔离 SQLite + 测试数据；真实身份/Postgres/浏览器未验收）
- 功能验收 11（AI 报告）：**BLOCKED/NOT_RUN**（仅规则摘要）
- 功能验收 12（作品许可不可公开销售）：无销售能力，保持 **N/A**
- 安全与隐私门禁、真实来源集成、事件幂等/重放、真实浏览器 E2E：**BLOCKED / NOT_RUN**

## 上线前仍需完成

1. Career 生产 OIDC/JWKS + membership adapter、真实 PostgreSQL RLS 与非 owner 角色测试；
2. PII 字段加密/日志脱敏/保留删除/备份恢复演练与安全评审；
3. AICourse 与 DeepTutor 提供版本化、subject-bound、最小化服务间读取契约，替代当前 `not_connected`；
4. Assessment 生产 token exchange 与正式结果授权链路验收；
5. 真实浏览器 E2E、用户/顾问/教师走查、移动端无横向滚动逐页验证；
6. 事件契约（幂等、乱序、重放）如后续启用需独立实现与测试；当前未启用事件消费/生产。

## 本地运行

```powershell
# Career（SQLite 测试或本地开发）
cd ai-platform/products/career-platform/apps/api
$env:PYTHONPATH='src'; python -m pytest tests/test_growth_api.py -q

# Portal
cd ai-platform/products/ai-portal
python -m pytest tests/test_r406_growth.py -q
cd frontend
npm run typecheck
npm run build

# 本地集成（需在 .env/环境提供）
# AI_PORTAL_CAREER_SOURCE_BASE=http://127.0.0.1:8410
# AI_PORTAL_CAREER_SOURCE_JWT_SECRET=<与 Career 开发环境一致的 >=32 字符 secret>
# AI_PORTAL_CAREER_SOURCE_JWT_ISSUER=<Career 开发 issuer>
```

> 以上仅为隔离开发配置；staging/production 设置 `AI_PORTAL_CAREER_SOURCE_*` 会被安全启动检查拒绝或 fail-closed，不会自动连接生产 Career。
