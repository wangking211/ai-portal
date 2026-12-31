# ADR-007 · R4-04 Portal 工作台访问与权益契约收口

- 状态：已实施（Portal 侧增量；不改变真实 T03/T04/T05 Gate）
- 日期：2026-12-31

## 背景

R4-04 Portal 首轮增量已通过本地回归与同 SHA CI，但代码审阅发现以下可收口问题：

1. `sso_policy.decide` / `exact_launch` 只在测试/参考路径使用，运行时仍由 `effective_entitlements` + `classify_product` 组合判断，存在策略漂移风险。
2. 注册表只校验 origin 和路径基本安全性，缺少登记级 path/query allowlist；`allowedPaths` 与产品分类元数据未进入 registry 契约。
3. `/api/org/switch`、`/api/apps/{id}/launch`、`/auth/logout` 重复实现 Origin/CSRF 校验，审计缺少 request id 与 decision version 元数据。
4. `requestAccessUrl` 硬编码为 `portal_public_base + /contact`，不能按环境配置已批准申请入口。
5. 前端把 403/503 当作登录失效或空列表，且分类硬编码；组织切换/退出缺少超时/失败后可重试语义。
6. `DirectoryClient` 每次查询新建 HTTP 连接；旧 `switch_organization` 遗留方法存在绕过 rotation 的误用风险。

## 决策

### 1. 单一运行时访问决策服务

新增 `src/ai_portal/workspace_access.py` 作为 `sso_policy.decide` 的 Portal 运行时消费者：

- `Scope(issuer, sub, tenant, org)` 只由服务端 session 与服务端目录派生。
- `resolve_access_context` 解析成员状态、scoped entitlements、sid 状态。
- `build_workspace_access` 为每个已登记产品构造 grant 并调用 `decide`；列表、discovery、launch 共用同一状态/原因结果。
- `authorize_launch` 在 fresh session 下重新执行同一决策，返回 401/403/503 与不可启动状态；`launchUrl`/`oidcClientId` 在非 allowed 状态强制清空。
- 保持 `effective_entitlements` 的“显式撤销优先于授权、无组织级字段回退旧全局字段”兼容语义。

决策版本常量为 `r4-04-v2`，写入响应与审计。

### 2. Registry path allowlist 与元数据

- `portal-registry-v1` 产品新增可选字段：
  - `allowedPaths`: 非空、唯一的精确 `path` 或 `path?query` allowlist；必须 `"/"` 开头，拒绝控制字符、反斜杠、`%`、`#`、协议相对、`//`、点段。
  - `category`: 可选非空分类字符串（≤80 字符）。
- 有 `launchUrl` 且声明 `allowedPaths` 时，`verify_snapshot` 校验 URL 的精确 path/query 在 allowlist 内；运行时 `launch_allowed` 使用 `safe_launch_url(..., allowed_paths=...)`；非 dev/test 额外调用 `exact_launch` 做 HTTPS/443/精确 URL 校验。
- 兼容旧快照：未声明 `allowedPaths` 时，运行时仅允许该快照已登记 `launchUrl` 自身精确 path（不扩展为任意子路径）。
- 运营 CMS 仍不写 registry。`allowedOrigin`/`allowedPaths` 仅来自受信任 registry 快照。
- 本地 fixture 显式带 `allowedPaths` 与 `category`，不再仅靠运行时从 launchUrl 推导 allowlist。

### 3. 申请入口配置化

- 新增环境变量 `AI_PORTAL_REQUEST_ACCESS_URL`（默认 `${AI_PORTAL_PUBLIC_BASE}/contact`）。
- 启动校验拒绝控制字符、非 http(s) 绝对 URL、协议相对地址；staging/production 拒绝 `http://`。
- `/api/me`、`/api/apps` 与 `/workspace` 使用同一配置；前端只接受受控 http(s) 或同源相对 path，拒绝 `//` 与 userinfo。

### 4. 统一写请求安全与审计元数据

- 新增 `verify_write_request` 供 `/api/org/switch`、`/api/apps/{id}/launch`、`/auth/logout` 共用：Origin（存在时严格匹配）+ CSRF（header 或 form 字段）。
- 中间件生成/接受受限格式的 `X-Request-Id` 并回写响应头。
- 授权拒绝审计 detail 使用脱敏 JSON：`reason`、`decisionVersion`、`organizationId`；`trace_id` 取 request id；不写 token/cookie/学生资料。
- 成功 `org_switch`/`launch` 审计同样带 `trace_id` 与 decision version。
- `PortalStore` 合并 session 插入逻辑，删除未使用且有绕过 rotation 风险的 `switch_organization`。

### 5. 前端状态与可访问性

- `frontend/lib/api.ts` 新增结果型 `fetchMeResult` / `fetchAppsResult`，区分 401/403/503/网络错误（6 秒超时），旧 `fetchMe`/`fetchApps` 保留兼容。
- 工作台并行请求 `/api/me` 与 `/api/apps`；403 显示无权限/成员失效，503/网络显示服务不可用并可重试，不把故障误显示为空列表。
- 产品卡片分类优先使用 registry `category`，保留旧产品映射回退。
- `WorkspaceActions` 使用受控组织选择、请求超时/中文错误映射、离线文案；切换失败恢复当前组织；退出在页面未跳转时显示可重试失败提示。
- 服务端模板 `workspace.html` 与 Next 页面共用 `discovery`/状态/原因/申请入口语义，停用组织不可选。

### 6. 目录客户端

- `DirectoryClient` 复用 `httpx.Client` 连接池（关闭方法保留），保持单次 lookup 3 秒/health 2 秒超时与现有缓存策略；不新增表/迁移/总线。

## 未包含/仍需后续

- **Portal Auth 目录 vs foundation-directory 权威统一**：本 ADR 不选边、不双写；仍需 owner 架构 ADR。
- **T03 AICourse / T04 DeepTutor 真实 RP**：仍需真实仓、client/tenant 配置、真实资源权限与撤销联调，当前 BLOCKED。
- **T05 中央 sid 撤销/back-channel/事件逆序重放/真实 staging S01–S20**：当前 BLOCKED，不能用 Portal fixture 或本地 CI 替代。
- **R4-04 独立真实浏览器失败注入套件**：本轮增加代码与静态/服务端契约测试；真实浏览器 360/390/430/1440 与离线/503/切换失败交互仍需后续 suite 与真实环境证据。
- **生产部署/发布**：未执行，仍为 NO_GO；后续发布审批与 feature flag/registry 版本控制另行处理。

## 回滚

本次改动无新增 SQL migration/表/内容激活；可回滚 Portal 提交恢复原策略/UI（旧已轮换 session 与已撤销权益不得恢复）。实现代码与测试保持前后端向后兼容字段。
