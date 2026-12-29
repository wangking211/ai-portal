# ADR-006B01-R3：统一内容发布与站点原子激活（隔离验证）

- 状态：Accepted for isolated test/development implementation；生产切换 NO_GO
- 日期：2026-12-30
- 关联：R2A `1ee9581` / CI run `52554985703`；R3 任务包 A02–A05

## 背景与现状清点

- 旧 CMS：`site_revisions`（站点配置/导航/主题/revision 原子包）+ `published_pointers`（每 site/locale 一个 legacy 指针）+ `page_revisions`；`PortalStore.published_site/publish/rollback` 仍是正式环境唯一写权威。
- 统一内容：`content_entities/content_revisions`（不可变 revision）+ `content_site_releases/content_release_pointers/content_site_bindings`（每实体发布快照）+ `dependency_manifest`（016/017）+ R2A shadow 导入 ledger（018：`shadow_import_runs/shadow_import_items/shadow_site_bundles`）。
- Showcase：`showcase_listings` + `ShowcaseStore.public_dict` + `showcase_routes.recheck` 每次公开读取实时 source/assert_showcase_grant 校验；`showcase_org_halls`/profile 查询面保持独立。
- 缺口：旧 CMS 指针与统一内容 release/pointer 并存，无法表达“整个站点一次性切换到统一快照”的唯一激活根；per-entity pointer 不能充当站点 bundle 根，且不能让 page/showcase 各建发布表。

## 决定

1. 新增单一通用 `site_activation_roots`（PK=`scope_key` = tenant:org|siteId|locale；字段 writer_mode/generation/activation_id/manifest_digest）；它是 ISOLATED_UNIFIED scope 的唯一公开读指针。未建立 root 或 writer_mode=LEGACY 的 scope 继续走既有 legacy handler；不维护第二个可写 public pointer。
2. 新增 4 张通用表（迁移 `019_portal.sql`）：`site_activation_candidates`（候选+canonical manifest+digest，不可变 body）、`site_activation_approvals`（四眼审核记录+有效期）、`site_activations`（每 scope generation 递增的不可变激活/回滚快照）、`site_activation_roots`（单指针）。不建 page/showcase 专用表，不新增 per-kind CRUD；Portal 迁移总数 19，SQLite 表总数 39（含历史备份/关系/shadow ledger/本 4 表）。
3. 复用既有 `content_site_releases` 作为 bundle 内每路由/公开 showcase ref 的不可变 release 记录（activation 事务内确定性 `rel_r3_<hash>` 写入，不在 `content_release_pointers` 创建 per-entity public pointer）；`content_revisions` 仍保存原始 shadow draft revision（导入 draft 不自动 approved）。
4. Candidate 绑定：exact shadow run_id（completed）、site/locale/tenant/org、sourceSnapshot、legacySiteVersion、configDigest、schemaDigest、bundleDigest、targetBaseline、expectedGeneration；manifest 包含 siteConfig（theme/navigation/brand/icp/copyright/defaultSeo/origin，来自 legacy 发布配置快照）、全部 activeRoutes（route→entityId/stableKey/revision/releaseId/revisionDigest/payloadDigest/schemaVersion/sourceDigest）、removedRoutes（tombstone，公开读取 404 不回退 legacy）、redirects（规范化且无环/不与 active 冲突）、showcaseRefs（仅授权导入的公开投影；私密来源字段不入 manifest/payload）。canonical JSON digest 作为 candidateDigest。
5. 审核与激活：复用既有 admin 会话/RBAC/CSRF 与 `site.publish` 权限；reviewer 必须具有权限且不能是 candidate.created_by（四眼）；approval 有有效期；activate 要求 `expectedGeneration` CAS、approvalRef+digest、idempotencyKey；同一事务内重验 run/root/manifest/revision digest/payload digest/media approved+license/grant metadata、release 可见性，然后写 release 记录、activation 记录、CAS 更新唯一 root、审计事件，任何失败整体回滚。
6. 单写模式：scope 初始/回滚后为 LEGACY，旧 CMS 唯一写权威、公开读走 legacy handler；ISOLATED_UNIFIED 模式下 legacy CMS 写入口（draft/pages/config/imports/submit/reject/publish/rollback）与 legacy showcase 写入口返回 409 `legacy_writer_disabled_in_unified_mode`，不发生双写；统一公开读只按 root 的 generation+manifestDigest 固定快照（无逐路由 latest）。无效 root/manifest/release fail closed（HTTP 503），不回退 legacy。
7. 回滚：回滚到 prior unified activation 以历史 manifest 创建新 generation（CAS 不倒退），重新校验 revision digest/payload/media/授权元数据并重写 release 记录；回滚到 LEGACY 仅当激活后未发生统一内容编辑（content_revisions/entities 时间戳检查），否则 409 `unified_edits_present_manual_reconcile_required`，禁止覆盖/丢弃新编辑。
8. Showcase 动态权利：激活快照只固定公开投影 ref；公开读取每次按 `verify_showcase_refs` 重新调用 `resolve_publishable + assert_showcase_grant`（grant state/version/digest/purpose/minor/consent/review_kind），revoked/expired/denied/unavailable 不显示陈旧数据；legacy `/api/public/works` 等端点语义保持不变。
9. 隔离门禁：所有激活命令要求 app_env ∈ {test, development}、环境 marker `AI_PORTAL_R3_ISOLATION_MARKER=R3_ISOLATED_ACTIVATION`、目标 DB 位于 `AI_PORTAL_R3_ALLOWED_ROOT` 内，拒绝 URL/DSN、production/live 名称、symlink/hardlink、root 外路径；生产配置/staging 直接拒绝。真实 mizhike.com、DNS、生产 DB、正式 flag、删表全部 NO_GO。

## 备选与拒绝

- 复用 legacy `published_pointers`/`site_revisions` 作统一根：会与旧写路径共享可写指针，无法保证单写与统一 manifest/release refs，拒绝。
- 复用 per-entity `content_release_pointers` 作为站点根：需逐路由独立切换，破坏 all-or-nothing；拒绝。
- 为 page/showcase 各建 release/activation 表：违反 no per-kind table/CRUD 与跨 kind 统一发布目标；拒绝。
- 直接复用 `content_import_receipts_v2` 作激活/审批：该表是带 TTL 的 catalog dry-run 回执，无 generation/CAS/不可变 manifest 语义；拒绝。

## 删除/回滚计划

- R3 仅隔离演练；这些表保留证据。R4/R5 owner 签核并完成真实数据授权、受控切换与保留期后，先导出证据，再评估 drop `site_activation_*` 与 018 shadow ledger；历史 `*_bak_009` 等不删除。代码回退：移除激活路由/中间件与 `unified_activation.py`，公开读自然回到 legacy；数据库恢复升级前备份或 drop 上述 4 表。
- 已知边界：真实 128 路由×双视口浏览器 parity、移动端、多进程/多实例缓存、CMS Studio 前端 trace、真实源/SLA 未在本次本地隔离窗口完成，保持 NOT_RUN/BLOCKED；生产 NO_GO。
