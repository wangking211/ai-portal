# REPORT-006B-01-R3A-B02B1 — Showcase Scope Writer & Safety Withdrawal

- 日期：2026-12-30
- 基线：`fabca4a331a83e6575538b417fcb303d8478ca56`（`origin/main`，hardening 文档提交）
- 任务包：`AP-PORTAL-006B-01-R3A-B02B1_Showcase_Scope_Writer_and_Safety_Withdrawal_Patch_V1.0.zip`
- 环境：本地 Windows / Python 3.12 / 隔离 SQLite 合成 fixture、FastAPI TestClient 与 MemoryShowcaseSource；无真实源、真实 PII、生产或迁移 cutover 操作。
- 边界：生产仍 `NO_GO`；真实源仍 `BLOCKED_REAL_SOURCE`；R4-PREP 仍为未批准规划清单；本补丁不替代 B02B2/B02C/B03–B08。

## 任务包核对与实施

- 任务包 7 个文件 `SHA256SUMS` 本地逐项校验 `ALL_OK`；任务包 `tests/verify_pack.py` 在本机运行 `PASS: 3 triggers, 13 blocked mutations, independent site write, withdrawal across unified/unknown authority, rollback non-resurrection, REPLACE defense`。
- 在 `fabca4a` 上执行 `git apply --check` 与 `git apply` 成功；按包交付新迁移 `src/ai_portal/migrations/022_portal.sql` 与测试 `tests/test_006b01r3a_b02b1.py`（测试按 hardening 后的 fail-closed `app_env` 合同显式传 `test`，并扩展为 6 个产品回归测试）。
- 未新增业务表、未改 legacy CMS 写路径、未改 021 触发器；migration 022 仅新增 3 个 `showcase_listings` 触发器（site-wide writer fence + terminal withdrawn 防护）。

### 代码变更

1. **Showcase 站点级单写者 fence**
   - `showcase_store.py`：`create_draft` / 非撤回 `transition` 在 `BEGIN IMMEDIATE` 事务内调用 `_assert_writer(site_id)`；因 `showcase_listings` 无 locale，任一 locale unified root 即冻结该站点正常旧写（409）；未知 writer_mode/DB 错误 fail closed 503。
   - `022_portal.sql` 三触发器在 DB 边界阻止 unified 站点 INSERT/UPDATE/DELETE，以及已 withdrawn 行的任何改写、删除、OR REPLACE 重建与跨 slug/work 复用；仅允许精确的安全撤回形状（`state='withdrawn'`、`published_at IS NULL`、`edit_version = OLD.edit_version + 1` 且其他业务字段不变）。
   - `portal_app.py` 移除 middleware 中基于全库任意 unified root 的粗粒度 `/api/workspace/works`、`/api/admin/works` 写拦截；改由 store 与触发器按站点判定，保留独立站点正常写入。
2. **安全撤回与事务原子性**
   - `showcase_store.py`：撤回不受 writer fence 阻塞；重复撤回同一已撤回行直接返回原行且不递增 `editVersion`；非撤回行的过期版本返回 409 并回滚。
   - `audit.py`：`write_audit` 增加 `commit=False` 内部模式；`ShowcaseStore.transition` 接受 `audit` 并在同一事务内写审计后提交，审计写入失败会回滚整个撤回，重试不会绕过。
   - `showcase_routes.py`：工作台/管理员撤回保留 CSRF、作者身份/租户与 `site.publish` 角色校验；作者按 subject+tenant 校验，允许同租户切换组织后的合法撤回；撤回不要求 showcase feature flag 开启，也不在源不可用时重查源。
   - 工作台新建校验 `site.organization_id == session.organization_id`，拒绝指定同租户其他组织的 siteId。
3. **统一快照可见性与公开边界**
   - `unified_activation.py`：新增 `active_showcase_listing` 与 `showcase_listing_allowlist`；展示要求 manifest/showcaseRef 与 `shadow_import_items` ledger 绑定（run/stableKey/entity/revision/status/action/visibility）、provenance legacyKey 与当前 listing state/edit_version/revision/tenant/org 匹配、trustedSource 固定源身份匹配、release 行存在且可见/未撤销/实体/站点/语言/revision 匹配。
   - `verify_showcase_refs` 接入撤回否决；撤回只动态否决当前 listing，不修改 pinned manifest/release，其他页面仍可用。
   - `showcase_routes.py`：公开作品列表/详情/机构作品/公开个人档案按 allowlist + 实时源授权（purpose/digest/grant_ref/grant_version/tenant/owner/work/revision）+ 当前 listing state/edit_version 重查；统一模式隐藏未入 manifest 的 legacy listing，个人档案无可见作品时 404；404/503 均 no-store。
   - `portal_app.py`：sitemap 仅包含当前可见作品并二次核对状态；`/media/{asset_id}` 对绑定为 Showcase 预览的媒体增加 allowlist/源授权/当前 listing/页面引用检查，隐藏或撤回作品的预览图不再匿名可读。
4. **迁移与 wheel smoke**
   - `scripts/wheel_smoke.py` 更新断言：22 条 migration（含 022）、12 个 `r3a_%` 触发器（含 3 个 showcase 触发器）、39 张表、重复 `apply_migrations` 幂等。
   - `tests/test_006b01r3a_b02a.py` 更新总数断言为 12 triggers / 22 migrations。

## B02B1 验收结果

| 编号 | 状态 | 说明 |
|---|---|---|
| B02B1-01 | PASS_FIXTURE | 021→022 升级、fresh、重复迁移、旧数据逐列不变、39 表/22 migrations/12 triggers、REPLACE/UPDATE OR REPLACE 防护；wheel 本地 smoke 通过 |
| B02B1-02 | PASS_FIXTURE | 站点级 unified 冻结、A/en legacy 仍 409、独立站点正常写、unknown authority 503、DB 错误 503 |
| B02B1-03 | PASS_FIXTURE | 作者/管理员撤回、CSRF/角色/作者校验、flag off/source unavailable/isolated root 均可安全撤回 |
| B02B1-04 | PASS_FIXTURE | 双站双租户真实 HTTP、跨组织 siteId 拒绝、tenantadmin 切换组织后合法撤回 |
| B02B1-05 | PASS_FIXTURE | manifest/ledger/版本/源身份/release 绑定、未入清单 legacy listing 不展示、撤回不改快照且其他页面可用 |
| B02B1-06 | PARTIAL_FIXTURE | 列表/详情/HEAD/机构/个人档案/sitemap/预览媒体在源撤权、版本/digest/minor/team/review_kind 变化与源不可用下不泄露；未验证生产 CDN、外部搜索索引和 Next 静态预览页浏览器行为 |
| B02B1-07 | PASS_FIXTURE | 重复撤回幂等、stale 409 重试、撤回后 terminal 防复活、rollback 后其他站点仍可写 |
| B02B1-08 | PASS_FIXTURE | 两连接锁竞争、旧写先提交导致 stale candidate source_drift、撤回与下一次激活竞争无复活 |
| B02B1-09 | PASS_FIXTURE | R3/B01A/B01B/B02A 历史回归通过；旧 unified snapshot 与 legacy rollback 不复活 withdrawn 行 |
| B02B1-10 | PASS_CI | GitHub Actions run #46（`52710523513`，head `1ef4d90`）python/frontend/browser/tls/staging 五个 job 全部 success；python job 执行全量 pytest + atomic + wheel smoke；browser job 仅运行既有 003/005R3/005R5A，**不含 B02B1 专项浏览器场景** |
| B02B1-11 | PASS_FIXTURE | 审计失败时撤回事务回滚、重试成功；审计无 digest/grantRef/workId/密码/token；403/404/409/503 与 no-store 覆盖 |
| B02B1-12 | BLOCKED_REAL_SOURCE | 仅 MemoryShowcaseSource 与现有 HttpShowcaseSource 代码合同；未接入真实 AICourse/Career Platform 源与真实授权契约；未新增学习成果库 |

矩阵文件：`tests/acceptance-006b01-r3a-b02b1.csv`（12 行，状态与上表一致）。

## 本地验证记录

- 任务包 `verify_pack.py`：PASS（3 triggers、13 blocked mutations、independent site write、withdrawal across unified/unknown authority、rollback non-resurrection、REPLACE defense）。
- `pytest tests/test_006b01r3a_b02b1.py -q` → **6 passed**（51.03s）。
- `pytest tests/test_006b01r3_activation.py tests/test_006b01r3a_b01a.py tests/test_006b01r3a_b01b.py tests/test_006b01r3a_b02a.py tests/test_006b01r3a_b02b1.py tests/test_006b01r3a_hardening.py tests/test_006b01r3_contracts.py tests/test_006b01r2_migration.py tests/test_006b01r2a_contracts.py tests/test_006b01r4prep.py -q` → **52 passed, 1 skipped**（104.16s；skip 为 Windows 无创建 symlink 权限的既有 hardening 测试）。
- `pytest tests/test_006a_showcase.py tests/test_innovation_ap01.py -q` → **10 passed**（108.63s），既有 Showcase/Innovation 回归通过。
- wheel smoke：本地 `python -m build --wheel` 生成 `ai_portal-0.1.0-py3-none-any.whl`，独立 venv 安装后运行 `scripts/wheel_smoke.py` → `wheel smoke passed`（22 migrations / 12 r3a triggers / 39 tables，重复迁移后保持）。
- 未在本地 300s 窗口内跑完 Windows 全量 pytest（既有 006a 等测试在 Windows 单测即需数分钟）；不将其声称为本地 PASS。同一代码提交 `1ef4d90` 的 GitHub Actions run #46 Python job（Linux）执行全量 pytest + `test_005r4_atomic.py` + dist wheel smoke 并 success，见下节。

## R3A 48 项矩阵更新

- `tests/acceptance-006b01-r3a.csv` 仅更新证据，不将未完成项标 PASS：`R3A-C17` 与 `R3A-C24` 由 `NOT_RUN` 更新为 `PARTIAL_FIXTURE`（仅覆盖 Showcase B02B1 范围）；当前为 22 `PASS_FIXTURE`、2 `PASS_CI`、6 `PARTIAL_FIXTURE`、17 `NOT_RUN`、1 `BLOCKED`。
- `R3A-C41`/`C47` 仍因无 R3A 768 双视口专项浏览器证据保持 `BLOCKED`；B02B2/B02C/B03–B08 仍未关闭。

## CI 与后续

- 代码提交 `1ef4d9029b04cb5e23d61ae0b3545bc83b681be6` 推送后，已观察 GitHub Actions run **#46**（`52710523513`）：`python` / `frontend` / `browser` / `tls` / `staging` 五个 job 全部 `success`（2026-12-30 经 GitHub API 复核）。其中 python job 运行全量 pytest、`tests/test_005r4_atomic.py` 与 dist wheel smoke；browser job 仍只运行既有 003/005R3/005R5A 套件，**无 B02B1 专项浏览器观测**，因此 B02B1-06 保持 `PARTIAL_FIXTURE`，R3A-C41/C47 保持未完成/`BLOCKED`。
- 本次仅回填报告与验收 CSV 的文档提交不修改源码/测试/迁移；CI 证据归属上述代码提交 `1ef4d90`，不把后续文档提交的未观察结果写成 `PASS_CI`。
- 任务包已知限制保持并记录：现有 Showcase 表无 locale，公开 allowlist 按 host binding locale（语言对齐/hreflang/SEO/缓存由 B03/B04 继续）；withdrawn 行当前保守永久禁止修改/删除/复用（B02B2 需设计最小化 tombstone、合法脱敏/个人信息清理、重授权与新修订发布）；真实上游契约/年龄与监护授权/团队授权/跨站撤回/签名事件待 B02B2 与真实源阶段；B02C/B03/B04/B05/B06/B07 继续。
- R4-PREP 归档未改动（`content/006b01-r4-prep/SHA256SUMS` 11 项本地校验无差异）；未触碰真实源、未部署生产、未执行生产迁移/cutover/DNS/flag。
