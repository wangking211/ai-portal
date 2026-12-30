# REPORT-006B-01-R3A-B02B2B2B — Foundation Service Edge & AICourse Source Delivery Gates

- 日期：2026-12-30
- 基线：`4318820b7b0b2d0a5f3e1f1025a70c5a0ae6c905`（`origin/main`，B02B2B2A；B02B2B2A run #55 五 job success；B02B2B1/023 未改）
- 任务包：`AP-PORTAL-006B-01-R3A-B02B2B2B_Foundation_Service_Edge_and_AICourse_Source_Delivery_TaskPack_V1.0.zip`
- 环境：本地 Windows / Python 3.12 / 真实产品迁移 001–023、真实 `audit.py`、真实 022/023 触发器、隔离 SQLite DB、FastAPI/TestClient；Foundation 令牌测试使用本地 `ai-platform` 源码（通过 PYTHONPATH 指定 `platform/packages/foundation-auth/src` 与 `platform/foundation/src`）；无真实网络、真实上游凭据、真实 PII、生产部署或生产迁移。
- 边界：本包仅交付 Foundation 接收边缘**内部候选**，不注册任何生产/测试 HTTP 路由、不修改 022/023、不新增表/迁移；真实 AICourse 授权/BackgroundJob/worker、真实 Foundation 凭据签发与撤销、跨组织归属映射、staging 双站真实联调与浏览器证据均未完成，G01–G10 不整体通过；生产 `NO_GO`，真实源 `BLOCKED_REAL_SOURCE`。

## 任务包核对与实施

- 任务包 13 个文件 `SHA256SUMS` 本地逐项 `ALL_OK`。
- 以本地 `ai-platform` Foundation Auth 实际源码 + 任务包 fixture 运行 `tests/verify_foundation_edge.py`：**8 tests OK（0.635s）**。
- 将 `implementation/foundation_revocation_edge.py` 复制为 `src/ai_portal/foundation_revocation_edge.py`（安装候选，未在 `portal_app.py` 注册）；`tests/fixtures/*` 未覆盖产品源码。
- 对候选做了最小 fail-closed 加固：Foundation Auth 改为可选/延迟属性导入，缺少 pinned `ai-platform-foundation-auth` 包时 `verify_event` 直接 `EdgeDenied("service_authentication_failed")`，不因命名空间不完整误用；`validate_registry` 继续强制 1..64 个 key、key_id/tenant/workspace 严格引用、secret >=32 字节、禁止重复 secret；`consume_verified_event` 仍只调用既有 023/`apply_verified_event`，未建新表/新总线/新 HTTP 路由。
- 未改动 `showcase_revocation.py`、`023_portal.sql`、`022_portal.sql`、`audit.py`、`portal_app.py`；当前仍为 23 migrations / 40 tables / 14 `r3a_%` triggers，零新 schema。

## 验收结果（G01–G10）

| 编号 | 状态 | 说明 |
|---|---|---|
| G01 | BLOCKED_REAL_SOURCE | 本地 ai-course 无 `.git`，无法核对任务包基线 `9c7dd2d...`；schema 有 `BackgroundJob`/`KocConsent` 等模型但未找到 innovation publication grant/撤回 handler；KOC consent 不能推定作品公开授权；真实授权版本/资格/组织归属未核实 |
| G02 | BLOCKED | 未修改/核实真实 AICourse 授权写入点、BackgroundJob 同事务 enqueue、dedupeKey/稳定 bytes 与并发唯一事件实现（T01/T02 属 AICourse 仓） |
| G03 | BLOCKED | 真实 AICourse worker API、CAS lease/接管、重试分类、死信重驱未核实或运行；未构造假冒 worker 证据 |
| G04 | PARTIAL_FIXTURE | 候选使用本地实际 Foundation Auth 源码验证真实 `issue_service_token`/`verify_service_token`：精确 issuer/audience/service_id/purpose/capability/tenant/workspace/resource/TTL<=120、轮换 key、过期/未来、byte tamper、InMemoryRevocationChecker 撤销拒绝全部通过；Portal 依赖锁未引入该包（无依赖时 3 个 Foundation 测试 skip 且候选 fail-closed）；真实 provider/secret store/Node 签发/生产撤销未接入 |
| G05 | PARTIAL_FIXTURE | 候选严格校验 raw bytes/resource_id/各类 claim、重复 JSON/NaN/超长/非法 UTF-8/事件字段，拒绝后无 DB mutation；候选无 HTTP 路由/生产 middleware 绑定（产品测试断言 portal app 无 showcase revocation 路由）；v1 事件/023 匹配不含 workspace/organization，跨同租户不同组织同 work/grant 的归属缺口未解，真实 ingress 保持 BLOCKED_REAL_SOURCE |
| G06 | PASS_FIXTURE | 真实迁移 023/真实 audit/022 触发器产品 DB：同租户同组织两站精确撤回，第三租户/version5/无关 work/revision 不变；audit failure 时 receipt/两站状态/audit 全回滚，重试成功；同 event/token 重播与 fresh token 重播均 accepted 且不增 audit/edit_version；同 event_id 不同 work `event_id_scope_conflict`；跨租户独立 |
| G07 | PASS_FIXTURE | 旧版本撤销事件不影响新版本 listing（version5 保持 published）；撤回后直接 UPDATE 恢复被 022 terminal 拒绝；直接写入 revoked exact scope 被 023 `showcase_source_grant_revoked` 拒绝；旧 B02A/B02B1/B02B2A 回归通过；无 writer fallback |
| G08 | PARTIAL_FIXTURE | 历史 B02B1/B02B2B1/B02B2B2A 产品回归覆盖 public works/详情/profile/机构/sitemap/预览媒体隐藏或 no-store、source unavailable fail-closed、旧 pinned snapshot/rollback LEGACY 不复活；本轮未做真实网络断路、CDN/搜索索引与真实页面/浏览器覆盖 |
| G09 | NOT_RUN | 无真实 staging 环境、真实源投递、真实 Foundation 凭据与双视口浏览器证据；现有 CI browser 仅 003/005R3/005R5A |
| G10 | PARTIAL_FIXTURE | Portal 同 SHA CI run #56（`bc25b4c`，`52758161370`）观测 5 job 全部 success；但 CI 无 Foundation 依赖导致 3 tests skip，不视作 G04 完整通过；AICourse/ai-platform 同 SHA 完整 CI、真实联调与部署/回滚演练未执行；历史 #53/#55 不作为本次通过 |

矩阵文件：`tests/acceptance-006b01-r3a-b02b2b2b.csv`（10 行 G01–G10）。

## 本地验证记录

- 任务包 `SHA256SUMS`：`ALL_OK`（13/13）。
- `python tests/verify_foundation_edge.py`（PYTHONPATH 指向本地 foundation-auth + foundation 源码）→ **8 tests OK**（0.635s）。
- `pytest tests/test_006b01r3a_b02b2b2b.py -q` 带本地 Foundation PYTHONPATH → **4 passed**（3.59s / 3.74s）。
- 同测试在未设置 Foundation 包路径的裸环境（模拟 Portal CI 无该依赖）→ **1 passed, 3 skipped**，候选对缺失依赖 fail-closed；不把 skipped 当 G04 通过。
- 相关回归 `pytest tests/test_006b01r3a_b02b2b2b.py tests/test_006b01r3a_b02b2b2a.py tests/test_006b01r3a_b02b2b1.py tests/test_006b01r3a_b02b2a.py tests/test_006b01r3a_b02b1.py tests/test_006b01r3_contracts.py tests/test_migration_hardening.py tests/test_audit_transaction_boundaries.py -q`（带 Foundation PYTHONPATH）→ **40 passed, 61 subtests passed**（82.90s）。
- 本地 Windows 未在 300s 内完成完整 pytest，不声称为本地 PASS；Portal 同 SHA CI run #56（`bc25b4c`，`52758161370`）5 job 全部 success（含 Linux python 完整 pytest、frontend、staging、browser、tls）；无 Foundation 依赖时 3 个测试 skip 的限制仍在，不据此声称 G04/G10 全部通过。

## 上游与安全边界

- 真实源/平台 inventory 补记于 `evidence/SOURCE_INVENTORY.md`：
  - 本地 ai-course `prisma/schema.prisma` 存在 `BackgroundJob/HomeworkSubmission/ResearchProject/VideoWork/KocConsent/KocOutbox`，但无 `.git` 基线核对且无 innovation publication grant/撤回 handler；KOC consent 不是作品公开展示授权。
  - 本地 ai-platform `platform/packages/foundation-auth` 提供 service token 签发/验证/撤销检查器；本地工作树 HEAD 与任务包记录基线不同；Portal `requirements.lock` 未包含该包，CI 无该依赖时候选 fail-closed。
  - ai-platform 无共享 durable event bus/webhook runtime；不新建全局消息系统，复用 Portal 023 技术收据表。
- **未解决组织/workspace 归属缺口**：v1 事件只有 `tenant_id`，无 workspace/organization 字段；023 收据匹配 `(source_product, tenant_id, work_id, revision_id, grant_ref, grant_version)`，Foundation token 的 `workspace_id` 只是服务凭据范围，不证明作品 grant 归属；若同租户不同组织可能使用相同 work/revision/grant ID，必须先由源权威映射精确归属或评审最小 v2 迁移并保留 v1 兼容，不得用 wildcard 代替。当前不注册生产路由，真实联调停在此 gate。
- 后续按 `docs/CROSS_REPO_TASKS.md`：T01–T03 在 AICourse/ai-platform 真实实现并验证；T04 在证明组织归属后实现受控生产形态接收器；T05 staging 双站+第三租户真实联调/浏览器；T06 监控/重驱；B02C 隐私清理与再授权；生产 `NO_GO`。
- 未修改任何上游仓库/部署配置/真实凭据/真实个人信息；R4-PREP 归档未改动；`frontend/AGENTS.md` 保持未跟踪未提交。
