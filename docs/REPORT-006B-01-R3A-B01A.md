# REPORT-006B-01-R3A-B01A — Activation Candidate / Approval Freshness Patch

- 日期：2026-12-30
- 基线：`c23962564f3328f327dcd7c6cdd07fc70152f61a`（`origin/main`）
- 范围：R3A B01 首批可执行补丁（不替代 R3A 全部 48 项；B02–B08 与 768 浏览器观测仍待继续）
- 环境：本地 Windows / Python 3.12 / 隔离 SQLite 合成 fixture；无生产/真实源/真实 PII 操作；生产 NO_GO。

## 已应用补丁

- `patch/01_activation_safety.patch`（`git apply --check` 通过后应用）：
  - prepare/review/activate 入口在锁内 `BEGIN IMMEDIATE` 读取；activate 绑定 candidate.expected_generation、manifest.expectedGeneration 与 root generation，禁止旧候选改请求 generation 复用（stale_generation）。
  - activate 幂等校验扩展为 kind=activate + candidate + digest + approval_ref + actor + generation。
  - 新增 `_validate_fresh_candidate`：activation 专用 freshness 复核真实 legacy `SOURCE_TABLES` snapshot hash、schemaDigest、bundle JSON digest、run/candidate/manifest 锚点、blocked/quarantined ledger；历史快照公开读取不因无关 legacy 编辑失效。
  - review 在事务内拒绝多有效批准；过期时签发新 immutable approvalRef；旧 ref 不可用于 activate。新增候选 manifest 早期完整性校验，保持旧回归错误码合同（tampered manifest -> candidate_digest_mismatch，不触发旧断言放宽）。
- `patch/020_portal.sql` 复制为 `src/ai_portal/migrations/020_portal.sql`：重建 `site_activation_approvals`，移除阻碍续签的 `UNIQUE(candidate_id,candidate_digest)`，保留全部旧 approval 行/索引，无新增永久业务表，支持重复执行/中断恢复。
- `tests/test_006b01r3a_b01a.py` 已纳入产品测试集。

## 验证结果

- `python tests/verify_pack.py`（包内）→ `PASS: pack SHA256, regression syntax, SQLite example migration/repeat/history/integrity; not product tests`
- `pytest tests/test_006b01r3a_b01a.py tests/test_006b01r3_activation.py -q` → **8 passed**（22.51s）
  - B01A-01：R3 既有候选/审批/激活/回滚测试全部通过
  - B01A-02：两个同 generation 候选先后审核，旧候选改 generation 仍 stale_generation，仅 1 条 activation
  - B01A-04：过期批准续审新增 ref，保留两条历史 approval，旧 ref 拒绝；2 并发审核产生同一新有效 ref
  - B01A-05：同 key 重放返回原 activation；换 actor/approval/key 409
  - B01A-06：prepare 后修改 legacy page 数据 -> source_drift 拒绝且无 activation；恢复后成功
  - B01A-07：已发布快照读取不因 legacy 草稿变动失效
- `pytest tests/test_006b01r2_migration.py tests/test_006b01r3_contracts.py tests/test_006b01r2a_contracts.py -q` → **6 passed**（020 未破坏既有迁移/合同测试）
- 推送后已补观察同 SHA CI：GitHub Actions run **#41**（`52666996386`，head `352ecc89bcbb8a5f65ef0114468a380921e4f3ac`）的 python/frontend/browser/tls/staging 五个 job 全部 `success`（2026-12-30 经 GitHub API 复核）。其中 browser job 仅运行既有 003/005R3/005R5A 套件，**不包含 R3A 768 双视口专项观测**；该 CI 结果只证明现有 CI 流水线通过，不等同于 R3A 全部 48 项或专项浏览器验收。产品级 019→020 upgrade/repeat 已在包 verify_pack 的 SQLite 示例验证，完整迁移 ledger 备份演练仍待后续专用演练。

## 验收与边界

- B01A-01–B01A-08：本地隔离 fixture 证据通过；B01A-09：`PASS_CI`（现有 CI #41 五 job 同 SHA success；R3A 专项浏览器/768 仍未运行）。
- R3A 原 48 项矩阵不因本补丁直接改 PASS；B02 scope writer gate、B03 作品投影、B04 snapshots/SEO/cache、B05 rollback/epoch、B06 UI、B07 双视口 768 浏览器、B08 同 SHA 仍待完成。R4-PREP 仍为未批准规划清单；生产 NO_GO，真实源 BLOCKED_REAL_SOURCE。
