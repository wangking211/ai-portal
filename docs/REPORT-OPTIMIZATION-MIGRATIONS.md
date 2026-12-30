# REPORT-OPTIMIZATION-MIGRATIONS — Migration Checksums, Atomic Ledger & Concurrent Startup

- 日期：2026-12-30
- 基线：`502d373`（`origin/main`，B02B2B1 文档提交；代码基线 `7b4179a`）
- 范围：按优化分析 P0 第 1 项，先加固 SQLite 迁移执行器与并发首次打开；不改 SQL 迁移文件字节、不加业务表/新迁移、不改 R3A 安全 gate 语义。
- 环境：本地 Windows / Python 3.12 / 隔离 SQLite fixture；未触碰真实源、生产配置/数据、R4-PREP 归档。

## 实施内容（`src/ai_portal/db.py`）

1. **迁移 checksum 与旧账本兼容**
   - `schema_migrations` 增加 `checksum TEXT` 列（仅元数据列，无业务表/迁移编号变化）。
   - 每个迁移文件记录 SHA-256；已应用迁移文件内容与记录不一致时抛出 `MigrationChecksumError`，拒绝启动。
   - 旧数据库账本行（`checksum IS NULL`）首次运行时按当前文件绑定 checksum（TOFU 兼容旧版本升级）；之后任何文件改动都会拒绝。
2. **迁移 DDL 与账本写入同一事务**
   - 新增 `_wrapped_migration_sql`：剥离历史迁移文件顶层的 `BEGIN IMMEDIATE`/`COMMIT`，将迁移正文与 `INSERT INTO schema_migrations(...)` 包裹在同一 SQLite 事务内执行；迁移中途失败会回滚已执行 DDL 且不写入账本行，不再出现“部分 schema 已存在但未记账”或“记账成功但语句失败”的状态。
   - 失败时显式 rollback，避免 Python sqlite3 `executescript` 留下未结束事务；移除原先对 `duplicate column` 的静默吞错（改为真实失败回滚）。
   - 迁移文件本身未改字节：仍为 23 条 portal migrations、40 张表、14 个 `r3a_%` 触发器。
3. **并发启动串行化与 WAL 打开重试**
   - 使用已有 `ProcessFileLock` 对数据库文件旁路锁（临时 `.lock` 文件，不改变 SQLite 数据）串行化多线程/多进程迁移启动，并在持锁后读取账本，避免并发同时应用同一迁移。
   - `connect()` 设置 WAL 时对 SQLite `database is locked/busy` 做短暂重试（最多约 2 秒退避），避免两个新连接同时首次打开新库时在 `PRAGMA journal_mode = WAL` 上竞争失败。

## 验证结果

- 新增 `tests/test_migration_hardening.py`（4 tests）：
  - `test_apply_migrations_records_checksums_and_legacy_rows_backfill`：旧 `schema_migrations` 无 checksum 的数据库升级后 23 个迁移 checksum 全部写入并匹配文件 SHA-256，重复执行幂等。
  - `test_apply_migrations_rejects_modified_applied_migration`：已应用迁移文件被改动后抛 `MigrationChecksumError` 且不执行新 DDL；恢复原文件后可继续启动。
  - `test_apply_migrations_rolls_back_partial_ddl_and_ledger_on_failure`：迁移第二条语句失败时第一条 CREATE TABLE 与账本行均回滚、连接不残留事务。
  - `test_apply_migrations_serializes_concurrent_startup`：两个连接并发执行迁移均成功，账本只有一条记录。
- `pytest tests/test_migration_hardening.py tests/test_006b01r2_migration.py -q` → **6 passed**（3.40s）。
- R3A 定向回归（14 文件，含 R3/B01A/B01B/B02A/B02B1/B02B2A/B02B2B1/hardening/contracts/r2 migration/r2a contracts/r4prep/migration hardening）→ **74 passed, 1 skipped, 61 subtests passed**（119.76s；skip 为 Windows symlink 权限限制）。
- `python -m compileall -q src tests/test_migration_hardening.py`：通过。
- 本地 wheel 构建 + 独立 venv `scripts/wheel_smoke.py` → **wheel smoke passed**（23 migrations / 40 tables / 14 triggers，重复迁移保持）。
- 本地 Windows 未在 300s 内完成完整 pytest，不声称为本地 PASS。同一代码提交 `56c9b4e7b4ce8d1fa925eef816831abae3b73873` 的 GitHub Actions run **#51**（`52731208835`）的 `python` / `frontend` / `browser` / `tls` / `staging` 五个 job 全部 `success`（2026-12-30 经 GitHub API 复核）；其中 python job 执行全量 pytest、`tests/test_005r4_atomic.py` 与 dist wheel smoke。

## 注意与后续

- 旧账本 checksum 为空时采用首次运行绑定（TOFU）；这是兼容既有已部署数据库的必要过渡。若需要更严格来源证明，后续可结合发布制品 checksum 或签名清单。
- 迁移旁路 `.lock` 文件位于 SQLite 数据库同路径；备份/复制数据目录时应忽略或保留空锁文件，不应将其视为业务数据。
- 后续优化建议保持原顺序：统一审计事务边界 → 公开读取源调用批量/缓存与 Directory 连接池 → 拆分 `portal_app.py`/`content_store.py` 等大模块 → 前端组件拆分与 Python 静态检查。
- 安全 gate 保持：B02B2B2 真实事件入口/授权/清理、B02C、B03–B08、768 双视口浏览器证据均未关闭；生产仍 `NO_GO`，真实源仍 `BLOCKED_REAL_SOURCE`；R4-PREP 归档未改动（提交前复核 SHA256SUMS）。
