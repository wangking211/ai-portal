# B02B2A 真实上游源码盘点（只读，2026-12-30）

范围：按 `AP-PORTAL-006B-01-R3A-B02B2A` 的 `docs/CROSS_REPO.md` 要求检查本地可访问的 AICourse 与 Career Platform 源码；未访问网络、未使用凭据、未修改任何上游仓库、未复制真实用户数据或 PII。

## 本地可访问源码

### AICourse
- 本地路径：`E:\workSpace\AIProjectV2\ai-course`。
- 该目录没有 `.git`（存在 `.svn`），无法核对任务包所述 GitHub 基线 `79fbaf8ea58408494ecd22db27c1c32be13d2a14`。
- 只读检索命令（排除 `node_modules` / `.svn` / `.git` / `*.tsbuildinfo` / lockfile / 大型数据文件）：
  `rg -n -i -e 'innovation/v1|publishable-projection|public-profile|grant_version|internal/innovation' .`
  结果：无匹配（exit 1）。未找到 `/internal/innovation/v1/publishable-projection`、`/internal/innovation/v1/eligible` 或对应授权/审核模型实现。
- 结论：AICourse 供应端 handler 在本机不可核实/不可访问；不能声称已实现或已联调，真实源联调保持 `BLOCKED_REAL_SOURCE`。

### Career Platform
- 本地路径：`E:\workSpace\AIProjectV2\ai-platform\products\career-platform`，属于 `ai-platform` 本地工作树（HEAD `a873d5f28f7e907f98f2ca8de56f6551d332ad5f`）；该本地 HEAD 与任务包记录的 GitHub 基线 `ed840d7ca754b58eb1e556529f00fe198b731ebe` 不同，以下仅记录本地已读源码事实。
- 只读检索：`rg -n --hidden --glob '!node_modules/**' --glob '!.git/**' ... -e 'publishable-projection|public-profile|innovation/v1' .`
- 证据文件（sha256 前 16 位）：
  - `apps/api/src/career_api/portfolio_routes.py` `19f13df292e5ac30`
  - `apps/api/src/career_api/innovation_source.py` `e32d5138d1ca9815`
  - `apps/api/src/career_api/main.py` `25edd400cc080b93`
  - `apps/api/tests/test_portfolio_public_profile.py` `7d46f390ea9ffba8`

#### 实际 handler 与调用链
- `apps/api/src/career_api/portfolio_routes.py:453`：`GET /internal/innovation/v1/public-profile`（`@internal_router.get(...)`）。
- `apps/api/src/career_api/main.py:239`：`app.include_router(innovation_internal_router)`。
- `_require_service`（同文件 440-450）：要求 `app.state.innovation_service_token` 长度 >= 16；`X-Portal-Audience` 必须为 `career-platform`；`Authorization: Bearer` 与进程内静态 token 用 `hmac.compare_digest` 比较；无 JWT issuer/audience/expiry 或按租户/组织签发的服务身份。
- 查询与授权：按 `CareerTalentProfile.public_profile_slug == slug` 查找；要求 `_public_consent_active`（consent version `career.public-profile/v1`、已同意时间、slug、display_name）；设置租户上下文后查询该 profile 同租户同 subject 且 `public_selected` 的 `CareerPortfolioItem`；逐项调用 `_recheck_item(..., purpose="public_showcase")`，其内部通过 `HttpWorkSource.resolve` 访问 AICourse `/internal/innovation/v1/publishable-projection` 并 `assert_portfolio_grant`；仅 `source_status == "AVAILABLE"` 的项进入 `public_works`。
- 实际响应字段：`slug`（回显）、`display_name`、`headline`、`work_slugs: []`、`works: [{title, summary, category, role}]`（`_item_json(public=True)`），不包含 `listing_slug`/`slug`/subject/tenant/org/授权引用或版本身份。

#### 与 Portal 严格契约的差距（保持真实试点 blocked）
- Portal 仅要求 Career profile 回显 `slug`，该 handler 已返回 `slug`；Portal 侧严格校验已实现并有 fixture 测试。
- Career `works` 没有 `listing_slug`/`slug` 绑定字段，`work_slugs` 为空；Portal 公开 profile 路由无法将这些条目绑定到 Portal `showcase_listings`，真实 profile 展示仍会被 fail-closed 隐藏。
- Career 服务认证缺少可验证的 issuer/audience/expiry/租户范围凭证/组织与 subject 权威绑定；仅有静态 bearer token 与调用方自报的 `X-Portal-Audience` header，不能证明满足 `CROSS_REPO.md` 的授权模型。
- Career 自身 `innovation_source.py` 的 `HttpWorkSource` 使用 `bool(payload.get(...))`、缺少 `grant_version`/`review_kind`/`team_consents_complete` 与响应身份回显校验，和 Portal 的严格 projection 合同不一致；若后续接入，需要协调上游最小修补（本轮未修改上游）。
- 结论：Career profile handler 存在且 slug 回显可核实，但组织/主体权威与 Portal listing 绑定不足；真实 Career/AICourse 联调（A10）保持 `BLOCKED_REAL_SOURCE`，未伪造真实联调成功。

## 隔离环境真实请求
- 未执行真实上游 HTTP 联调（本机无 AICourse handler、无已配置服务凭据，且禁止用伪造成功冒充真实源）。
- 本轮仅使用合成 fixture 的 `MemoryShowcaseSource` 与 mocked `_get`/httpx 单测验证 Portal 严格解析、拒绝与门槛；不代表真实上游在线或兼容。

## B02B2B2A 补充盘点（2026-12-30，只读）

- 在本地 `ai-platform` 工作树只读检索 `outbox|inbox|event_bus|service_identity|service_token|hmac.compare_digest`（排除 node_modules/.git/构建目录，限制文档/源码层级）：
  - `docs/architecture/audit/AP-AUDIT-2026-12_EXECUTION_REPORT.md`：现有审计记录明确“No shared durable event bus, webhook runtime, audit writer or metering service was found”。
  - `docs/architecture/ECOSYSTEM_CURRENT_STATE.md` / `docs/architecture/IDENTITY_KNOWLEDGE_CONTRACT.md`：`platform/packages/foundation-auth/` 提供 JWT/password/revocation/scoped service-token primitives，但服务身份注册、issuer/audience/key-rotation 与跨产品事件接入仍需真实所有者契约审批。
  - 各产品 outbox（Portal `lead_outbox`、Reading book outbox 等）均为产品业务专用，不是可复用的通用事件 inbox；Portal B02B2B1 的 `showcase_revocation_receipts` 是 exact-scope 技术收据表，不是通用事件总线。
- 结论：B02B2B2A 的 `INGRESS_V1` HMAC 仅作为隔离 test adapter 的可执行 fixture 协议，不代表 AICourse 已实现该签名协议或 ai-platform 已有生产 ingress；真实服务身份/事件框架接入需安全评审、真实 provider 契约与双站隔离真实源验证，当前保持 `BLOCKED_REAL_SOURCE`。
- 未修改任何上游仓库或部署配置，未使用真实凭据/真实个人信息。

## B02B2B2B 补充盘点（2026-12-30，只读）

- **ai-course 本地目录**：`E:\workSpace\AIProjectV2\ai-course` 仍无 `.git`，无法核对任务包记录的 GitHub 基线 `9c7dd2d5e673077e117499367d17341a480f9888`。只读确认 `prisma/schema.prisma` 存在 `BackgroundJob`、`HomeworkSubmission`、`ResearchProject`、`VideoWork`、`KocConsent`、`KocOutbox` 模型；`rg` 仍未找到 `/internal/innovation/v1/publishable-projection` 或真实作品 publication grant 写入/撤回 handler。KOC consent 仅是 KOC 场景，不得推定为作品公开展示授权；真实作品授权模型/资格/组织归属/BackgroundJob 同事务 enqueue 与实际 worker API 未核实，G01–G03 保持 `BLOCKED_REAL_SOURCE`/`BLOCKED`。
- **ai-platform Foundation Auth 本地源码**：`platform/packages/foundation-auth/src/ai_platform_foundation_auth/service_tokens.py` + `platform/foundation/src/ai_platform_foundation` 本地可用；`issue_service_token`/`verify_service_token` 实现 issuer/audience/service_id/purpose/capability/tenant_id/workspace_id/resource_type/resource_id/subject_id/consent_ref、TTL<=300（本候选收紧 120s）、HS256、可选 RevocationChecker；本地 `ai-platform` 工作树 HEAD `a873d5f28f7e907f98f2ca8de56f6551d332ad5f` 与任务包记录基线 `3a41b8a26deefe61942e4c23bf860a52b55e3005` 不同。仅使用本地源码通过 PYTHONPATH 运行隔离候选测试，未配置真实 secret store/服务注册/Node 签发/生产 Redis 撤销表；Portal `requirements.lock` 不包含该包，CI 无此依赖时 Foundation 令牌测试跳过并保持 fail-closed。
- **共享事件设施**：前节盘点确认 ai-platform 无共享 durable event bus/webhook runtime；Portal 023 收据表与 `apply_verified_event` 为 exact-scope 技术 inbox，未另建全局消息系统。
- **组织/workspace 归属缺口**：现有 v1 事件字段只有 `tenant_id`（无 workspace/organization 字段），023 收据与撤回匹配按 `(source_product, tenant_id, work_id, revision_id, grant_ref, grant_version)`；Foundation token 的 `workspace_id` 仅用于验证服务凭据，不等于作品 grant 的组织归属证明。若同租户不同组织可引用同一 work/revision/grant ID，v1 匹配可能跨组织撤回；真实接入前必须由源权威映射精确归属或评审最小 v2 迁移（保留 v1 兼容），当前不注册生产路由，相关验收保持 BLOCKED/PARTIAL，不用 wildcard 代替核实。
- 未修改任何上游仓库/部署配置/真实凭据/真实个人信息。
