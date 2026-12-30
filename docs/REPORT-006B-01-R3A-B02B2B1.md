# REPORT-006B-01-R3A-B02B2B1 — Cross-Site Revocation, Atomic Inbox & Replay Fence

- 日期：2026-12-30
- 基线：`d1f94adf81f45df535564d8f62ca6ed1d3ef9542`（B02B2A，`origin/main`；B02B2A GitHub Actions run #48 `52719683425` 五 job success）
- 任务包：`AP-PORTAL-006B-01-R3A-B02B2B1_CrossSite_Revocation_Atomic_Inbox_and_Replay_Fence_V1.0.zip`
- 环境：本地 Windows / Python 3.12 / 隔离 SQLite 合成 fixture、真实迁移 001–023、真实 `audit.py`、双重 SQLite 连接、FastAPI TestClient；无真实网络、真实上游凭据、真实 PII、生产或迁移 cutover 操作。
- 边界：生产仍 `NO_GO`；真实源联调仍 `BLOCKED_REAL_SOURCE`；本包仅内部事务原语与 023 技术收据表，不提供 HTTP 事件入口/公网 webhook/Token 验证器；B02B2B2 的真实事件接收、provider auth、PII 清理、监护/团队权利与重新授权仍未实施；R4-PREP 仍为未批准规划清单。

## 任务包核对与实施

- 任务包 11 个文件 `SHA256SUMS` 本地逐项校验 `ALL_OK`；独立 `tests/verify_pack.py` 运行 8 组 unittest 全部 PASS（0.924s），覆盖精确跨站撤回、重复/冲突、scope/type 拒绝、先事件后 listing、audit 原子回滚、writer lock、直接写防线、外层事务拒绝。
- `git apply --check`/`git apply` 在 B02B2A 基线 `d1f94ad` 成功应用 `01_store_revocation_error.patch`；保留 B02B2A 严格源合同及 B02B1 的 022 terminal/fence、审计事务与 preview 保护。
- **复用决策**：现有 `lead_outbox`（线索交接业务）与 `content_import_receipts`（内容导入业务）均不是支持 exact-scope 收据 + 原子 veto 的通用技术 inbox；不新增业务实体，采用任务包单张技术收据表 `showcase_revocation_receipts` + 2 个触发器（023），记录精确授权版本的不可逆否决。
- 迁移变化：新增 `src/ai_portal/migrations/023_portal.sql`（1 张技术收据表、1 个 scope 索引、2 个触发器 `r3a_showcase_revoked_grant_insert` / `r3a_showcase_revoked_grant_update`）；当前基线 23 migrations、40 tables、14 个 `r3a_%` triggers。`scripts/wheel_smoke.py` 与历史迁移断言（B02A/B02B1/B02B2A 测试）同步更新为当前实际基线；历史报告数字保持历史事实，不改写语义。
- 新增 `src/ai_portal/showcase_revocation.py`：仅内部调用；`VerifiedSource` 为已验证上下文 dataclass，不注册外部 HTTP 入口，不由请求 body 构造；`parse_verified_event` 要求精确字段集合、固定事件类型、`source_product=ai-course`、租户一致、严格非空/无空白/无控制字符引用、正整数版本；`apply_verified_event` 要求 dedicated connection（拒绝外层事务），`BEGIN IMMEDIATE` 内插入 scoped receipt、查找同租户/产品/work/revision/grant_ref/grant_version 的所有非 withdrawn listing、CAS `edit_version` 精确安全撤回并写 `showcase.source_grant_revoked` 审计后提交；重复请求返回 duplicate 且不增 audit/edit_version，event id 不同 scope 拒绝；失败全量回滚。
- `showcase_store.py` 补丁：将 `showcase_source_grant_revoked` 触发器 IntegrityError 映射为 `ShowcaseConflict("source grant revoked")`（创建与转换路径），避免唯一键异常被当作重复创建成功。

## B02B2B1 验收结果

| 编号 | 状态 | 说明 |
|---|---|---|
| B01 | PASS_FIXTURE | B02B2A 已合入 `d1f94ad` 且 CI run #48 五 job success；B02B2A 与 R3A 回归在 023 基线复跑通过；真实源 inventory 见 `evidence/SOURCE_INVENTORY.md`，真实联调仍 blocked |
| B02 | PASS_FIXTURE | 022→023 upgrade/fresh/重复迁移、旧数据逐列不变、23 migrations/40 tables/14 triggers、收据表/索引/2 触发器；wheel smoke 本地通过；未复用业务 outbox 的理由已记录 |
| B03 | PASS_FIXTURE | 精确 scope 在两站（ISOLATED_UNIFIED 的 published、UNKNOWN 的 draft）安全撤回；其他租户/work/revision/grant/version 不受影响；审计 2 行 |
| B04 | PASS_FIXTURE | duplicate 无额外 audit/edit_version；同 event id 不同 scope 拒绝；不同 event id 同 scope 不复活；同 event id 不同租户按已验证 authority 独立处理 |
| B05 | PASS_FIXTURE | 事件先到后 Store 创建映射 409（HTTP 验证无内容/grant 泄露）；直接 INSERT/INSERT OR REPLACE/UPDATE/UPDATE OR REPLACE 受触发器阻止；其他授权版本独立；同 revision 重授权工作流留 B02B2B2 |
| B06 | PASS_FIXTURE | 第二站 audit 触发器注入失败后两站状态/edit_version/receipt/audit 全部回滚；移除故障后重试原子完成 |
| B07 | PASS_FIXTURE | 写锁竞争、重试、外层事务拒绝、Store 错误映射、create vs revoke 双线程竞争后不存在非 withdrawn 匹配行；022 terminal/fence 保持 |
| B08 | PASS_FIXTURE | 18 类坏事件（缺失/多余字段、未知类型、坏版本 bool/str/float/0/负/越界、错租户/产品、空白/控制字符）及错 authority 全部 `RevocationError`，无收据/审计副作用；无 HTTP 入口；网络鉴权未实施且未声称通过 |
| B09 | PASS_FIXTURE | preview fixture 经真实 unified activation 后事件撤回；公开 works/detail/profile/org/sitemap/media 全部隐藏或 404 no-store，其他页面仍 200，pinned manifestDigest 不变；rollback LEGACY 后旧 snapshot 不复现，直接恢复被 022 拒绝；B02B1 source outage fail-closed 回归通过 |
| B10 | PASS_FIXTURE | audit_events 仅 actor/tenant/resource/action，detail=None，无 grant_ref/work/revision/event_id/作品文本/贡献者；receipt 仅必要非秘密引用，无对外 CRUD |
| B11 | BLOCKED_REAL_SOURCE | 真实 provider/event auth、监护与团队权利、PII/tombstone 清理、重新授权、CDN/搜索索引均为后续门禁；未部署生产/未开放事件入口 |
| B12 | PASS_CI | GitHub Actions run #49（`52723188154`，head `7b4179a`）python/frontend/browser/tls/staging 五 job 全部 success；python job 全量 pytest + atomic + wheel smoke；browser job 仅既有 003/005R3/005R5A，**无 B02B2B1 跨站真实 browser 场景**，不能视为跨站浏览器验收通过 |

矩阵文件：`tests/acceptance-006b01-r3a-b02b2b1.csv`（12 行）。

## 本地验证记录

- 任务包 `SHA256SUMS`：`ALL_OK`（11/11）；`python tests/verify_pack.py`：8 tests OK。
- `git apply --check` / `git apply`：成功；`python -m compileall -q src tests/test_006b01r3a_b02b2b1.py`：通过。
- `pytest tests/test_006b01r3a_b02b2b1.py -q` → **6 passed**（11.98s）。
- R3A 定向套件（R3/B01A/B01B/B02A/B02B1/B02B2A/B02B2B1/hardening/contracts/r2 migration/r2a contracts/r4prep）：**70 passed, 1 skipped, 61 subtests passed**（123.08s；skip 为 Windows symlink 权限限制）。
- wheel：本地构建 `ai_portal-0.1.0-py3-none-any.whl`，独立 venv 运行 `scripts/wheel_smoke.py` → **wheel smoke passed**（23 migrations / 40 tables / 14 `r3a_%` triggers，含 2 个 revocation 触发器与 receipt 表）。
- 本地 Windows 未在 300s 窗口内跑完完整 pytest，不声称为本地 PASS。同一代码提交 `7b4179aa8f866409b912469c855d187270f22eea` 的 GitHub Actions run #49 Python job（Linux）执行全量 pytest + `test_005r4_atomic.py` + dist wheel smoke 并 success，见下节。

## CI 证据与文档回填

- 代码提交 `7b4179aa8f866409b912469c855d187270f22eea` 推送后，已观察 GitHub Actions run **#49**（`52723188154`）：`python` / `frontend` / `browser` / `tls` / `staging` 五个 job 全部 `success`（2026-12-30 经 GitHub API 复核）。其中 python job 运行全量 pytest、`tests/test_005r4_atomic.py` 与 dist wheel smoke；browser job 仍只运行既有 003/005R3/005R5A 套件，**无 B02B2B1 跨站真实 browser 场景/产物**，故 B12 的 `PASS_CI` 仅代表现有 CI 流水线五 job 同 SHA 通过，不替代跨站浏览器验收。
- 本次仅回填报告与验收 CSV 的文档提交不修改源码/迁移/测试；CI 证据归属代码提交 `7b4179a`，不把后续文档提交的未观察结果写成 `PASS_CI`。

## 真实源与后续边界

- 真实源 inventory 见 `evidence/SOURCE_INVENTORY.md`（AICourse 本地无 `.git` 且检索无 innovation handler；Career 本地 handler 存在但缺组织/主体权威与 listing 绑定；未执行真实隔离两上游请求）。本轮新增内部事务原语不改变真实源状态，仍 `BLOCKED_REAL_SOURCE`。
- B02B2B2 必须继续：provider/事件签名/来源授权、请求大小与频率/fanout 限制、ACK/重试/死信/对账、跨站真实撤回事件与去重/重放/单调版本、最小化 tombstone 与 PII/媒体/缓存/备份清理、同 revision 重授权审批路径、监护/团队真实撤回、真实两站浏览器与 CDN/搜索索引验证；不得停用 022/023 或放宽授权。
- R4-PREP 归档未改动（`content/006b01-r4-prep/SHA256SUMS` 提交前复核无差异）；`frontend/AGENTS.md` 保持未跟踪未提交；未部署生产、未执行生产迁移/cutover/DNS/flag；生产 `NO_GO`。
