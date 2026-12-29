# REPORT-006B-01-R2A — Page/Showcase Shadow 实现、Manifest 安全补丁与隔离迁移对比

- 日期：2026-12-29
- 任务包：`AP-PORTAL-006B-01-R2A_Page_Showcase_Shadow_Implementation_TaskPack_V1.0.zip`
- 基线：`9164e4554a00b94c8640a0510fe1da22f314fde1`（`origin/main`）
- 本轮代码/测试提交：`aab4bca6dbb32e8bcab67b1f2b34da319465de5a`（SH01–SH08 实现与测试）；本报告/39 行验收矩阵/历史矩阵回写/合同测试为后续文档提交。
- 环境：本地 Windows / Python 3.12 / jsonschema 4.26.0 / Node 24 / Node 22 CI / 隔离 SQLite 合成 fixture；未连接任何真实源、生产库、生产凭证或真实 PII。
- 生产状态：**NO_GO**；未执行生产迁移、双写、切换、删表、DNS/flags 变更；旧 CMS 与 Showcase 仍是唯一写入权威。
- 真实源授权仍为 `BLOCKED_REAL_SOURCE`；AICourse 招生 R2 真实闭环独立阻断；R3 统一发布/激活引擎尚未批准。

## SH00 门禁复核（先于 shadow 实现）

- 复核 GitHub Actions run `52540769459`（workflow `ci`，run #36，`head_sha=9164e4554a00b94c8640a0510fe1da22f314fde1`）：API 状态 `completed/conclusion=success`。
  - `python` job success（Install、Test 完整 pytest、Concurrency gate 三次独立重复、Wheel smoke 全部 success；未认证公共 API 不返回 pytest 计数原文，故不虚构总数）。
  - `frontend` job success（npm ci、lint、typecheck、build）。
  - `browser` job success（Browser E2E 003 / 005R3 / 005R5A、三项 redacted evidence scan、upload 全部 success）。
  - `tls` job success（Isolated HTTPS E2E 自 14:29:48Z 至 14:43:21Z 完成；Scan/Upload success，14:43:25Z job completed）。
  - `staging` job success（staging profile access gate）。
- 门禁结论：R2 基线同 SHA CI 全绿（SH-C01/C02），允许进入 R2A 隔离 shadow 实现；**R2A 新提交尚无同 SHA CI**（SH-C37 保持 BLOCKED）。

## SH01 Manifest 严格校验、v1 兼容、Graph 与 live_query

- 新增 `src/ai_portal/content_manifest.py`：
  - 类型化状态：`LEGACY_NULL / VALID / INVALID / MISSING`；`ContentStore.release_dependency_manifest` 不再返回 None，不再把畸形 JSON/非对象/空串误当 legacy live fallback；仅 release 存在且列为 NULL（或 pre-017 列缺失）的 `LEGACY_NULL` 走显式历史兼容；release 行缺失为 `MISSING`（绝不 legacy）。
  - v1 兼容读取：`schemaVersion=1` 仍按 `pinned` 数组 canonical digest 校验（R2 历史 manifest 只读兼容，不重写原值）；新写入为 `schemaVersion=2`，digest 覆盖整个批准 body（schemaVersion/siteId/locale/pinned/liveQueries）。
  - 严格形状：顶层/钉选条目/liveQueries 字段精确 allowlist；site/locale 绑定；digest 格式与重算；blockId 唯一；`resolved` 必须为 true（候选未解决态不入库）；完整匹配 revision 的 content_ref 与 live_query 块；逐项校验 target entity/kind/release/revision/schemaVersion/revisionDigest 与不可变快照一致。
  - 失败闭合：`INVALID/MISSING` 公开读取直接隐藏文章（detail 404、list 排除、page 不渲染），回滚返回 409；不静默替换最新版。
- `content_store.py`：
  - 解析 manifest 时服务端生成 v2（含 pinned 精确 releaseId/revision/pointerGeneration/revisionDigest 与 bounded liveQueries）；发布事务内重算 manifest 并再次校验形状/目标/图，candidate 过期返回 409；新 release 在同一事务写入 manifest。
  - 回滚 `_assert_article_manifest_current`：只用 VALID 或显式 LEGACY_NULL；VALID 逐项检查当前 pointer releaseId、撤回/归档、当前授权发布投影（grant/offer/media/role/conflict），失效返回 409。
  - 实际依赖图：`dependency_graph` 从当前发布 revision 的 content_ref / 程序 courseRefs 构建实际 scoped 图，发布与公开读取均调用 `walk_reference_graph(max_depth=4, max_expansion=51)`；cycle/深度超限发布 409、读取 404，不再是 helper standalone 测试。
  - live_query：新 article block `live_query`（仅 `allowedKind` ∈ course/product/program + `limit` 1..12，拒绝任意查询字段）；公开 resolver 只查询当前 site/locale 的 `published_bindings` 已授权发布项并截断上限，草稿/跨站/超限不可见。
- article schema 将新增可选内部 `slug`（`additionalProperties:false` 不变，不在公开 allowlist）用于稳定 slug 区分多文章；`live_query` 加入 block schema；前端 `ArticleDetail` 仅渲染已解析的 live_query items。
- 测试 `tests/test_006b01r2a_manifest_safety.py`（3 passed）：v1 兼容+NULL legacy；malformed/非对象/形状/digest/scope/重复/缺失/目标篡改全部 INVALID + 公开 404 + 回滚 409；实际图 depth/cycle 发布 409 与读取 404；live_query 授权/站点/草稿隔离与坏 schema 422。

## SH02 Registry/Page/Showcase 严格 Schema 与无专用表

- 新增打包 schema：`schemas/page-v1.schema.json`、`schemas/showcase-v1.schema.json`（`additionalProperties:false`）；`content_registry.py` 注册 `shadow_fixture_only` 的 `page/v1`、`showcase/v1`（默认关闭；仅 `APP_ENV=test|development` 且显式 `AI_PORTAL_ENABLE_SHADOW_CONTENT=1` 或测试注册时启用）。
- page adapter：复用 `normalize_legacy_blocks` + `validate_blocks` v2 严格语义，支持 v1/v2 legacy blocks 语义归一（faq/program_path -> feature_list/timeline，确定性 id），拒绝 raw HTML/script/保留路由；保留 `sourceSchema`；renderer key `cms-page`，不新增页面路由/渲染器；legacy CMS 代码未改。
- showcase adapter：只允许 `ShowcaseStore.public_dict` 公开白名单字段，强制 `commercial_availability=not_for_sale`；递归禁止 `owner_product/work_id/revision_id/digest/grant_ref/grant_version/author_subject_id/review_note/evidence/transaction/contributor_subject_ids` 等私密键；`lockedSourceFields` 元数据列出私有来源字段。
- 无 per-kind 表/CRUD：新增 `migrations/018_portal.sql` 仅 3 张通用 shadow ledger 表（`shadow_import_runs`、`shadow_import_items`、`shadow_site_bundles`），承载 checkpoint/映射隔离/站点 bundle；不建 page/showcase 实体表、不新增管理 CRUD 路由。删除计划：R3 切换/对账结束后导出证据即可 drop；回滚：恢复升级前备份或 drop 三表。Portal migration 总数 18（portal），SQLite 总表数 35（含历史备份表/关系/内容信封/shadow ledger）。
- Shadow 默认关闭、不注册公开路由；即使测试显式启用，公开投影只读 pointer/release，shadow importer 不创建任何 pointer/release/binding，因此公开查询为空。

## SH03 只读清点与确定性 Mapping Plan

- 新增 `src/ai_portal/shadow_migration.py` 与 CLI `scripts/shadow_migrate.py`（`plan/apply/reconcile`）。
- 只读源快照：SQLite URI `mode=ro` + `query_only=ON` + 单 `BEGIN`；检查真实列（`PRAGMA table_info` 语义通过 SELECT * 行）并计算 `sourceSnapshot`（含 sites/site_revisions/published_pointers/page_revisions/showcase_listings/media_assets + 列名）；dry-run 不改源/目标文件。
- 确定性映射：page 稳定键 `page-<sha256(site|locale|route)[:16]>`，showcase 稳定键 `showcase-<sha256(site|listingId)[:16]>`；目标 entity id 由既有 `internal_entity_id(owner, kind, locale, stableKey)` 计算；历史 page 版本按版本/内容 digest 顺序映射到同一实体 revision 链；不产生随机 ID。
- 冲突隔离（error codes，不含 PII）：`invalid_route`（非法/保留路由）、`route_collision`（typed/showcase 前缀冲突）、`orphan_page_revision`、`invalid_schema`（page/showcase 严格校验失败）、`media_not_approved`（引用 asset 未批准/无 license）、`site_missing`、showcase `source_unavailable`（blocked，不伪造授权）与 grant 细分原因（`grant_inactive/grant_stale/minor_unapproved/consent_incomplete/review_kind_denied/source_denied`）。
- 计划 JSON 只包含 legacy ID/legacyKeyHash/stableKey/targetEntityId/sourceDigest/payloadDigest/counts/errorCodes/planHash/bundleDigest；不含标题/正文/创建者/私有来源字段。

## SH04 Page Shadow Import 与站点 Bundle

- 通过既有 `ContentStore.upsert_draft` 写入 `content_entities/content_revisions`（state 保持 `draft`，从不 approve/publish）；root `/` 与嵌套 `/training/ai` 均映射，保留原 SEO、blocks（v1/v2 adapter 后语义一致）、原始 schemaVersion/state/reviewer/publishedAt/configDigest 于 revision 私有 provenance 与 ledger provenance（无来源 reviewer 时保持空，不合成批准）。
- 历史 revision（v6 `/`、v6 `/old`）保留为同实体旧 revision 或隐藏 tombstone；removedRoutes 记录 `/old` 与历史映射。
- Bundle manifest 完整记录 activeRoutes、removedRoutes、精确 legacySiteVersion/configDigest、每路由 stableKey/targetEntityId/targetRevision/sourceDigest/sourceSchema/visibility/releaseId=null，存 `shadow_site_bundles`（与 run 完成同一事务，单行完整 JSON）；`activationBlockedUntilR3=true`，R3 才拥有统一激活/切换。

## SH05 Showcase 投影导入与授权/墓碑

- 仅 published 且通过 `resolve_publishable(public_showcase)` + `assert_showcase_grant`（digest/grant_ref/version/purpose/age/minor/consent/review_kind）的 listing 进入 shadow 公开投影；payload 走严格公开白名单，trusted source 字段仅入私有 ledger provenance。
- source denied/revoked/expired(inactive grant)/minor unapproved/withdrawn 等生成隐藏 tombstone（无 pointer/release，仍记录来源 provenance/error code）；source unavailable 为 `blocked`（不写入 content 实体/revision，不伪造授权）；quarantine 不创建内容。
- `/works`、`/u`、`/org`、`/market` 与 org hall/profile 路由、cursor/budget 行为保持不变（`showcase_routes.py/showcase_store.py` 未修改）。

## SH06 事务/幂等/恢复/漂移/备份

- Apply：`BEGIN IMMEDIATE` 内按 bounded batch 写内容信封 + ledger + checkpoint；batch 内任一失败整批回滚，不留 orphan；完成后在同一事务写 bundle 并置 run completed。
- 幂等：同一 plan hash 重放已完成 run 返回 `already_applied`（不再增实体/revision）；部分运行可从 ledger checkpoint 继续，重复项跳过。
- 漂移/冲突：sourceSnapshot/schema/payload/visibility/action 在 apply 前重新派生对比（writer lock 之外）；source 改动 -> `source_drift`，showcase 授权变化 -> `grant_drift`，fresh target baseline 被外部修改 -> `target_drift`，均 `wrote=false` 不覆盖。
- 故障恢复测试：SQLite trigger 在 batch2 注入失败 -> `failed/write_failed`、checkpoint=2、仅 batch1 已提交、无 bundle/无 fault batch orphan；移除 trigger 后 `resumed` 完成 checkpoint=9，最终 8 实体/9 revision、无重复。
- 备份恢复：完成后 SQLite backup 到 restored copy，reconcile 的 status/itemsDigest/bundleDigest/content counts/checkpoint 一致且 `PRAGMA integrity_check=ok`；源文件字节 SHA-256 前后不变，legacy `PortalStore.published_site` 仍提供原内容。

## SH07 Comparator 与 128 路由 fixture 对比

- 新增 `src/ai_portal/shadow_parity.py`：
  - `compare_shadow_pages`：只读源/目标，比较 activeRoutes/removedRoutes 集合、每路由 normalized SEO+blocks 语义 payload 与禁止公开 shadow pointer；fixture 结果 `PASS_FIXTURE`：legacyActiveRoutes=2、shadowActiveRoutes=2、matchedRoutes=2、rootPresent=true、nestedRoutes=1、removedRoutes=1、mismatches=0、publicShadowPointers=0。
  - `compare_shadow_showcase`：比较 legacy 已授权公开 listing 与 shadow import 公开投影、墓碑/blocked/quarantine 计数与无公开泄漏；fixture `PASS_FIXTURE`：legacyAuthorizedPublic=1、shadowPublic=1、tombstones=4、blocked=0、quarantined=0、mismatches=0。
  - 合成 128 路由 fixture 矩阵：8 sites × 16 routes（root + 15 nested）=128，逐 site 隔离 target plan/apply/compare，合计 matchedRoutes=128、mismatches=0、每站 rootPresent=true、publicShadowPointers=0。
- 仍缺：同 SHA 真实 005R5A 浏览器/移动端/128 路由截图、TLS/浏览器证据、负向角色/host/locale 全矩阵（SH-C30/C33 NOT_RUN，SH-C37 BLOCKED）；不冒充已经完成。

## 代表性 fixture 摘要（已去标识，仅 counts/hashes/IDs）

- 单站 fixture plan：`planHash=sha256:5186d0059e468bb099f3705d34b74f77f00fb7a38c26e4c7dedc8ef2d79691b6`，`sourceSnapshot=sha256:a53ce6ff92ba272f2acacb99c8a0bec2b7882a5b2e1a4fd566cc5bf8d5c99029`，`targetBaseline=sha256:834fceab8b95dc41195498fe51012d90b21db4070fd77be20140d539e5a2b5bc`，`schemaDigest=sha256:c6cced704bf1713989deee6a70e2516d8606a37a8df5ffcd9bc6dc707ebe38e4`，`bundleDigest=sha256:ebaae2b045aa17be398d0fa357c7095c8585dc7978ecf236e802ca1a354806de`。
- counts：pages=3、pageVersions=4、showcases=5、shadow=3、hidden=6、imported=3、tombstones=6、blocked=0、quarantined=0、revisions=9、removedRoutes=1；errorCodes：`grant_inactive=1, minor_unapproved=1, source_denied=1, state_withdrawn=1`。
- apply：runId `shr_5586ee2c1abda727`，checkpoint=9，ledger items=9，shadowPointers/Releases/Bindings 均为 0。
- reconcile：completed、checkpoint=9、totalItems=9、content entities=8/revisions=9、noPublicShadow=true、publicPointers/Releases/Bindings=0、`itemsDigest=sha256:35d8d4db63d6013d06cc89ae23309d632368e9027f55d741cad50720e0637334`；reconcile.bundleDigest 为 bundle ledger 索引摘要 `sha256:f3a51277dbbcd46f17e1dc6a60ac55c981e0b3eac82b8943b42b9394481cb8ac`，manifest bundleDigest 存于每行/plan。
- Shadow showcase 结果：PASS_FIXTURE；target 公开 HTTP 对 page/showcase/article 未知路由返回 404；默认 shadow flags off。

## 验证命令与结果

- `pytest tests/test_006b01r2a_manifest_safety.py tests/test_006b01r2a_shadow.py -q` → **10 passed**（manifest 3 + shadow 7；shadow 单独重跑 7 passed 19.79s）。
- `pytest tests/test_006b01r2a_shadow.py::test_006b01r2a_sh03_quarantine_reserved_route_invalid_schema_media_and_missing_site -q` → 1 passed。
- `pytest tests/test_006b01r1_contracts.py tests/test_006b01r2_contracts.py tests/test_006b01_contracts.py tests/test_006b01r1_kernel.py tests/test_006b01r2_manifest.py -q` → **13 passed**（125.26s；含更新后的 R1/R2 kernel/manifest 断言）。
- `pytest tests/test_006b01r2_migration.py tests/test_006b01_inventory.py tests/test_005r5.py::test_012_migration_drill... tests/test_006a_cms.py::test_006a_migration_011_012... tests/test_006a_r3_content_registry.py tests/test_006a_r3_projection_cache.py -q` → **9 passed**（63.14s）。
- `pytest tests/test_006b01r1_projection_safety.py tests/test_006a_showcase.py tests/test_005.py::test_showcase_org_hall_and_profile_grant_recheck tests/test_005r2.py::test_media_refs_must_be_site_owned_approved_and_licensed -q` → **7 passed**（123.68s）。
- `frontend npm run lint`、`npm run build` → 通过。
- wheel 构建（`pip wheel . --no-deps --no-build-isolation`）→ 隔离 target 安装 → 源码树外 `scripts/wheel_smoke.py`：校验 article/page/showcase schema 资源与 registry → **wheel smoke passed**。
- CLI smoke：`python scripts/shadow_migrate.py plan --source-db ... --target-db ... --site ... --out ...`、`apply --expected-hash ... --isolation-marker SHADOW_ISOLATED_COPY --allowed-root ...`、`reconcile --run-id ...` 均成功且仅输出 counts/hashes/IDs。
- 未运行：R2A 新 SHA 的 GitHub CI/全量 pytest/浏览器/TLS/staging/evidence scan、真实 005R5A 128 路由浏览器矩阵、移动端浏览器证明、真实源/PII/生产迁移。

## 逐项验收与历史矩阵

- 本轮 39 项：`tests/acceptance-006b01-r2a.csv`（无 `PASS_REAL`/`PASS_INTEGRATED_SANDBOX`；SH-C01/C02 记录基线 CI 9164e45；SH-C30/C33 NOT_RUN；SH-C37 BLOCKED）。
- 历史矩阵保留并追加 R2A 证据：`tests/acceptance-006b01-r2.csv`（45 行，含 SH00 更新 M-C07/M-C43 CI 与 M-C11/M-C13/M02–M08 新 fixture 证据）、`tests/acceptance-006b01-r1.csv`（39 行）、`tests/acceptance-006b01.csv`（36 行）；历史 notes 不删除。
- R3 A00 回填（保留原记录）：R2A 报告提交后，GitHub Actions run `52554985703`（run #37，head_sha `1ee95810f5460a2a62d73fd66f93f89c4c76b87c`）已 `completed/success`：python（含独立并发 gate、wheel smoke）、frontend、browser（003/005R3/005R5A + evidence scans）、tls、staging 全部成功；矩阵 SH-C37 已由 BLOCKED 回填为 PASS_FIXTURE（testedSha `1ee95810f5460a2a62d73fd66f93f89c4c76b87c`），原 BLOCKED 说明保留；基线 CI 9164e45 仍不与 R2A 新 SHA 混同。

## 显式 R3 门禁与下一阶段

1. 先推送并取得 `aab4bca`（及文档提交）同 SHA 完整 CI（Python 全量 + frontend + 003/005R3/005R5A 浏览器 + TLS + staging + evidence scan）全绿；任何红都停止 shadow 写入。
2. SH-C30/C33：补 host+locale+负向角色矩阵与移动端浏览器/SEO 同 SHA 证据；对真实授权 fixture（仍禁用真实 PII）进行 128 路由浏览器对照。
3. R3：统一发布/激活引擎与站点 bundle all-or-none 激活、冲突处理与回滚演练完成后，才可评估切换；旧 CMS/Showcase 保持唯一写入权威直到批准。
4. 真实数据源授权、owner 签核、生产迁移/切换仍 **NO_GO / BLOCKED_REAL_SOURCE**；AICourse R2 真实招生/PG 闭环独立推进。
