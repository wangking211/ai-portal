# REPORT-006B-01-R3A-B02B2A — Strict Source Authority & Live Integration Gates

- 日期：2026-12-30
- 基线：`40c989b331a83e6575538b417fcb303d8478ca56`（代码基线 `1ef4d9029b04cb5e23d61ae0b3545bc83b681be6`，`origin/main`）
- 任务包：`AP-PORTAL-006B-01-R3A-B02B2A_Strict_Source_Authority_and_Live_Integration_Gates_Patch_V1.0.zip`
- 环境：本地 Windows / Python 3.12 / 隔离 SQLite 合成 fixture、FastAPI TestClient、MemoryShowcaseSource 与 mocked HTTP `_get`；无真实网络、真实凭据、真实 PII、生产或迁移 cutover 操作。
- 边界：生产仍 `NO_GO`；真实源联调仍 `BLOCKED_REAL_SOURCE`；B02B2B（跨站撤回事件、最小化 tombstone、监护/团队权利、重授权）未实施；R4-PREP 仍为未批准规划清单。

## 任务包核对与实施

- 任务包 8 个文件 `SHA256SUMS` 本地逐项校验 `ALL_OK`；`git apply --check` 与 `git apply` 在 `40c989b` 成功（无冲突），保留 B02B1 的 022 迁移、审计事务、三触发器与 preview 媒体保护。
- 本轮零 DDL、零新迁移、零新业务表：仍为 22 条 portal migration（最后 `022_portal.sql`）、39 张表、12 个 `r3a_%` 触发器。
- 无 upstream 仓库改动；真实上游盘点见 `evidence/SOURCE_INVENTORY.md`。

### 代码变更

1. **严格来源投影解析（`showcase_source.py`）**
   - 新增 `_required_ref`、`_strict_flag`、`_grant_version`：`owner_product` / `work_id` / `revision_id` 必须响应回显且与请求精确相同；`tenant_ref`、`grant_ref`、`grant_state`、`review_kind`、`grant_purpose`、`digest` 必须为非空、无首尾空白/控制字符、长度受限的字符串；缺失或类型错误拒绝，不再用请求参数或默认值补齐。
   - 四个授权字段 `adult` / `minor` / `age_verified` / `team_consents_complete` 仅接受真实 JSON `bool`；`grant_version` 仅接受 1..2^63-1 的 `int`（拒绝 bool、字符串、浮点、0、负数、None、越界）。
   - `assert_showcase_grant` 改为 `grant_version` 与 pinned 严格相等（过期、新版本均拒绝，新授权不能自动恢复历史 listing）；同时校验 owner/work/revision 身份、非空 tenant_ref、严格 bool 标志、teacher_review、成人/年龄验证/全员授权、granted 与 public_showcase。
   - `MemoryShowcaseSource.list_eligible` 与 `HttpShowcaseSource.list_eligible` 复用 `assert_showcase_grant`，只返回当前 subject+tenant 且 granted/teacher_review/成年/全员同意的投影。
   - `HttpShowcaseSource.resolve_publishable` 在解析后再次核对返回 purpose 必须是请求 purpose；`get_public_profile` 要求响应 `slug` 与请求精确回显，不再接受错 slug/缺失/空白/非字符串。
   - `projection_from_payload` 拒绝非 dict payload；`HttpShowcaseSource.list_eligible` 额外收紧：条目必须为 dict 且 owner_product/work_id/revision_id 类型严格，坏条目/坏投影 fail closed 为 `SourceUnavailable`；`next_cursor` 必须为 None/"" 或字符串，检测重复 cursor 循环，保持最多 4 页/每页 50 的 cursor 预算。

2. **公开与创建路径统一严格租户/身份检查**
   - `showcase_routes.public_showcase_projection`：`projection.tenant_ref` 必须精确等于 listing `tenant_id`（不再用 truthy 跳过空值），并校验 owner/work/revision 与当前行一致及当前行 state/edit_version 未变化。
   - `showcase_routes.create_workspace_listing`：解析后校验返回 owner/work/revision 与请求一致、tenant_ref 精确等于当前用户 tenant（不再为缺失 tenant_ref 放行）。
   - `unified_activation.verify_showcase_refs`：校验投影 tenant_ref 等于快照 scope tenant，且 owner/work/revision 等于 ledger trustedSource。
   - `portal_app.sitemap` 改用 `public_showcase_projection`（allowlist + 统一源授权 + 当前 listing 身份/版本/状态），移除独立宽松上限判断；SEO 与公开 works/详情/机构/个人档案/预览媒体现在共用同一授权函数。
   - `showcase_routes.guard_showcase_preview_media` 隐藏/拒绝时 404 明确 `Cache-Control: no-store`。
   - `shadow_migration._build_showcase_entries` 与 `shadow_parity.compare_shadow_showcase` 校验投影身份与 tenant 精确一致；grant_version 不匹配映射为 `grant_stale`。

## B02B2A 验收结果

| 编号 | 状态 | 说明 |
|---|---|---|
| A01 | PASS_FIXTURE | 22 migrations / 39 tables / 12 triggers 未变，patch apply/compileall/定向套件/wheel smoke 通过；完整同 SHA CI 见 A11 |
| A02 | PASS_FIXTURE | 四个授权字段严格 JSON bool，61 subtests 非法类型/缺失全部拒绝 |
| A03 | PASS_FIXTURE | owner/work/revision 回显与 tenant_ref 必填，公开与创建路径精确对应，坏 tenant/owner 全部隐藏或 403 |
| A04 | PASS_FIXTURE | grant_version 严格正整数且与 pinned 相等；源版本升高/降低均隐藏，恢复 pinned 才可见（不自动复活） |
| A05 | PASS_FIXTURE | granted/public_showcase/teacher_review/adult/age/team 全部满足才有效；撤权/未知/未成年拒绝 |
| A06 | PARTIAL_FIXTURE | Portal 侧请求携带 issuer/sub/tenant/org/limit，严格过滤与 cursor 超时/循环/4 页预算已测；真实上游 issuer+sub+organization 过滤无法核实（A10 BLOCKED_REAL_SOURCE） |
| A07 | PARTIAL_FIXTURE | Career profile slug 回显严格校验通过；本地 Career handler 确实回显 slug，但 works 缺 listing_slug/slug 绑定、服务身份无 issuer/exp/租户组织范围，真实 profile 试点保持 BLOCKED_REAL_SOURCE |
| A08 | PASS_FIXTURE | 公开列表/详情/机构/个人档案/预览媒体/sitemap SEO 统一走严格源授权；私有媒体与 typed overlay 旁路仍属 B02C |
| A09 | PASS_FIXTURE | 既有 HTTP 超时/重定向/401/403/404/410/409/429/5xx/大小错误测试通过；新坏合同 fail closed 与媒体 404/503 no-store 覆盖；源故障不变成授权通过 |
| A10 | BLOCKED_REAL_SOURCE | 本机 AICourse 无 .git 且无 innovation handler；Career handler 找到但不满足组织/主体权威与 Portal 绑定；未做真实两上游隔离请求，未伪造成功 |
| A11 | PASS_CI | GitHub Actions run #48（`52719683425`，head `d1f94ad`）python/frontend/browser/tls/staging 五 job 全部 success；python job 执行全量 pytest + atomic + wheel smoke；browser job 仅既有 003/005R3/005R5A，**无 B02B2A 专项浏览器**；R3A 48 项未将未跑项改 PASS |
| A12 | PASS_FIXTURE | B02B1 安全撤回/审计原子性/终态触发器与相关回归保持通过；B02B2B 未实施；生产 NO_GO |

矩阵文件：`tests/acceptance-006b01-r3a-b02b2a.csv`（12 行）。

## 真实上游源码盘点（摘要）

完整只读证据见 `evidence/SOURCE_INVENTORY.md`。

- **AICourse**：本地 `E:\workSpace\AIProjectV2\ai-course` 无 `.git`（有 `.svn`），无法核对任务包记录的 GitHub 基线；排除 `node_modules` 等后检索 `innovation/v1|publishable-projection|public-profile|grant_version|internal/innovation` 无匹配，未找到供应端 handler 或授权模型。真实源联调不可核实，标 `BLOCKED_REAL_SOURCE`。
- **Career Platform**：本地 `ai-platform` 工作树 HEAD `a873d5f28f7e907f98f2ca8de56f6551d332ad5f`（与任务包记录基线 `ed840d7...` 不同）中找到实际 `GET /internal/innovation/v1/public-profile`（`portfolio_routes.py:453`，由 `main.py:239` 挂载）：
  - 认证 `_require_service`：静态 `innovation_service_token`（长度 >=16）+ 调用方自报 `X-Portal-Audience: career-platform` header + Bearer 常量时间比较；无 JWT issuer/audience/exp/租户组织作用域。
  - 查询：按 slug 查 `CareerTalentProfile` 并要求 public profile consent 版本 `career.public-profile/v1`；只取同租户同 subject 且 `public_selected` 的 portfolio items，逐项用 `HttpWorkSource` 查 AICourse 并 `assert_portfolio_grant`；仅 `source_status=AVAILABLE` 项进入公开 works。
  - 响应：`slug`（回显）、`display_name`、`headline`、`work_slugs: []`、`works: [{title, summary, category, role}]`；无 `listing_slug`/`slug`/subject/tenant/org/授权身份字段，Portal 无法将 Career works 绑定到公告 listing；成功条件保持 fail-closed。
  - Career 自身的 `HttpWorkSource` 仍使用 `bool(...)` 宽松转换并缺少 `grant_version`/`review_kind`/`team_consents_complete`/身份回显校验，后续接入前需协调上游修补（本轮未改上游）。
- **隔离真实请求**：未执行（无 AICourse handler/服务凭据，禁止伪造真实成功）；仅使用合成 fixture 与 mocked `_get`。

## 本地验证记录

- 任务包 SHA256SUMS：`ALL_OK`（8/8）。
- `git apply --check` / `git apply`：成功；`python -m compileall -q src tests/test_006b01r3a_b02b2a.py`：通过。
- `pytest tests/test_006b01r3a_b02b2a.py -q` → **12 passed, 61 subtests passed**（10.35s）。
- 任务包要求套件 `pytest tests/test_006b01r3a_b02b2a.py tests/test_006b01r3a_b02b1.py tests/test_006b01r3_activation.py tests/test_006a_showcase.py tests/test_innovation_ap01.py -q` → **33 passed, 61 subtests passed**（198.92s）。
- Shadow/registry 回归 `pytest tests/test_006b01r2a_shadow.py tests/test_006b01r2a_manifest_safety.py tests/test_006b01r1_kernel.py -q` → **14 passed**（236.43s）。
- R3A 回归 `pytest tests/test_006b01r3_activation.py tests/test_006b01r3a_b01a.py tests/test_006b01r3a_b01b.py tests/test_006b01r3a_b02a.py tests/test_006b01r3a_b02b1.py tests/test_006b01r3a_b02b2a.py tests/test_006b01r3a_hardening.py tests/test_006b01r3_contracts.py tests/test_006b01r2_migration.py tests/test_006b01r2a_contracts.py tests/test_006b01r4prep.py -q` → **64 passed, 1 skipped, 61 subtests passed**（116.47s；skip 为 Windows symlink 权限限制）。
- wheel：本地构建 `ai_portal-0.1.0-py3-none-any.whl`，独立 venv 安装后运行 `scripts/wheel_smoke.py` → **wheel smoke passed**（22 migrations / 12 triggers / 39 tables）。
- 本地 Windows 未在 300s 窗口内跑完完整 pytest（既有 006a 等在 Windows 单测耗时数分钟），不声称为本地 PASS。同一代码提交 `d1f94adf81f45df535564d8f62ca6ed1d3ef9542` 的 GitHub Actions run #48 Python job（Linux）执行全量 pytest + `test_005r4_atomic.py` + dist wheel smoke 并 success，见下节。

## CI 与后续

- 代码提交 `d1f94adf81f45df535564d8f62ca6ed1d3ef9542` 推送后，已观察 GitHub Actions run **#48**（`52719683425`）：`python` / `frontend` / `browser` / `tls` / `staging` 五个 job 全部 `success`（2026-12-30 经 GitHub API 复核）。其中 python job 运行全量 pytest、`tests/test_005r4_atomic.py` 与 dist wheel smoke；browser job 仍只运行既有 003/005R3/005R5A 套件，**无 B02B2A 专项浏览器观测**，因此 A06/A07 保持 `PARTIAL_FIXTURE`，A10 保持 `BLOCKED_REAL_SOURCE`。
- 后续仅回填报告/验收 CSV 的文档提交不修改代码；B02B2B1 已在此基线上继续实施并另见 `REPORT-006B-01-R3A-B02B2B1.md`（其迁移使当前基线变为 23 migrations/40 tables/14 triggers）。
- B02B2B 待实施：跨站撤回事件/去重/重放/顺序、最小化 tombstone 与个人信息/预览/缓存清理、监护/团队授权撤回、重新授权新审批发布、旧快照不复活；B02C/B03/B04/B05/B06/B07 继续。
- R4-PREP 归档未改动（`content/006b01-r4-prep/SHA256SUMS` 应保持无差异，提交前复核）；`frontend/AGENTS.md` 保持未跟踪未提交；生产仍 `NO_GO`，真实源仍 `BLOCKED_REAL_SOURCE`。
