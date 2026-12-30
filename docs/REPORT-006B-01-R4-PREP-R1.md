# REPORT-006B-01-R4-PREP-R1 — CI 归档字节完整性修复

- 日期：2026-12-30
- 基线：`9bc9cdd013ca20b79269c9f627d45bb67e77893a`（CI run `52652360888` #39：frontend success；python failure 1 failed / 316 passed / 1 skipped；browser/TLS/staging skipped）
- 根因：R4-PREP 四个 CSV 原归档字节为 UTF-8 BOM + CRLF，入 Git 时被 text 规则规范化为 LF，导致根目录 `SHA256SUMS` 与实际 blob 不一致；`test_006b01r4prep_pack_integrity_and_verify_script` SHA256 校验失败。非业务/审批字段或功能失败。
- 修复：
  - 在根 `.gitattributes` 增加唯一窄范围规则 `content/006b01-r4-prep/** -text`（保留原 `*.sh text eol=lf`）。
  - 使用包内 `patch/apply_fix.py --repo <repo> --apply` 完成前置校验：原归档 manifest `SHA256SUMS` 未修改（原件哈希锚定 `4bbf7baf...`），12 个归档文件逐个校验，4 个 CSV 恢复原 CRLF+BOM 字节。
  - 以 `git add --renormalize` 重新写入 4 个 CSV 索引 blob；`git check-attr text` 确认 4 CSV 均为 `unset`；校验 Git index 中全部 11 个 manifest 文件 SHA-256 均与原归档一致。
  - 未改归档内原报告、`SHA256SUMS`、任何审核/审批/source 字段；未禁用校验或跳过测试。
- 追加回归：`tests/test_006b01r4prep.py` 增加 `.gitattributes` 规则、CSV 原字节/BOM/CRLF、Git index blob 与 manifest 一致、变异归档必须被 `verify_pack.py` 拒绝的断言。
- 验证：
  - `python content/006b01-r4-prep/tests/verify_pack.py` → `PASS: 115 review objects; 8 sites; 5 source approvals; 6 gates; no approval or imported data; SHA256`
  - `python scripts/r4_prep_readiness.py` → exit 0，status `REVIEW_REQUIRED_AND_BLOCKED`、115 条未确认、0 批准、无 import/publish、production NO_GO、real source BLOCKED_REAL_SOURCE
  - `pytest tests/test_006b01r4prep.py tests/test_006b01r3_contracts.py tests/test_006b01r2a_contracts.py -q` → 8 passed（5.31s）
  - 未在本窗口运行全量 pytest 与完整浏览器/TLS/staging；以推送后同 SHA CI 为准，未观察到前不写 PASS_CI。
- 阻断/边界：R4-PREP 仍为未批准规划清单，G0–G5/真实源门禁不解除；R3A 原任务包 48 项与专项 768 浏览器观测仍未完成；生产 NO_GO。`frontend/AGENTS.md` 保持未跟踪。
