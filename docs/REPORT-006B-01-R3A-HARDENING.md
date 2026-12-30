# REPORT-006B-01-R3A-HARDENING — Concurrency, Rollback & Isolation Hardening

- 日期：2026-12-30
- 基线：`162dfc2123b5cc0b5e505e8c0b79fcb24a79ec2e`（`origin/main`，R3A-B02A 提交）
- 范围：针对只读审计发现的高优先级正确性/并发/回滚/隔离问题进行 hardening；不替代 R3A 全部 48 项，B02B/B02C/B03–B08 仍待继续。
- 环境：本地 Windows / Python 3.12 / 隔离 SQLite 合成 fixture 与 FastAPI TestClient；无真实源、真实 PII、生产或迁移 cutover 操作；生产仍 `NO_GO`，真实源仍 `BLOCKED_REAL_SOURCE`。

## 已实施修复

1. **移除 activation/公开读取对进程全局 shadow 开关的修改**
   - `content_registry.validate_payload` / `validate_custom_payload` 增加显式 `allow_shadow=True` 校验入口；page/showcase 可在不改变全局注册状态的情况下校验。
   - `unified_activation.py` 删除 `_shadow_validation` 上下文及全局 `register_fixture_shadow_content` 切换，改用显式 `allow_shadow=True`；同时移除只包裹 SQL SELECT 的无意义 `_shadow_validation` 块，避免并发读写共享全局状态导致 `unsupported content type`。
   - `shadow_migration.py` 的 `shadow_registration()` 与 `apply_shadow_plan` 改为带 `threading.RLock` 的引用计数注册/恢复；并发或嵌套 shadow 导入在最后一个退出前不会注销类型。

2. **rollback dirty guard 改为确定性内容状态 digest**
   - prepare 生成 manifest 时写入 `contentStateDigest`（scope 内 `content_entities` 与 `content_revisions` 的确定性 sha256）。
   - rollback 到 LEGACY 时先在 manifest 中读取并比较该 digest；内容被新建/修订/归档/状态转换即拒绝 `unified_edits_present_manual_reconcile_required`，不再依赖 SQLite `julianday` 浮点比较。
   - 对旧 activation（manifest 无 digest）回退为 Python `datetime.fromisoformat` 精确比较 revisions/entities 时间戳，避免 1 微秒级同时间戳编辑漏检。

3. **收紧 rollback 幂等指纹**
   - 除 prior target（LEGACY 或具体 prior activation）外，同时绑定 `actor`、`expected_generation`（对应写入 generation = expected+1）、`reason`；scope key 包含 site/locale/tenant/org。任一字段不一致返回 409 `idempotency_conflict`，不新增 activation。
   - `rollback` 到 prior unified activation 时对 prior manifest 使用 `require_releases=True` 校验。

4. **隔离路径与环境默认值 fail-closed**
   - `_isolated_db_path` 在 `resolve()` 前检查原始路径及 allowed root 下 lexically 展开的各级路径组件是否为 symlink，命中返回 `symlink_rejected`；随后再做 resolve、allowed root、文件名、存在性与硬链接检查。
   - `prepare_candidate` / `review_candidate` / `activate_candidate` / `rollback_activation` / `read_public_snapshot` 的 `app_env` 默认值由 `"test"` 改为 `"production"`；省略环境不再隐式进入测试隔离分支。
   - 仓库测试调用显式传入 `app_env="test"`；生产 HTTP 调用继续传 `settings.app_env`。

5. **公开快照 release 必填与完整匹配**
   - `_validate_activation_manifest(..., require_releases=True)` 用于 `read_public_snapshot` 与 rollback-to-prior；缺失 release 行、或 release 被撤销/不可见/实体、站点、语言、revision 不匹配均 fail closed（公开读取映射 503 `activation_manifest_invalid`）。
   - `resolve_public_page` 同步校验 release 的 site/locale/entity/revision/visible/revoked。

6. **事务清理与路由映射整理**
   - `prepare_candidate` 在任意异常路径 rollback 后再抛出，`finally` 关闭连接，避免失败事务残留。
   - `_validate_page_payload` 移除未使用参数；`activation_routes.py` 用 `command_response` 统一 CLI 命令响应与 `ActivationError`/SQLite 503 映射，错误保持 no-store。
   - `migrations/021_portal.sql` 未改动；R4-PREP 归档未改动（`content/006b01-r4-prep/SHA256SUMS` 11 项本地校验无差异）。

## 测试与本地证据

- `pytest tests/test_006b01r3_activation.py tests/test_006b01r3a_b01a.py tests/test_006b01r3a_b01b.py tests/test_006b01r3a_b02a.py tests/test_006b01r3a_hardening.py tests/test_006b01r3_contracts.py tests/test_006b01r2_migration.py tests/test_006b01r2a_contracts.py tests/test_006b01r4prep.py -q` → **46 passed, 1 skipped**（56.14s）。
- `pytest tests/test_006b01r1_kernel.py tests/test_006b01r2a_manifest_safety.py tests/test_006b01r2a_shadow.py tests/test_optimization.py -q` → **19 passed**（248.50s），覆盖 content registry / shadow 迁移与既有优化回归。
- wheel smoke：本地 `python -m build --wheel` 后在独立 venv 安装并运行 `scripts/wheel_smoke.py` → `wheel smoke passed`（临时库断言 21 条 migration、39 张表、9 个 r3a 触发器，重复 `apply_migrations` 后保持；并执行并发写入锁 smoke）。
- 全量 `python -m pytest -q`：本地 Windows 351 项在 300s 窗口内未跑完（仅约 47 项，部分既有 005 系列单测在 Windows 上即需数分钟），未将其声称为本地 PASS；同一提交 `93674ed` 的 GitHub Actions run #44 Python job（Linux）执行全量 pytest + `test_005r4_atomic.py` + wheel smoke 并 success，见下节。
- 新增 `tests/test_006b01r3a_hardening.py`：
  - 显式 `allow_shadow` 校验且不切换全局状态；并发/嵌套 `shadow_registration()` 引用计数直到最后退出才恢复；
  - 公开快照校验记录调用时全局状态始终为关闭且显式传 `allow_shadow=True`；
  - 省略 `app_env` 时 prepare 与 public snapshot 均 fail closed；
  - 同时间戳 unified 编辑使直接 LEGACY rollback 被拒绝；
  - 旧 manifest 无 `contentStateDigest` 时 1 微秒后编辑经精确 datetime 回退仍被拒绝；
  - rollback 幂等对 actor/reason/expected_generation/prior target 冲突返回 409，activation 数不增长；
  - 缺失 release 行使 public snapshot 返回 503；
  - 文件 symlink 与目录内 symlink 路径均 `symlink_rejected`（Windows 无创建 symlink 权限时该测试按预期 skip）。
- `tests/test_006b01r3a_b02a.py` 扩展：21 migrations/9 个 r3a 触发器、重复 migration、18 条受保护 DML（三表 INSERT/UPDATE/DELETE/INSERT OR REPLACE/跨 scope UPDATE）、独立站点/语言可写、未知/缺失 authority fail closed、两连接 writer lock 与提交后 trigger 可见性、LEGACY 恢复。
- `scripts/wheel_smoke.py` 扩展：wheel 临时库重复 `apply_migrations` 后断言 `021_portal.sql`、21 条 migration、39 张表、9 个 r3a 触发器。
- `tests/acceptance-006b01-r3a.csv`：48 项独立 R3A 验收清单，hardening 提交时状态：22 `PASS_FIXTURE`、2 `PASS_CI`、4 `PARTIAL_FIXTURE`、19 `NOT_RUN`、1 `BLOCKED`；不把部分补丁或未跑项目标成 PASS，且 `PASS_CI` 仅指现有 CI 五 job 在同 SHA 通过，不含 R3A 768 专项浏览器证据。（后续 B02B1 更新见 `REPORT-006B-01-R3A-B02B1.md`。）

## 历史 CI 状态更正

- 既有 B01A/B01B/B02A 报告中的“同 SHA CI 未观察/BLOCKED”已按 GitHub API 实际观察更新：
  - #41 `52666996386`（`352ecc8`）、#42 `52670493141`（`8ef69ca`）、#43 `52672788801`（`162dfc2`）的 python/frontend/browser/tls/staging 五个 job 均为 `success`。
  - 现有 browser job 只运行 003/005R3/005R5A 套件，**没有 R3A 768 双视口专项观测**；因此不能把现有 CI 全绿写成 R3A 全部 48 项通过。
- 本 hardening 代码提交 `93674ed42ef5ed7228fbc11cdb5fb700f5df0b1e` 推送后，已观察 GitHub Actions run **#44**（`52697931368`）：python / frontend / tls / staging / browser 五个 job 全部 `success`（2026-12-30 经 GitHub API 复核）。其中 python job 运行全量 pytest、`tests/test_005r4_atomic.py` 与 dist wheel smoke；browser job 仍只运行既有 003/005R3/005R5A 套件，**无 R3A 768 双视口专项观测**，因此 `R3A-C47` 保持 `BLOCKED`。
- 本次仅补充报告与验收 CSV 的文档提交不修改源码/测试；CI 证据归属上述代码提交 `93674ed`，不把后续文档提交的未观察结果写成 `PASS_CI`。

## 验收边界与后续

- R3A 仍未整体完成：B02B 共享媒体/Showcase 授权、B02C typed content 站点/语言/组织写权限、B03 缓存与公开版本一致、B04 snapshots/SEO/cache、B05 完整 rollback epoch、B06 CMS Studio UI、B07 768 双视口浏览器、B08 同 SHA 专项证据均待继续。
- B02A-07/11 仍只有代码路径与负测，未执行 staging/production 全路由 HTTP/Next/浏览器观测。
- R4-PREP 门禁保持：G0 `BLOCKED_R3A`、G1 `REVIEW_REQUIRED`、G2 `BLOCKED_REAL_SOURCE`、G3 `BLOCKED`、G4/G5 `NO_GO`；无真实内容审批、导入或发布。
- 暂缓并记录为后续任务（本轮不扩大改动）：拆分 `portal_app.py` / `content_routes.py` / `unified_activation.py` / `content_store.py`、迁移 checksum/事务机制改造、公开 manifest N+1 批量读取优化、更广的全仓写路径清点。
