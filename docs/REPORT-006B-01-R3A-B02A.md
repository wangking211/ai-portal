# REPORT-006B-01-R3A-B02A — CMS Single-Writer Fence & Production Isolation Patch

- 日期：2026-12-30
- 基线：`8ef69ca015eba668bfa1c7d9c7fb18a5a58be873`（`origin/main`）
- 范围：R3A B02A（CMS 单写者事务守卫 + 021 SQLite 触发器 + 生产隔离根拦截）；不替代 R3A 全部 48 项，B02B/B02C/B03–B08 仍待继续
- 环境：本地 Windows / Python 3.12 / 隔离 SQLite fixture；无真实源/生产/PII 操作；生产 NO_GO。

## 已应用内容

- 新增 `src/ai_portal/legacy_writer_guard.py`：
  - `roots_for_scope` 查询失败统一 503 `writer_authority_unavailable`（不再 pass 绕过）；未知 writer_mode 503 `writer_authority_invalid`。
  - `writer_mode_for_scope` 按 `(site_id, locale)` 判定（locale 缺省时查询全 locale，保守取 UNIFIED），不再按更新时间只取最新一条 root。
  - `assert_legacy_writer`：unified scope 下 legacy CMS 写拒绝 409 `legacy_writer_disabled_in_unified_mode`。
  - `assert_no_isolated_roots`：非 test/development 环境下存在任何非 LEGACY root 时 503 `isolated_activation_not_allowed`。
- `portal_store.py`：save_draft/apply_draft_changes/publish/submit_for_review/reject_review/rollback 在写前与 `BEGIN IMMEDIATE` 事务内双重检查 writer guard；rollback 改为显式事务提交/回滚，避免旧写与激活混写。
- `portal_app.py`：
  - 公开请求在非 test/development 环境对受隔离根影响站点/聚合 talent-directory 返回 503 no-store；`/ready` 对异常隔离根不 ready；公开 page/site 读取 `read_public_snapshot` 显式传入 `app_env`；legacy Jinja 在 unified scope 返回 503 `unified_jinja_unavailable` 不回退 legacy。
  - Showcase 旧全局写 gate 保留 409，DB 异常改为 503；legacy CMS 写路由改为统一捕获 `LegacyWriterError` 映射 409/503。
- `unified_activation.py`：`writer_mode_for_site` 委托 scope guard；`read_public_snapshot` 增加 `app_env` 参数，非 test/development 禁止加载 ISOLATED_UNIFIED root（503），历史快照公开读取不因无关 legacy 草稿失效。
- `migrations/021_portal.sql`：9 个 SQLite 事务级触发器，覆盖 `site_revisions` / `page_revisions` / `published_pointers` 的 INSERT/UPDATE/DELETE（含 OR REPLACE、跨 scope UPDATE），按 site_id+locale 判定，未知/非 LEGACY mode fail closed；无新增业务表。
- 测试：`tests/test_006b01r3a_b02a.py`（B02A 核心 fixture）与 B01A 历史测试按预期更新（激活后同 scope legacy SQL 写被 trigger 拒绝）。

## 验证结果

- 包内 `tests/verify_pack.py` → `PASS: 9 triggers, 18 protected DML attempts, independent scopes, two connections, unknown/missing authority, rollback, idempotent migration`
- `pytest tests/test_006b01r3_activation.py tests/test_006b01r3a_b01a.py tests/test_006b01r3a_b01b.py tests/test_006b01r3a_b02a.py -q` → **26 passed**（49.91s）
- `pytest tests/test_006b01r2_migration.py tests/test_006b01r3_contracts.py tests/test_006b01r2a_contracts.py tests/test_006b01r4prep.py -q` → **10 passed**
- 本地 fresh migration：migrations=21、triggers=9、tables=39（无新业务表）；重复 apply_migrations 保持 triggers=9。
- 未运行：全量 pytest、并发 gate、wheel、frontend、browser/TLS/staging；B02A-09 同 SHA CI 未观察，保持 BLOCKED。

## 验收与边界

- B02A-01/02/03/04/05/06/08/10/12：本地隔离 fixture 证据通过（迁移/触发器、legacy 写 409、scope 隔离、跨 scope DML、事务锁竞争由 guard/trigger 保障、LEGACY 回滚恢复写、B01A/B01B 回归）。
- B02A-07/11：代码路径与 `read_public_snapshot(app_env=...)` 负测通过；受隔离根影响的 staging/production HTTP 全路由、Next public API、203/503/no-store 与真实浏览器渲染未在本窗口完整执行，保持 BLOCKED/NOT_RUN。
- B02A-09：BLOCKED（同 SHA 完整 CI 未观察）。
- 本补丁不覆盖共享媒体/作品/Showcase 授权（B02B）、typed content 站点/语言/组织写权限（B02C）、B03 缓存与公开读取版本一致、B04 UI/SEO 浏览器闭环、B05 rollback epoch、B06–B08；R4-PREP 仍未批准，生产 NO_GO，真实源 BLOCKED_REAL_SOURCE。
