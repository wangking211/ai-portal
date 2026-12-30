# REPORT-OPTIMIZATION-AUDIT-BOUNDARIES — Atomic Audit in Business Write Transactions

- 日期：2026-12-30
- 基线：`9011d77`（`origin/main`，迁移加固文档提交）
- 范围：优化分析 P0 第 2 项的第一阶段：把高风险业务写入与 `audit_events` 放入同一 SQLite 写事务，失败时整体回滚；不改安全 gate 语义、不加迁移/表。
- 环境：本地 Windows / Python 3.12 / 隔离 SQLite fixture、FastAPI TestClient；未触碰真实源、生产配置/数据、R4-PREP 归档。

## 实施内容

### 1. PortalStore 生命周期写操作内嵌审计
`portal_store.py` 新增内部 `_audit(audit)`：通过 `write_audit(conn, commit=False, ...)` 在已开启事务提交前写审计。为以下方法增加可选 `audit` 参数并在提交/退出 `with self.conn` 前写审计：
- 草稿/配置/批量草稿：`save_draft`、`apply_draft_changes`、`save_site_config`
- 审核/发布/回滚：`submit_for_review`、`reject_review`、`publish`、`rollback`
- 站点/域名：`create_site`、`request_domain`、`verify_domain`、`activate_domain`、`disable_domain`
- 媒体：`register_media`、`approve_media`
- 启动记录：`record_launch`

`portal_app.py` 对应 HTTP 路由改为把原 `write_audit(...)` 数据作为 `audit=` 传给 Store，不再在 Store 提交之后单独写审计；审计失败会使业务写入一起回滚并返回错误，重试可原子完成。

### 2. 内容路由写入与审计同事务
`content_routes.py` 对内容创建、冲突解决、导入草稿、提交/批准/驳回、站点/全局撤回、归档、绑定、发布、回滚、取消发布、修订等路径使用已有 `content.transaction()` 包裹 `ContentStore` 写入和 `write_audit(..., commit=False)`；`ContentStore` 嵌套写事务加入外层事务，审计失败或写入失败均整体回滚，不留下 release/binding/审计半成品。导入草稿原有的 `with content.transaction()` 内也把审计放到成功结果后、提交前。

### 3. Showcase 创建草稿审计原子化
`showcase_store.py` 的 `create_draft` 增加可选 `audit` 参数，先完成 listing INSERT，再在同一事务写审计（未指定 resource 时使用生成的 listing_id）后提交；审计失败回滚 INSERT 并返回原始错误，不再被误判为 listing 冲突。`showcase_routes.py` 创建工作台作品草稿的路由传入 `showcase_draft` 审计并移除提交后的独立审计。

### 4. 公开线索创建/撤回审计原子化
`portal_app.py` 的 lead 创建与 consent 撤回原本在显式 `BEGIN IMMEDIATE` 事务提交后再写审计；现改为在同一事务内写 `lead_created` / `lead_withdrawn` 审计后再提交，异常整体回滚。

## 验证结果

- 新增 `tests/test_audit_transaction_boundaries.py`（3 tests）：
  - `test_portal_store_site_lifecycle_audit_is_atomic`：站点创建、域名请求、发布、回滚的审计触发器失败时对应 sites/site_domains/revisions/pointer/audit 均回滚；移除故障后重试成功并记录唯一审计。
  - `test_showcase_create_draft_audit_is_atomic`：showcase 草稿审计失败时 listing 不落库，重试成功且 audit.resource 为生成的 listing_id。
  - `test_content_route_publish_audit_failure_rolls_back_binding_and_release`：真实 HTTP publish 路由在审计失败时 release 计数不变、无审计行、返回 5xx；移除故障后重试 status 200 且 release/审计各新增 1。
- `pytest tests/test_audit_transaction_boundaries.py -q` → **3 passed**（10.02s）。
- `pytest tests/test_005.py tests/test_005r2.py tests/test_audit_transaction_boundaries.py -q` → **27 passed**（190.59s）。
- `pytest tests/test_006a_leads.py tests/test_005r1.py tests/test_003_hardening.py -q` → **23 passed**（146.42s）。
- `pytest tests/test_migration_hardening.py tests/test_audit_transaction_boundaries.py tests/test_006b01r3_activation.py tests/test_006b01r3a_b01a.py tests/test_006b01r3a_b01b.py tests/test_006b01r3a_b02a.py tests/test_006b01r3a_b02b1.py tests/test_006b01r3a_b02b2a.py tests/test_006b01r3a_b02b2b1.py tests/test_006b01r3a_hardening.py tests/test_006b01r3_contracts.py tests/test_006b01r2_migration.py tests/test_006b01r2a_contracts.py tests/test_006b01r4prep.py -q` → **77 passed, 1 skipped, 61 subtests passed**（129.69s；skip 为 Windows symlink 权限限制）。
- 本地 Windows 未在 300s 内完成完整 pytest，不声称为本地 PASS。同一代码提交 `e273a377932f87346b7ba3bd345fe89b11568a76` 的 GitHub Actions run **#53**（`52748559024`）的 `python` / `frontend` / `browser` / `tls` / `staging` 五个 job 全部 `success`（2026-12-30 经 GitHub API 复核）；其中 python job 执行全量 pytest、`tests/test_005r4_atomic.py` 与 dist wheel smoke。本次仅回填报告的文档提交不修改源码/测试/迁移。

## 尚未覆盖的审计点（后续继续）

- 读路径审计（`platform_admin_list` / `platform_admin_site_access`）不属于业务写事务范围，维持现状。
- `talent_template_draft`、`lead_handoff_retry`、`lead_manual_takeover` 以及登录会话语义仍由各自模块独立提交后写审计；需要后续为模板工厂/lead handoff/auth 事务边界做等价改造后再迁移，不在本轮冒险改动。
- 目标后续统一成共享 Unit-of-Work/transaction context，减少各 Store 手工 `BEGIN IMMEDIATE/commit/rollback` 的重复模式；当前先覆盖主要发布/撤回/内容/Showcase/线索写入路径。
- 安全 gate 保持：B02B2B2 真实事件入口/授权/清理、B02C、B03–B08、768 双视口浏览器证据未关闭；生产 `NO_GO`，真实源 `BLOCKED_REAL_SOURCE`；R4-PREP 归档未改动。
