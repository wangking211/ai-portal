# REPORT-006B-01-R2 — Migration Gate Recovery 与 Page/Showcase Shadow（阶段报告）

- 日期：2026-12-29
- 任务包：`AP-PORTAL-006B-01-R2_Migration_Gate_and_Page_Showcase_Shadow_TaskPack_V1.0.zip`
- 基线：`ed2535d7900317dc9a92d25d36eab251e35cdfbf`（`origin/main`）
- 本轮提交：`08f6ca1`（M00 迁移演练修复 + M01 resolved pinned dependency manifest + 017 迁移 + 迁移/manifest 测试）、`b86698162c022653250c42ed3c04a2f98028b09c`（M01 faculty grant 撤权/过期回滚拒绝测试），本报告/验收矩阵/合同测试为后续文档提交。
- 环境：本地 Windows / Python 3.12 / Node 24 / 隔离 SQLite 合成数据；未连接真实源或生产环境；真实源授权保持 `BLOCKED_REAL_SOURCE`；AICourse R2 真实招生/PG 闭环仍独立阻断。
- 生产状态：**NO_GO**；未执行任何 page/showcase shadow 写入、双写、切换、删表、生产迁移或 flags/DNS 变更。

## PR0 / M00：迁移门禁修复

- 复现两个失败（修复前本地）：
  - `tests/test_005r5.py::test_012_migration_drill_backs_up_upgrades_and_restores_011`：`dataUnchanged == False`；
  - `tests/test_006a_cms.py::test_006a_migration_011_012_rehearsal_and_restore`：脚本 exit 1。
- 根因：`scripts/migration_drill_012.py` 调用 `apply_migrations(all pending)`，在 016 追加 `content_revisions.schema_version` 后仍用 `SELECT *` 全列 digest 对比 011→012 数据，新增列导致 digest 变化；并非历史行数据被改写。
- 修复（未跳过、未删除断言）：
  - 011→012 演练改为**精确有界步骤**：新增 `apply_migration_exact(conn, "012_portal.sql")`，只应用 012，不应用 013–017；新增 `digest_columns(conn, pre_columns)` 仅对升级前 schema 列做 digest；
  - 升级后明确记录并断言 `oldColumnsPreserved`（pre columns 完整保留）、`boundedTo012`（无 013+）、索引创建、数据旧列不变、二次 apply 幂等、`integrity_check=ok`；备份恢复后断言 schema/列/digest 与 011 完全一致；
  - 新增 `scripts/migration_drill_012.py` 仍保留原 CLI/报告字段并有测试验证。
- 独立最新路径演练（`tests/test_006b01r2_migration.py`，2 passed）：
  - 011 → latest（012..017）：旧列名必须作为前缀完整保留；仅新增 `content_revisions.schema_version` 及 `content_site_releases.dependency_manifest`；旧列 digest、行数、历史 revision payload/digest 完全不变；新列历史值为 NULL；`content_relations`/lease/attempt 列存在；FK/完整性 ok；二次 apply 幂等；恢复 011 备份无新列且旧 digest 一致；
  - 015 → latest（016/017）：仅新增预期 nullable 列，旧列 digest 不变；
  - 篡改测试：主动修改旧列后同一 digest 对比必然失败，证明 `dataUnchanged` 非空断言。
- 修复后复测：`test_005r5.py::test_012...` 与 `test_006a_cms.py::test_006a_migration_011_012...` **2 passed**。
- 阻断：R2-00 要求的新 SHA 全量 GitHub CI（含 full pytest、browser/TLS/staging）未观察；任务包给出的 CI run `52522774508` 为修复前失败记录（python 286 passed/2 failed/1 skipped），不冒充修复后通过。M-C07 same-SHA CI 保持 BLOCKED。

## PR1 / M01：Resolved Pinned Dependency Manifest（无 shadow 写入）

- 新增 `017_portal.sql`：仅给 `content_site_releases` 增加可空 `dependency_manifest TEXT`，不改历史行；回滚用备份恢复/副本删列。
- `content_store.py`：
  - `_resolved_dependency_manifest(site_id, locale, payload)` 对每个 article `content_ref` 在服务端解析 canonical 目标：同 site owner/platform template、kind 匹配、目标未归档/撤回、must 有已发布 pointer/release；记录精确 `entityId,targetEntityId,kind,locale,blockId,releaseId,revision,schemaVersion,pointerGeneration,revisionDigest,onUnavailable:"omit"`，排序后生成 `sha256` digest；未解析项标记 `resolved:false`；
  - `release_candidate` 将 resolved manifest 放入 `bound`，参与 `candidateDigest`；目标在 review 后被重新发布时，`publish_binding` 在事务内重新计算 manifest/digest，旧 candidateDigest 返回 409；
  - 发布时将 manifest JSON 存入 `content_site_releases.dependency_manifest`；`release_dependency_manifest()` 供读取；
  - `_assert_article_manifest_current` 在回滚时校验 manifest 中 pinned target 当前 releaseId 仍匹配、未撤回/归档/下架，且依赖未变更；不再静默接受最新目标；无 manifest 的历史 release 回退到原 live 校验。
- `content_public.resolve_article_item`：
  - 文章公开读取使用该 release 的 pinned manifest；仅当目标当前发布 releaseId 等于 pinned releaseId 且通过当前授权/发布检查时解析；目标被替换为新 release、下架、撤权时省略该 block，不静默替换最新版本、不泄露标题；旧 release 无 manifest 时保留原有兼容解析（不会影响已有文章）。
- 测试 `tests/test_006b01r2_manifest.py`（3 passed）：
  - manifest 具备 schemaVersion/siteId/locale/pinned 精确字段与 digest；发布后数据库 release manifest 与 candidate 一致；
  - 目标课程重新发布后旧 candidate 发布 409，重新审阅后新 candidate 成功；
  - pinned 目标被替换为 rev2 后公开文章省略 block，不显示 v2 也不显示旧 v1；文章 rev2 发布后回滚到 pin rev1 的 release 被 409 拒绝；目标撤回后公开文章立即省略 block 且 title 不泄露；
  - 回滚不会复活已撤回/被替换依赖；
  - 新增 faculty grant 撤权/过期回滚测试：公开 list/detail 立即隐藏；revision 2 发布后在 grant 撤权或过期时回滚 revision 1 均 409；grant 恢复后回滚成功且公开读取 revision 1。
- 其他：M01 的 `live_query` 显式动态列表块/查询策略与 page/showcase 引用尚未实现（M-C11 NOT_RUN）；faculty grant 过期/撤权隐藏由 R1 `test_006b01r1_projection_safety.py` 与本轮新增回滚测试覆盖；graph cycle/cross-org 拒绝由 R1 kernel/relation security 测试覆盖。

## M02–M09（未执行 / 阻断）

- 按任务包门禁：M00 需 fresh 同 SHA 全量 CI 通过后才进入迁移写入；当前无法观察同 SHA CI，因此**未执行** page/showcase shadow importer、mapping 落库、批量 shadow 写入、公共 shadow 切换或 parity 浏览器闭环。
- M02（page/showcase 严格 schema/legacy adapter 完整 dispatch）：未新增 page/showcase registry/validator（当前仅 R1 article）；NOT_RUN。
- M03（三栈完整只读 inventory + stable mapping + conflict/quarantine）：R1 已提供只读 inventory 基础（`scripts/content_inventory.py` 的 `mode=ro` 快照、`contentRevisions`/`releasePointers` 等 digest，由 R1 `tests/test_006b01_inventory.py` 覆盖），但 R2 未新增 grants/site config 完整三栈只读清点，也未实现 page/showcase canonical mapping 与冲突隔离；M-C18/M-C19/M-C20 均为 NOT_RUN。
- M04 page shadow import、M05 showcase shadow import、M06 plan/apply/checkpoint/source drift、M07 128 路由 shadow parity/mobile、M08 reconcile/restore/single-writer、M09 最终同 SHA CI/矩阵回写：均 **NOT_RUN / BLOCKED**（当前不切换、不双写，旧 CMS/showcase 仍为唯一写权威）。
- 旧表、旧 API、域名、路由、站点级发布原子性未改动；未删除任何表/历史数据；未触碰生产 flags/DNS/DB。

## 验证命令与结果

- 修复前复现：`pytest tests/test_005r5.py::test_012_migration_drill... tests/test_006a_cms.py::test_006a_migration_011_012...` → 2 failed（已记录，不删不改）。
- 修复后：同两项 → **2 passed**。
- `pytest tests/test_006b01r2_migration.py` → **2 passed**（精确 011→012、篡改失败、011→latest、015→latest、恢复）。
- `pytest tests/test_006b01r2_manifest.py` → **3 passed**（resolved manifest、stale candidate 409、pinned 不静默替换、rollback revalidation、withdraw hide、faculty grant 撤权/过期回滚拒绝）。
- 最终组合：`pytest tests/test_006b01r2_migration.py tests/test_006b01r2_manifest.py tests/test_006b01r1_kernel.py tests/test_006b01r1_contracts.py tests/test_006b01r1_projection_safety.py tests/test_006b01r1_related_sites.py tests/test_005r5.py::test_012_migration_drill_backs_up_upgrades_and_restores_011 tests/test_006a_cms.py::test_006a_migration_011_012_rehearsal_and_restore` → **17 passed**（144.69s）。
- 旧 CMS/legacy 回归：`pytest tests/test_005.py::test_content_ref_requires_pinned_published_revision tests/test_006a_cms.py` → **5 passed**（49.86s）。
- `pytest tests/test_006b01r2_contracts.py` → 见本报告文档提交后的最终验证（合同测试校验示例、017 仅 additive ALTER、45 行矩阵、R1 39 行/原 36 行历史保留与报告字段）。
- 未运行：新 SHA 全量 pytest/CI、同 SHA browser/TLS/staging、真实源/真实 PII/生产迁移；R2 AICourse 真实闭环独立阻塞。

## 逐项验收

- `tests/acceptance-006b01-r2.csv`（45 行，逐项如实标注 M00/M01 fixture 证据与 M02–M09 NOT_RUN/BLOCKED；无 `PASS_REAL`/`PASS_INTEGRATED_SANDBOX`）。
- 历史 `tests/acceptance-006b01-r1.csv`（39 行）与 `tests/acceptance-006b01.csv`（36 行）保留不删；新增 R2 证据仅在相关行追加说明，不覆盖历史状态/证据。

## 下一阶段建议（R2 之后）

1. 取得并确认修复后同 SHA 完整 CI（Python full tests、frontend build、003/005R3/005R5A、TLS、staging、evidence scans）后，才开启 M02/M03。
2. 在隔离备份副本实现 page/showcase strict registry/schema 与 canonical mapping，先 dry-run/plan，不写生产、不双写。
3. M04–M08 shadow import/parity/reconcile/restore 按计划推进，旧编辑器保持唯一写权威，直到 R3 独立发布引擎批准切换。
