# REPORT-006B-01-R3 — 统一内容发布与站点原子激活（隔离验证）

- 日期：2026-12-30
- 任务包：`AP-PORTAL-006B-01-R3_Unified_Release_and_Atomic_Site_Activation_TaskPack_V1.0.zip`
- 基线：`1ee95810f5460a2a62d73fd66f93f89c4c76b87c`（`origin/main`，R2A 报告提交）
- 本轮代码/测试提交：`d193472104c040225ae89d0262923d1cd3fd9679`（A02–A05/A06/A09 代码、迁移 019、R3 测试）；报告/ADR/46 项矩阵/历史回写/合同测试为后续文档提交。
- 环境：本地 Windows / Python 3.12 / Node 24 / 隔离 SQLite 合成 fixture；未连接真实源、生产 DB、生产凭证或真实 PII；未部署、未改 DNS/flags、未删表。
- 生产状态：**NO_GO**；真实源/授权 `BLOCKED_REAL_SOURCE`；AICourse R2 真实招生闭环独立阻断；R4/R5 未批准。

## A00 基线复核与回填

- GitHub Actions run `52554985703`（run #37，head `1ee95810`）已 `completed/success`：python（Test、独立并发 gate、wheel smoke）、frontend、browser（003/005R3/005R5A + evidence scan）、tls、staging 全部成功。
- R2A 矩阵 SH-C37 已由 `BLOCKED` 回填为 `PASS_FIXTURE`（testedSha `1ee95810`，保留原 BLOCKED 历史 note）；`tests/test_006b01r2a_contracts.py` 同步更新并保留历史断言说明。
- 本报告新 SHA `d1934721` 尚未有同 SHA CI（R3-C43/44/45 保持 BLOCKED）；不把 1ee95810 的 CI 冒充新 SHA CI。

## A02 架构决策与 Schema 清点

- ADR：`docs/adr/ADR-006B01-R3-unified-activation.md`。
- 新增 `migrations/019_portal.sql`：4 张通用表 `site_activation_candidates`、`site_activation_approvals`、`site_activations`、`site_activation_roots`；无 page/showcase 专用表/CRUD；复用 `content_site_releases` 作为 bundle 内不可变 release 记录（确定性 `rel_r3_<hash>`），不写入 per-entity `content_release_pointers`。
- Portal migrations=19；SQLite 表=39（含历史备份表、内容信封、关系、018 shadow ledger、019 激活 ledger）；未删除历史表/数据/报告。
- 唯一公共读指针为 `site_activation_roots`（scope = tenant:org|siteId|locale）；LEGACY 模式走既有 handler，ISOLATED_UNIFIED 模式固定单一 activation snapshot。

## A03 Prepare Candidate（隔离）

- `unified_activation.prepare_candidate` + HTTP `POST /api/admin/sites/{site_id}/activation/prepare`（复用现有 admin session/`site.publish`/CSRF/site permission）。
- 校验：shadow run 必须 completed 且 site/locale 精确匹配；schemaDigest 与当前打包 schema 一致；目标副本 legacy SOURCE_TABLES 快照与 run.sourceSnapshot 一致（source/schema/target 漂移拒绝）；bundle digest/configDigest/legacySiteVersion 匹配；任何 blocked/quarantined shadow item 导致 `run_incomplete_or_conflict`；activeRoutes 必须有 root `/`、规范化且无重复、route manifest 为 mapped+shadow；每条 page 实体 owner scope 同站、revision 存在、payload 经严格 page/v1 验证且 payload_digest=revision.source_digest、ledger sourceDigest 匹配、媒体 asset 必须在目标站点已 approved+license；removedRoutes 不与 active 冲突并作为 explicit tombstone；redirects 规范化、禁止与 active 同源、禁止自环/环；showcaseRefs 仅纳入 status done/action import/visibility shadow 的公开投影并校验 payload；私密来源字段不入 manifest。
- Candidate manifest 固定 siteConfig（legacy 发布配置快照）、activeRoutes（route/entityId/stableKey/revision/releaseId/revisionDigest/payloadDigest/schemaVersion/sourceDigest）、removedRoutes、redirects、showcaseRefs；canonical JSON digest 为 candidateDigest/candidateId；candidate body 不可变，重复 prepare 幂等返回 unchanged。
- prepare 不创建任何 release/pointer/root；导入 draft revision 保持 draft，不自动 approved。

## A04 审核与原子激活

- `review_candidate` + HTTP `POST .../activation/review`：要求 site.publish 权限与 `can_review`；禁止 creator 自审（403 `self_review_forbidden`）；approval 记录含 actor/digest/expires_at，重复未过期审核幂等。
- `activate_candidate` + HTTP `POST .../activation/activate`：校验 isolation marker/allowed root/app_env；idempotency key 先查（同 key 同 candidate 返回原 activation；同 key 不同 payload 409）；`BEGIN IMMEDIATE` 内重读 root generation CAS（stale 409）、approval 有效性/有效期、candidate digest/manifest、shadow run/bundle、全部 page/showcase revision digest/payload digest/媒体许可/owner scope、release 可见性；随后写 `rel_r3_*` release 记录、immutable activation row、唯一 root（writer_mode/generation+1/activation_id/manifest_digest）、audit event、candidate status；任何失败整体回滚。
- 故障注入：SQLite trigger 在 `site_activations` 插入时失败 → `activation_write_failed`，无 activation/root/rel_r3 release 残留；移除后成功。
- 并发：3 轮独立 target，两线程同 candidate/expectedGeneration 不同 idempotency key → 每轮恰一胜（generation=1）、另一 `stale_generation` 409、只有 1 条 activation。
- 读者一致：并发 reader 循环读取 root/manifest，每次统一快照均指向同一 generation/manifestDigest 且两路由来自同一 bundle；HTTP 前/后为完整 legacy 或完整 unified，无混合。

## A05 单写模式与隔离门禁

- 环境门禁：`app_env` 仅 test/development；marker `AI_PORTAL_R3_ISOLATION_MARKER=R3_ISOLATED_ACTIVATION`；目标必须位于 `AI_PORTAL_R3_ALLOWED_ROOT` 内；拒绝 production/live 命名、URL/DSN、symlink/hardlink（本地测试 hardlink/root 外/DSN 拒绝；symlink 代码检查，Windows 未创建 symlink）。
- ISOLATED_UNIFIED 模式下 legacy 写入口 guard：middleware 拦截 `/api/admin/sites/{site}/draft|pages|config|imports|submit|reject|publish|rollback` 与 legacy showcase 写路径，返回 409 `legacy_writer_disabled_in_unified_mode`（HTTP 测试覆盖 CMS draft 写）。旧 CMS/Showcase 不再透明双写。
- 公开读：`portal_app` `/api/public/pages` 与 `/api/public/site` 每次请求先 pin 一个 activation root：LEGACY 无 root 或 writer_mode=LEGACY → 原 legacy handler；ISOLATED_UNIFIED → 从 manifest 的 activeRoute pin revision/release/payloadDigest 读取并校验 release/revision/media，removed/未知路由 404 不回退 legacy；root 缺失/activation 缺失/manifest digest 或 payload/release 无效 → 503 fail closed。ETag 含 generation/manifestDigest/representation；测试环境 no-store。
- 回滚：`rollback_activation` + HTTP `POST .../activation/rollback`；回滚到 prior unified activation 创建新 generation（不倒退 CAS），重新校验 revision/payload/media/release 并写入；回滚到 LEGACY 检查激活后是否有统一内容编辑（content_revisions/entities 时间戳），有则 409 `unified_edits_present_manual_reconcile_required`，无则创建新 generation writer_mode=LEGACY 并恢复 legacy 公开读；同 idempotency key 重放返回同一 activation。

## A06 Showcase 动态权利

- 激活 manifest 仅固定已授权导入的 showcase 公开投影 ref；`verify_showcase_refs` 每次按 ledger 私有 trustedSource 重新执行 `resolve_publishable(public_showcase)` + `assert_showcase_grant`（purpose/grant state/version/digest/minor/age/consent/review_kind）并校验 revisionDigest/payloadDigest；valid 可见，revoked 授权、minor、source unavailable 均隐藏；payload 仅公开白名单、`not_for_sale`，无 author/owner/work/digest/grant 等私有字段。
- 既有 `/works`、`/u`、`/org`、`/market` 路由/store 代码未修改；R2A 回归已覆盖 showcase profile/org/cursor/budget/404/503。真实 grant expiry 字段/真实源 unavailable 的 HTTP 行为仍以现有源码合同为准，未做真实源联调。

## A09 备份/恢复/审计

- 激活后对隔离 target 做 SQLite backup 到另一路径，恢复副本 activation status（writerMode/generation/activationId/manifestDigest）一致、rel_r3 releases=3、public snapshot generation=4、`PRAGMA integrity_check=ok`；源 fixture 文件 SHA-256 前后不变。
- `audit_events` 新增 `r3_candidate_prepared/r3_candidate_reviewed/r3_activation_activate/r3_activation_rollback/r3_activation_rollback_legacy`，detail 仅 scope/candidate/activation/digest/generation/reason；单元断言不含标题/作者/私有备注。完整 evidence scan 产物未生成（R3-C42 NOT_RUN）。

## 验证命令与结果

- `pytest tests/test_006b01r3_activation.py -q` → **5 passed**（20.17s；prepare/negative、review/activate/CAS/idempotency/fault/revalidation、3 轮并发+读者、guards/rollback/dirty/backup/showcase、HTTP public/legacy guard/rollback）。
- `pytest tests/test_006b01r2a_contracts.py tests/test_006b01r2_contracts.py tests/test_006b01r1_contracts.py tests/test_006b01_contracts.py -q` → 见文档提交后最终合同验证（A00 回填 SH-C37 断言）。
- `pytest tests/test_006b01r2_migration.py tests/test_006b01_inventory.py tests/test_005r5.py::test_012_migration_drill... tests/test_006b01r2a_shadow.py -q` → **11 passed**（34.98s；019 未破坏旧迁移/清单/shadow 测试）。
- 未运行：R3 新 SHA 全量 pytest/并发独立重复/wheel；frontend lint/typecheck/build（本轮未改前端）；003/005R3/005R5A/R3 browser；TLS/staging/evidence scan；真实 128×双视口/移动端/多进程 parity。

## 逐项验收与历史矩阵

- `tests/acceptance-006b01-r3.csv`（46 行）：`PASS_FIXTURE` 30 项、`NOT_RUN` 13 项、`BLOCKED` 3 项；无 `PASS_REAL`/`PASS_INTEGRATED_SANDBOX`。
- 主要 NOT_RUN：A01 真实浏览器 128 路由×双视口 baseline（C03–C06）、LEGACY 模式统一业务写拒绝全量（C23）、CMS Studio 前端 trace（C31）、激活后/回滚浏览器 128×2 parity（C33–C36、C40）、多进程 cache 隔离（C37）、evidence scan（C42）。
- 主要 BLOCKED：R3 新 SHA python/frontend/browser+TLS/staging CI（C43–C45）。
- 历史 `tests/acceptance-006b01-r2a.csv`（39，SH-C37 回填 1ee95810 + 原 note 保留）、`tests/acceptance-006b01-r2.csv`（45）、`tests/acceptance-006b01-r1.csv`（39）、`tests/acceptance-006b01.csv`（36）追加 R3 说明、保留历史。

## 下一阶段与显式 NO_GO

1. 推送后取得 R3 新 SHA 完整 CI 全绿（python/full/concurrency/wheel、frontend、003/005R3/005R5A/R3 browser、TLS、staging、evidence scan）；任一红停止进一步切换演练。
2. 补 A01/A08：真实浏览器 8×16×2 viewport baseline 与激活后/回滚 512 观测、移动端溢出/焦点、SEO/canonical/sitemap/robots、角色/未知 host/locale；补 CMS Studio 候选/审批/回滚界面（A07）与多进程缓存验证。
3. R4 需真实授权只读清点与受控切换审批；R5 才停旧写/清理历史。当前仅授权代码/合成 fixture/隔离副本演练；正式 mizhike.com/DNS/生产 DB/真实源/凭证/PII/删表全部 **NO_GO**。
