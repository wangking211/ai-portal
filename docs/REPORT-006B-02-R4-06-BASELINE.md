# R4-06 基线盘点：统一个人成长中心（Phase 0）

- 任务包：`AP-PORTAL-006B-02-R4-06_Personal_Growth_Center_TaskPack_V1.0.zip`
- 任务包 SHA-256：`106AE6534DB5769C8B021906239BC6D3393EC21C23B3033F0A4DD21890AD977D`
- 盘点日期：2026-12-31
- 结论：**只能先做隔离开发/测试数据闭环（`isolated_test_only_until_security_gates_pass`）**；不得把本阶段实现宣称为生产个人成长服务，也不得导入真实用户数据。
- 本轮未执行提交、推送或生产部署；以下均为本地源码、迁移、测试与既有报告核验。

## 1. 基线版本

| 产品 | 路径 | 基线 SHA / 状态 | 工作区状态 |
|---|---|---|---|
| AI Portal | `ai-platform/products/ai-portal` | `ff7c2e4`（含生产部署记录；线上代码 `8efa62a`） | 仅未跟踪 `frontend/AGENTS.md`（不提交） |
| Career Platform | `ai-platform/products/career-platform`（属于 `ai-platform` 仓） | `a873d5f2`（portfolio references/public profile） | `ai-platform` 仅 `products/README.md` dirty（不修改） |
| Assessment | `ai-platform/products/assessment` | `be1d193` | `platform.lock.json` dirty（不修改） |
| DeepTutor Platform | `ai-platform/products/deeptutor-platform` | `c8861d3` | clean |
| AICourse | `ai-course` | 无 `.git`（Svn 遗留目录，不能作为 Git 基线） | 本轮不修改 |

> 说明：任务包要求核对最新代码/CI/部署，而不能只引用 README。上面的 SHA 和文件检查均来自当前工作区；未对生产服做新一轮探查（R4-06 未获部署授权）。

## 2. 权威数据源与可复用接口

| 领域 | 权威系统（当前事实） | 已有可复用能力 | R4-06 缺口 / 结论 |
|---|---|---|---|
| 登录身份 / 租户 | Portal Auth（OIDC authorization code + PKCE；Portal BFF 服务端会话） | `/api/me`、`/api/apps`、`/api/my-services`、会话组织切换、CSRF、`surface_allows` 多域隔离 | 可复用；新增 growth BFF 必须加入 workspace surface 前缀，并保持 public/admin 隔离 |
| 成长档案、目标、计划 | Career Platform | `CareerTalentProfile`（`skill_tags`、`target_roles`、matching consent、个人资料公开 consent）与 `GET/PUT /v1/profiles/me`；`CareerGoal` 仅存职业偏好（地点/工作方式/雇佣类型），不是成长目标；`CareerCoachingPlan/Action` 是用户自拟教练计划提案，不是带阶段/里程碑/任务/来源引用的成长计划 | **缺少**成长档案扩展、成长目标 CRUD/版本、成长计划/阶段/里程碑/任务、证据引用投影 |
| 测评执行与正式结果 | Assessment | `GET /v1/assessment/results/{id}/summary`（无分数、无答案）；`GET /v1/assessment/career-results/mine`（consent-granted + official-only + 最小投影）；`GET /v1/assessment/reports/mine`、`/assignments/mine` | Career 已有 `integrations/assessment_grants.py`、`assessment_reports.py` 与 `assessment_token_exchange.py`（仅 development/test HS256）。生产身份/JWKS 与 subject-bound client assertion 未完成，生产网关必须 fail closed；不得复制分数/答案/报告正文 |
| 课程、报名、学习记录、证书 | AICourse | 现有用户态 API：`/api/users/me/enrollments`、`/api/certificates`、`/api/skills/badges`、`/api/lessons/[id]/progress`；现有 Portal intake/lead 契约测试 | **没有**可供 Portal 服务端按 subject 读取的版本化内部成长摘要契约；也没有 `internal/portal/v1/my-services` 路由（R4-05 同样待补）。AICourse 不在本轮修改范围，因此成长时间线/课程证据标记 `not_connected`，不伪造 0% 或空数据 |
| AI 辅导与学习互动 | DeepTutor Platform | `services/growth_summary_service.py` 已有最小化成长摘要（不含私聊/原始答案）；`GET /api/v1/learning-experience/growth-summary` 与 `/learners/{learner_id}/growth-summary` | 两个接口均面向已登录用户 / 人类教师授权，**不是** 供 Portal 调用的版本化服务间 subject-bound 契约；`/api/external/*` 也没有 growth summary。本轮 `not_connected`，不复制聊天全文 |
| 作品与项目 | 现有作品/项目系统（当前 Portal `showcase` + Career portfolio 引用） | Career `career_portfolio_item` 只存来源引用、digest、授权摘要，不存文件；`/v1/portfolio` 与公开 profile consent | 可作为 P0 作品/项目证据来源之一；当前只支持 `owner_product=ai-course` 的来源验证，验证状态为 `UNVERIFIED`，不得标成已认证 |
| 订单 / 支付 / 退款 | AICourse / 现有能力 | 不在 R4-06 范围 | 不在 Portal 重做；R4-06 不做交易 |
| 运营自动化 | MindOS | 仅后续授权事件/工作流 | 本阶段不接；不得直接读个人数据库 |

## 3. Career Platform 安全与发布门禁

### 3.1 已有保护

- `CareerConfig` 按环境区分 `development/test/staging/production`；`identity_ready` 要求 issuer、audience 和 ≥32 字符 secret。
- `current_actor` 与 `/health/ready` 在 `environment == production` 时直接返回 503（`production_identity_provider_not_configured`）；开发 HS256 adapter 不可误用于生产。
- 授权采用 `CareerActor(subject_id, tenant_id, scopes, ...)`；资源查询按 `tenant_id + subject_id` 约束。`require_directory_membership` 可在启用 Directory 时校验 active membership，否则跳过（不可把它当生产保障）。
- 审计使用 `CareerAuditEvent`（tenant、actor、action、resource、request_id、metadata）与业务写入同事务；`owner_http.audit` 可复用。
- 迁移 `0001`–`0019` 对新表执行 `ENABLE/FORCE ROW LEVEL SECURITY` 并创建 tenant policy；SQLite 测试通过 ATTACH schema 运行。**未在本工作区验证真实 PostgreSQL RLS 或非 owner 角色**。
- `career_talent_profile` 更新已有 ETag/`If-Match` 乐观锁；R4-06 新写接口必须同样保护并发。

### 3.2 仍未通过的生产门禁（阻塞）

- 真实 OIDC/JWKS、issuer/audience 校验、密钥轮换/撤销、真实 membership adapter：**未实现**；生产模式 fail closed。
- PostgreSQL tenant RLS 与非 owner 应用角色真实测试、PII 字段加密、日志脱敏、保留期/删除/备份恢复演练：**无本轮证据**。
- 生产 résumé 扫描/私有存储、真实外部岗位来源、生产 DeepTutor bridge、真实技能发布：**BLOCKED**（沿用 Career 报告）。
- 限流/CORS/请求体限制已有部分 middleware，但未完成独立安全评审。
- `CareerPlatform` 整体仍为 `planned`/development MVP；`interfaces.api: true` 不等于生产发布批准。

## 4. Assessment 基线

- 权威结果接口按 `tenant_id` + `subject_id`/delegation 校验；`results/{id}/summary` 不返回分数/答案/报告正文。
- `career-results/mine` 仅返回 active grant、匹配版本、official 结果的最小投影（`assessment_result_ref`、`assessment_version`、`result_status`、`observed_at`），并声明 `scores_included: false`。
- OPI/CPI/MVPI 等正式发布和报告仍由各自 parity gate 关闭（`docs/STATUS.md` 2026-11-28：OPI 正式评分/报告未开放；AI 解读仍是标注的 pilot draft）；现有 2026-11-26 practical workflow 生产例外不适用于 R4-06 正式测评结果。
- 生产身份要求 OIDC/JWKS，staging/production 不允许 HS256 覆盖；测试证据见 `tests/test_rq06_sprintb_hs256_production_guard.py`、`test_rq07_p0a_identity_fail_closed.py`。
- 结论：R4-06 只能消费“已授权、official 且最小投影”的 Assessment 引用，不展示或缓存分数/原文；当前真实生产链路仍需身份与合约验收，保持 `blocked`。

## 5. AI Portal 基线

- 登录态：`require_session` 绑定 host、surface、sid、client_id；`/api/org/switch` 轮换 session 和 CSRF；`/api/my-services` 已有只读 BFF 模式（强 scope 校验、失败关闭、`no-store`、请求 ID、拒绝审计）。
- `hosts.py` 的 `WORKSPACE_PREFIXES` 目前覆盖 `/api/me`、`/api/apps`、`/api/my-services`、`/api/org`、`/api/csrf`、`/api/workspace`；新增 `/api/me/growth` 必须显式加入，否则多域下会 404（R4-05 已踩过该问题）。
- 前端 Next.js workspace 已有 `/workspace`、`/workspace/services`、`/workspace/works` 页面和 `WorkspaceActions`；无“我的成长”入口、无 `/workspace/growth` 页面。
- Portal 有独立 CMS/内容库与 SQLite；**不得**在 Portal 建第二份成长档案/目标/计划/证据表；所有成长数据通过 Career API 读写，Portal 只做 BFF 聚合与展示。
- `docs/REPORT-006B-01-R4-05.md` 与部署记录显示：Portal 生产已部署 `8efa62a`（文档 `ff7c2e4`），R4-05 真实交易/退款等 Gate 仍 `BLOCKED`。

## 6. AICourse / DeepTutor 基线

### AICourse（只读盘点，无 `.git`，本轮不修改）

- 现有学习/证书接口均依赖浏览器会话 Cookie（`withAuth`），返回字段包含价格、进度、证书等面向用户的完整业务视图；不是最小化服务间投影。
- 未发现 `/internal/portal/v1/*` 或 `/internal/growth/*` route；`__tests__/services/portal-intake.contract.test.ts` 只覆盖线索 intake 契约，不是成长摘要。
- 结论：R4-06 无法在不改 AICourse 的情况下取得真实课程/报名/学习/证书摘要；Portal 必须返回来源状态 `not_connected`，不得用空数组冒充 0 进度。后续需要 AICourse 提供版本化、subject-bound、只读最小接口，属于源产品工作项。

### DeepTutor（只读盘点，本轮不修改）

- `growth_summary_service` 已坚持不返回私聊/原始答案，并区分 `confirmed/preliminary/unverified`。
- 用户态 `/api/v1/learning-experience/growth-summary` 需要用户 JWT；`/learners/{id}/growth-summary` 面向人类教师授权；外部 `X-App-Id/X-App-Secret` API 无成长摘要接口。
- 结论：R4-06 标记 DeepTutor 来源 `not_connected`；需要新增受控服务间 subject-bound 投影与隐私/保留期审批后才能接入。不得复用用户 token 或共享密钥绕过边界。

## 7. 本轮可安全实施的范围（隔离测试）

| 阶段 | 可做 | 必须保持边界 |
|---|---|---|
| Phase 1 | 最小领域模型、API 契约、PC/移动设计说明与高保真原型（G01–G08） | 原型只是设计/隔离预览，不是生产上线；真实用户/顾问/教师走查仍 `NOT_RUN` |
| Phase 2 | 在 Career 内实现成长档案、成长目标、成长计划（阶段/里程碑/任务/来源引用）、版本历史、审计、ETag/If-Match、RLS 迁移与测试 | 仅开发/测试数据；不新增第二权威库；不绕过 fail-closed；真实 PostgreSQL RLS 未跑则报告 `PARTIAL_FIXTURE` |
| Phase 3 | 在 Portal 内新增 `/workspace/growth` 及只读 BFF（`/api/me/growth/overview/profile/goals/plans/timeline/evidence/consents` 等），调用 Career API；写操作经由 Portal 代理或直接调用 Career 并带 CSRF/会话校验 | Portal 不落成长业务表；来源失败隔离并显示同步状态；`aicourse=not_connected`、`deeptutor=not_connected`、`assessment=blocked`（按真实配置） |
| Phase 4 | 仅规则化、可追溯的证据展示/报告骨架；AI 生成默认关闭 | 不伪造 AI 报告、分数、认证；所有结论必须标注来源/时间/验证状态 |
| Phase 5 | 真实 E2E、安全/RLS/删除/撤权/恢复演练、生产放量 | 全部 `NOT_RUN`/`BLOCKED`，本轮不声称通过 |

## 8. 基线验证记录

| 检查 | 结果 |
|---|---|
| Portal `python -m pytest tests/test_r405_my_services.py tests/test_r404_sso_workspace.py -q` | **15 passed**（本地 test 环境） |
| Career `PYTHONPATH=src python -m pytest tests/test_api_flow.py -q` | **23 passed**（SQLite/ATTACH schema；非 PostgreSQL RLS） |
| Career 迁移静态检查 | 19 个版本；新表均带 ENABLE/FORCE RLS 与 policy（迁移 0019 额外有公开 profile 只读策略） |
| Assessment 代码/文档核对 | 静态确认 subject-bound summary 与 official-only career grant；未在本轮重跑完整 Assessment 测试（依赖/耗时，且本轮不改 Assessment） |
| AICourse / DeepTutor | 静态检索确认缺口，未运行各自测试、未修改 |

## 9. 阻塞项与风险登记

| ID | 风险/缺口 | 状态 | 处置 |
|---|---|---|---|
| R406-B01 | Career 生产身份（OIDC/JWKS、membership）未实现，生产 fail closed | BLOCKED | 本阶段只做隔离开发；不把开发 HS256 当生产 |
| R406-B02 | Career PostgreSQL RLS 未在真实 Postgres 验证 | BLOCKED（证据） | 新表同样声明 RLS；真实 RLS 测试留待环境；报告写 `PARTIAL_FIXTURE` |
| R406-B03 | PII 加密、日志脱敏、保留/删除、备份恢复未验收 | BLOCKED | 最小字段采集、不存不必要 PII；上线前安全评审 |
| R406-B04 | AICourse 无服务间成长摘要接口 | BLOCKED | Portal 显示 `not_connected`，不造数据 |
| R406-B05 | DeepTutor 成长摘要无服务间 subject-bound 接口 | BLOCKED | 同上；需新契约与隐私审批 |
| R406-B06 | Assessment 生产 token exchange/身份未通过，正式结果范围有限 | BLOCKED | 仅展示授权引用状态；不展示分数/答案 |
| R406-B07 | 真实顾问/教师走查、浏览器 E2E、真实数据试点未做 | NOT_RUN | 仅在隔离测试数据下实现；不宣称验收通过 |
| R406-B08 | 产品范围仍为 P0 隔离能力，不含价格/订单/完整 ATS/AI 自动改写 | 边界 | 保持最小实现；不扩张交易/招聘系统 |

## 10. 退出条件核对

- [x] 明确各系统权威数据源、调用方式与生产门禁状态（本文件）。
- [x] 明确 Career 现有模型不能直接承载成长计划/目标/里程碑/证据，必须最少新增。
- [x] 明确 AICourse/DeepTutor/Assessment 不可直接真实聚合的阻塞项。
- [ ] 真实用户/顾问/教师原型走查（未执行，Phase 1 保持未完全退出）。
- [ ] 真实 staging/安全门禁（保持 BLOCKED）。

## 11. 后续基线更新（提交前复核，2026-12-31 晚）

- 远端 `ai-platform/main` 已前进 55 个提交，Career 已有 CP-GROWTH 个人成长闭环实现：迁移头 `0037_career_service_commercialization`、`career_api/growth/*` 和 `0020_career_personal_growth_loop` 等。
- 本基线第 3 节“缺少成长档案/目标/计划”结论仅对当时的旧基线 `a873d5f2` 成立；对最新远端 main 已不成立。R4-06 后续应改为基于 CP-GROWTH 的 `/v1/growth/*` 契约（scope `career:growth:read/write`，默认受 `CAREER_GROWTH_ENABLED=false` 控制）做 Portal 聚合，不应推送旧基线草稿覆盖上游实现。
- 详见 `docs/REPORT-006B-02-R4-06-IMPLEMENTATION.md` 的“上游基线更新与适配边界”。
