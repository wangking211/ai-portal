# REPORT-006A — 八站运营收口、真实源合同与智能咨询试点（阶段报告）

- 日期：2026-12-29
- 任务包：`AP-PORTAL-006A_Multisite_Operations_Real_Source_AI_Consultation_TaskPack_V1.0.zip`
- 基线：`159fbad902a02d72ea33b05a2c1a5cf15b826fb5`（已推送 `origin/main`）
- 环境：隔离 fresh DB、`APP_ENV=test`、显式 `AI_PORTAL_R5A_FIXTURE=1`（浏览器 harness）、loopback `127.0.0.1`、严格 allowlist `<siteId>.r5.portal.test`、合成数据；本地 Windows 10 / Python 3.12 / Node 24 / Chromium。真实源、真实设备、真实 TLS、生产环境均未使用。
- 生产状态：**NO_GO**（未授权部署/DNS/认证/feature flag/内容变更；默认关闭全部真实源与 showcase）。
- 验收矩阵：`tests/acceptance-006a.csv`（40 项）。
- 配置基线：`content/006a/config/source_gate.json`（5 源全部 `BLOCKED_REAL_SOURCE`）、`content/006a/config/site_ops.json`（8 站 × course/program = 16 操作，`TEST_FIXTURE_ONLY`、`productionActivation=false`）。

## 状态汇总

> 本报告随各 PR 更新；`PASS_FIXTURE` 仅表示隔离 fixture/本地测试证据，不代表真实源、真实设备、真实 TLS 或生产 GO；本报告不产生 `PASS_REAL`。

初始状态：40 项均为 `NOT_RUN`。

## 006A-00 基线治理（PR-0）

- 更新了 `docs/REPORT-005R5A.md` 与 `tests/acceptance-005r5a.csv`：回填 GitHub CI run `52320281814`（head `159fbad`，5/5 jobs success）事实：
  - Python `219 passed / 1 skipped / 892 warnings`；skip 为 `tests/test_005r4_catalog.py` 中仅 `AI_PORTAL_BENCH=1` 运行的门控 benchmark，非失败；warnings 为依赖弃用/测试环境提示，不改变门禁。
  - 并发 3×14 passed、wheel smoke、frontend lint/typecheck/build、browser 003/005R3/005R5A 与三套 evidence scan、isolated HTTPS/TLS、staging gate 成功；artifact `portal-browser-e2e 18061635998`、`portal-tls-e2e 18061766784` 未过期。
  - 审计以 CI job 状态/日志为准，未下载原始 artifact；本地浏览器证据 testedSha `4f02b47` 与性能证据 `ed0fd4f` 不同，不混写为同 SHA 全部通过。
- 保留 blocker：三次同 SHA 严格 TLS（每次完整 reset）、真实设备三端、真实源 owner 合同/签名、owner SLA 签核均未满足；历史 evidence 未修改。
- 006A 合同校验：`src/ai_portal/source_gate.py` 与 `scripts/validate_006a_contracts.py` 验证 5 源均缺 owner/authority/deployedSha/routes/issuer/audience/secretRef/scope/schema/revocation/ownerApproval 且无签核证据，任何 `APPROVED_REAL` 缺少字段或 `secretRef` 形似值均拒绝；8 站 16 操作声明与 40 项验收矩阵结构校验。测试：`tests/test_006a_contracts.py`。

## 真实源与真实设备 blocker（持续）

- AICourse / DeepTutor / Career Platform / ai-platform / MindOS 均无 owner/authority/deployedSha/routes/issuer/audience/scope/secretRef/revocation 合同与签核 evidence → `BLOCKED_REAL_SOURCE`（006A-C22/C24/C25/C26/C35 等）；不发送任何真实请求、不伪造许可。
- iOS Safari / Android Chrome / 微信 WebView 真实设备未提供 → `BLOCKED_DEVICE`（006A-C19）；Chromium 视口仿真不等同真机。
- 三次同 SHA 严格 TLS、owner SLA 签核与生产发布审批缺失 → `NO_GO` / `BLOCKED`（006A-C38/C39/C40）。

## 证据与回滚

- 所有改动仅在仓库内代码/测试/脚本/文档及本地 gitignored evidence；未触碰生产数据库、DNS、证书、OIDC 注册、feature flags 或真实内容。
- 每个 PR 为独立提交，可按提交逐个 revert；无数据库破坏性变更时无需数据迁移回滚；若后续引入 migration，须先备份并在隔离库演练 upgrade/idempotency/restore。

## 逐项验收

最终状态见 `tests/acceptance-006a.csv`（逐项填写 testedSha、evidence 与允许状态）。
