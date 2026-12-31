# OWNER_MATRIX — AP-PORTAL-006B-01-R4-04 T00 基线/权威确认

- 核查日期：2026-12-31
- 任务包：`AP-PORTAL-006B-01-R4-04_Unified_SSO_Workspace_and_Entitlements_TaskPack_V1.0.zip`
- 核查方式：只读检查实际工作区、git 状态、关键源码与测试；未改 `ai-course`、`deeptutor-platform`、`ai-platform` 根目录，未改生产环境。

## 1. 实际仓库/工作区基线

| 工作区 | 路径 | Git / HEAD / 分支 / dirty | 与任务包 AUDIT 的差异 |
|---|---|---|---|
| ai-portal（R4-04 本次改动仓） | `E:\workSpace\AIProjectV2\ai-platform\products\ai-portal` | 独立嵌套 git 仓；baseline `9032eb31fe4a1abe05daef019cb576b02efe2bea`，`main`；本次改动前仅未跟踪 `frontend/AGENTS.md` | 与 pack AUDIT 的 Portal HEAD `9032eb3` 一致 |
| ai-platform 根 | `E:\workSpace\AIProjectV2\ai-platform` | `main`，HEAD `a873d5f28f7e907f98f2ca8de56f6551d332ad5f`；dirty：`M products/README.md`（用户既有修改，本次保持不动） | pack AUDIT 记录 `ff0845f...`；本地已有更新提交，未回退/覆盖 |
| ai-course | `E:\workSpace\AIProjectV2\ai-course` | **不是 git 仓库**（无 `.git`）；无法核对 pack AUDIT 的 `d383e9c...`；本地为实际 Next.js + Prisma monorepo，含既有 SSO 代码与工作树文件 | 未能验证 pack 声称 SHA；本次未修改 |
| deeptutor-platform | `E:\workSpace\AIProjectV2\ai-platform\products\deeptutor-platform` | 独立嵌套 git 仓；`main`，HEAD `c8861d3a2b26d95d25456e6a04487d5f66511a48`；clean | 与 pack AUDIT 一致 |
| mind-os / career-platform / assessment / reading-intelligence | 同上目录树中可见其他产品仓，但不在首批 T03/T04 接入范围 | 本次未修改 | 后续 T06 单独准入 |

R4-03 完成情况：在可获得的工作区中未找到 R4-03 的独立实现报告/合并证据；本报告不假定 R4-03 已完成，也不把 R4-03 招生/督学流程当作已验证前提。

## 2. 能力/权威/复用矩阵

| 能力 | 现有入口/权威 | 是否复用 | 缺口/未改原因 |
|---|---|---|---|
| 中央登录、OIDC issuer、PKCE、JWKS、token/userinfo/revoke/logout | `products/ai-portal/src/ai_portal/auth_app.py`（Authlib authorization code + S256、nonce、RS256 JWKS、会话表、内部目录） | 复用，不新建 IdP | 已由既有 OIDC live/negative 测试覆盖；本次未改协议实现 |
| Portal BFF 会话/回调/CSRF/host/surface | `portal_app.py` + `portal_store.py`（`portal_sessions` 现有表，无新迁移） | 复用并补强安全检查 | 旧 `org/switch` 只更新 organization_id；本次改为 fresh 成员校验 + 原子 rotation（旧 session/CSRF 失效），未新增列/表 |
| Portal 目录/身份读取 | `directory.py` → Auth `/internal/directory/users/{subject}`（用户/组织/角色/全局 entitlements/activeSids） | 复用 | 仍为 Portal 现有目录；支持现有 `organizations` JSON 内可选的 scoped `entitlements`/`revokedEntitlements`/active 状态（无 schema 变更），缺省保持旧全局 entitlements 兼容；显式撤销优先，畸形/停用 fail-closed |
| Portal `GET /api/me`、`POST /api/org/switch`、`GET /api/apps`、`POST /api/apps/{id}/launch` | `portal_app.py` | 复用并扩展 | 新增共享策略 `sso_policy.py`、fresh launch 校验、discovery/状态/原因、recent 过滤、拒绝审计；旧 `apps` 数组兼容保留 |
| 产品注册/展示/启动 URL | `catalog.py` + `data/registry-snapshot.json`（签名/摘要/有效期/来源 commit/allowlist） | 复用 | 新增更严格 launch URL 检查（userinfo/fragment/反斜杠/`%`/点段/非授权 origin）；未让 CMS 写 registry |
| 工作台 UI | `frontend/app/workspace/page.tsx`、`WorkspaceActions.tsx`、`frontend/app/workspace/works/page.tsx`、`lib/api.ts` | 复用并增强 | 本次新增产品状态/原因/申请提示、pending/错误/离线文案、组织切换失败保持当前组织、4 类产品分组；未新建工程 |
| 共享服务认证（非浏览器登录） | `platform/packages/foundation-auth`（HS256、PBKDF2、service token、RevocationStore port） | 仅作为未来跨产品服务边复用 | 不是用户 OIDC issuer/浏览器会话；Portal 用户 SSO 仍由 Portal Auth 负责；未引入新总线 |
| 平台组织目录 | `platform/packages/foundation-directory`（tenant/company/department/person/membership，明确“不是第二 identity issuer”，OIDC sync 尚未做） | 暂不迁移/不双写 | 与 Portal Auth 当前 `users.organizations` 存在两个组织/成员信息来源风险；按任务包要求先停止迁移和大规模联调，需 owner 决策/兼容 ADR 后再接入；本次不改 foundation-directory |
| AICourse RP | `ai-course/apps/pc/src/services/sso.service.ts`、`api/auth/sso/{start,callback,status,logout,bind}`、`UserIdentity`（`@@unique([tenantId,provider,subject])`）、`TenantSettings.ssoConfig`（issuer/clientId/clientSecret/redirectUri/claimMapping） | 既有通用 OIDC service 可评估复用，但本次未改 | 工作区无 `.git` 无法核对基线/提交；无 Portal 专用 client/tenant 配置与 staging 部署；`autoLinkByEmail` 默认 false，已有账号需本地登录 + 邮箱相等绑定（不是强双控制证明）；未验证 OrganizationUser/Enrollment 权益与撤课即时拒绝；未接中央 sid 撤销/back-channel |
| DeepTutor RP | `products/deeptutor-platform/backend/services/identity_mapping_service.py`（shadow upstream account + Fernet 凭据 + handoff） | 不满足 OIDC RP 复用要求，未改 | 当前代码是平台侧影子上游账号映射，不是 OIDC client/callback/host-only session；无真实 Portal issuer/client 配置、移动/PC 独立 callback、Safari/Chromium 顶层重定向证据；T04 需独立实现/评审，本轮保持 BLOCKED |
| 中央 sid 撤销/全局退出 | Auth `/oauth/logout`（account/session scope）、Auth `auth_sessions`、Portal `require_session` activeSids 检查、本地测试 RP 的 userinfo 检查 | 复用已有机制 | 真实 AICourse/DeepTutor RP 未接入撤销 handler；无真实 staging 三方联合验收；未新建第二事件总线 |

## 3. 关键结论

1. **单一浏览器身份 issuer 保持 Portal Auth**：未创建第二 IdP，未搬迁用户表，未新增密码库；不把 registry entitlement 变成产品管理员权限。
2. **存在两个组织/成员来源候选**：Portal Auth 现有 `/internal/directory`（及 users.organizations JSON）与 `ai-platform/foundation-directory`。T00 按任务包停止大规模迁移；本轮只增强 Portal 现有目录适配层的 scoped 校验，未双写、未改 foundation-directory，需 owner 形成权威/兼容 ADR 后再迁移。
3. **AICourse 有既有 SSO 基础但不是 R4-04 已验收真实 RP**：不能将本地文件存在当作真实 staging 通过；且本地工作区无 git，无法提交可回滚 PR 到该仓。
4. **DeepTutor 当前不是 OIDC RP**：必须独立实现真实 RP、注册精确 callback、真实会话撤销与 staging 联调；本轮不伪造。
5. **任何本轮 Portal fixture 结果不填入真实 S01–S20 的 PASS**；真实 staging/真实 RP 计划保持 `BLOCKED` / `NOT_RUN`。

## 4. 后续收口（ADR-007）

- 运行时访问决策已收口到 `src/ai_portal/workspace_access.py`，列表/discovery/launch 共用 `sso_policy.decide` 结果；启动前仍为 fresh session + 当前组织 scoped entitlement。
- Registry `portal-registry-v1` 增加可选 `allowedPaths`（精确 path/query allowlist）与 `category`；非 dev/test 启动额外执行 `exact_launch`；运营 CMS 仍不能写 registry。
- 申请入口改为 `AI_PORTAL_REQUEST_ACCESS_URL` 配置；前端只接受受控 http(s)/同源相对 path。
- Origin/CSRF/fresh 校验统一到 `verify_write_request`；审计带 `trace_id`/`decisionVersion`/`organizationId` 且不落 secret；删除遗留 `switch_organization`，session 插入复用同一 helper。
- 工作台前端区分 401/403/503/网络错误、并行加载、registry 分类、受控组织选择、超时与退出失败提示；服务端模板同步 `discovery` 状态。
- 权威统一（Portal Auth 目录 vs foundation-directory）、真实 AICourse/DeepTutor RP、真实撤销/事件/ staging S01–S20 仍保持前述 P0 `BLOCKED`，本轮未用 fixture 替代。
