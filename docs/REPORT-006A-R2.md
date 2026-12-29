# REPORT-006A-R2 — 双仓契约对齐、招生真实业务闭环与 CI 修复（阶段报告）

- 日期：2026-12-29
- 任务包：`AP-PORTAL-006A-R2_Wire_Contract_and_Integrated_Admission_TaskPack_V1.0.zip`
- 基线：AI-Portal `58b3d052791acfe31c79d4a8560ab61c54e63631`（`origin/main`）；AICourse `175ee66b382fb29710536bc25c97e445ab27f4ef`（`origin/main`，含 R1 `eac8af2` 与并行 KOC `441e9d4`/`175ee66`）。
- 本轮提交：Portal `7d6e44fe779bf04074cecbfe26201c77691fbc26`（`006A-R2-01`，wire/HTTP/outbox/迁移 014/测试/配置），文档与验收矩阵为后续提交；AICourse `3c8ca05a45e7d1b9801b1c0f42d0f072d9fac75e`（分支 `feat/r2-wire-contract`，基于 `175ee66` 的独立 worktree；仅改/增纯合同核心、测试与报告；已推送 `origin/feat/r2-wire-contract`；未改动 KOC 分支与文件）。
- 环境：Portal 本地 Windows / Python 3.12；AICourse 本地 Node 24 / Vitest 4.1.10（jsdom，复用既有依赖）；SQLite 隔离 fresh DB 与 Python loopback HTTP 假服务；**本环境无 PostgreSQL/Prisma 隔离库、未启动 AC Next 服务或真实浏览器**；未连接任何部署环境/生产数据。
- CI（来自任务包审计观察，不冒充本轮执行）：Portal run `52471763542` python/frontend/staging success、browser/tls in_progress（不将未完成 job 算通过）；AICourse run `52471221187` failure：DB baseline & migrations、Build/typecheck/test、Secret scan 三 job 失败，steps 空、日志 404 BlobNotFound，实际原因未知，未归因于 R1 或 KOC；未获取有效日志/重跑授权 → R2-C02/C03 BLOCKED；本轮新提交未观察到同 SHA CI。
- 生产状态：**NO_GO**（无生产部署/DNS/认证/flags/数据库迁移/真实数据改动；无 `PASS_REAL`，无 `PASS_INTEGRATED_SANDBOX`）。

## R2-00 边界与门禁（T00）

- 核对 Portal `58b3d05`、AICourse `175ee66`（R1 `eac8af2`、KOC `441e9d4`/`175ee66`）；KOC 分支 `feat/ac-autel-koc-r1-00a` 有并行未提交改动，本轮完全未触碰；AICourse R2 改动在独立 worktree 分支 `feat/r2-wire-contract`。
- 未关闭/跳过 secret scan、DB、build/typecheck/test 任何门禁；未修改旧数据/tombstone；无生产凭证/数据访问。
- R2-C02/C03：AC CI 三门禁日志未取得（BlobNotFound），无法定位/修复；明确 `BLOCKED`，不猜测失败来源。

## R2-01 LEAD_WIRE_V1 双仓合同对齐（T01）

- 冻结配置：`content/006a-r2/config/wire_examples.json`（`TEST_FIXTURE_ONLY`，`PROPOSED_OWNER_APPROVAL_REQUIRED`）与 `wire_hash_fixtures.json`。
- Portal `lead_handoff.py`：
  - `build_handoff_payload` 改为唯一 wire submit 字段：`schemaVersion/eventId/operation/submit/sourceSystem/siteId/consentId/consentVersion/noticeVersion/occurredAt/consent/purposeCode/contact`；contact 仅由受权 BFF/worker 从本地加密存储解密后提供，不接受为空；移除 `contactEncrypted/tenantRef/leadId/purpose 自由文本/consentAt/version/idempotencyKey` 等旧 wire 字段；`Idempotency-Key` 仍由传输层按稳定 key 发送。
  - `build_withdraw_payload` 仅保留 wire withdraw 字段（`schemaVersion/eventId/operation/withdraw/sourceSystem/siteId/consentId/consentVersion/occurredAt`），不含 contact/purpose/tenantRef/leadId/receipt/idempotencyKey。
  - `parse_wire_response` 按 operation + HTTP status + 显式 `state` 解析：201/200 `accepted` 仅对 submit 且要求非空真实 `sourceLeadRef`；200 `withdrawn_confirmed` 不要求 `sourceLeadRef`；202 `pending` 绝不当作 accepted；`rejected`/401/403/4xx/5xx/redirect/未知字段/超长/缺 receipt 等 fail-closed 为 needs_review/schema_mismatch/retryable；带 `currentConsentVersion/currentConsentState` 透传但不入日志。
  - canonical JSON/hash：UTF-8、稳定排序、紧凑、拒绝 NaN/Infinity；fixture submit `sha256:ca906a317593a6105dade0fc4fcf2338842f7824a1291d71874cbbd367d678cd`，withdraw `sha256:bcbbf0f2fc0ab03df89fcf762d4423b5c193bf3597789ecb45b6b2693a1c05bc`。
  - 真实 HTTP 适配 `HttpLeadTransport`：强制 https（仅测试允许 loopback http）、精确 host allowlist、`follow_redirects=False`、3xx 拒绝、响应大小上限、Bearer 服务令牌 + `X-Portal-Audience` + `X-Request-Id` + 稳定 `Idempotency-Key`、429/5xx `Retry-After` 上限、超时/网络错误与状态映射、`query(event_id)` 终态查询；不记录 token/contact。
- AICourse `apps/pc/src/services/portal-intake.contract.ts`（提交 `3c8ca05`，Vitest 8 passed）：
  - submit/withdraw 严格字段白名单：旧 `contactEncrypted`、`tenantRef`、额外 intent/attribution/contact 字段等返回 400 `unknown_field`/`*_unknown_field`；`schemaVersion=1`、`sourceSystem=ai-portal`、8 站白名单、withdraw 携带 contact/purpose/consent 拒绝。
  - 作用域键包含服务端可信 `canonicalTenant+canonicalOrg+siteId+eventId/consentId`；缺失绑定 403 `tenant_binding_required`；同 eventId 跨 org/site 独立。
  - 幂等：同 scope/event 同 payload 返回原不可变 receipt/sourceLeadRef 且 `acceptedBusiness=false`；异 payload 409；同版本新 submit 事件不新建业务主记录并返回原 `sourceLeadRef`；旧事件在撤回后重放保持 receipt 字段但 overlay `currentConsentVersion=2/currentConsentState=withdrawn`，不恢复同意；withdraw-first tombstone 拒绝迟到 submit；更高版本需显式 `reauthorized=true`。
  - 与 Portal 共享 `wire_hash_fixtures.json`：TS `canonicalJson`/`payloadHash` 与 Python fixture 完全一致（含 NaN/Infinity 拒绝）。
- 测试：Portal `tests/test_006a_r2_wire.py` 6 passed（fixtures/hash、状态矩阵、loopback HTTP、pending、withdraw 无 sourceLeadRef、预算隔离、014 列）；AICourse `vitest run __tests__/services/portal-intake.contract.test.ts` 8 passed。均为合同/loopback/合成层，不是真实 AC 联调。

## R2-05/R2-06 Portal HTTP 适配、worker 与 outbox（T05/T06）

- `HttpLeadTransport` 集成进 worker 入口 `scripts/lead_outbox_worker.py`：默认关闭；`APP_ENV=production` 恒 `NO_GO`；非 test/development 还要求 source gate READY；显式 `AI_PORTAL_LEAD_HANDOFF_ENABLED=1` + base + token 才启用；contact 仅在 worker 进程内解密，输出仅 `{processed, states}`（无 PII/token）。测试覆盖默认/测试禁用路径 fail-closed。
- 状态机：`pending` 作为等待（`retry_wait` code `pending`，lead 不置 accepted/external_ref 为空），后续同 key 返回终态才 accepted；wire `withdrawn_confirmed` 不要求 sourceLeadRef 并置 `consent_state=withdrawn_confirmed`；submit 200 accepted 缺 sourceLeadRef 判 `schema_mismatch→needs_review`；提交撤回后晚到 accepted 仍只记 `late_accepted_withdrawn`。
- 重试预算：新增 `014_portal.sql` 给 `handoff_attempts` 追加可空 `event_id`/`operation` 及索引；attempt 计数、due/latest 查询按 event+operation 作用域（handoff legacy NULL 回退），提交预算耗尽进入 dead_letter 后，撤回事件仍拥有独立预算并可成功确认；数据保留/清理仍保留 tombstone。
- 测试与证据：`python -m pytest tests/test_006a_r2_wire.py tests/test_006a_r1_handoff.py tests/test_006a_leads.py tests/test_006a_r1_contracts.py tests/test_006a_sources.py tests/test_006a_r1_consult_api.py tests/test_006a_contracts.py -q` → **35 passed**（84.66s）；`scripts/scan_evidence.py --profile 005r5a` → `evidence scan passed`；既有 `scripts/migration_drill_013.py` 在新迁移 014 存在下仍通过（`tests/test_006a_r1_handoff.py::test_006a_r1_migration_013_backup_upgrade_restore_drill`）；014 列由 `test_006a_r2_migration_014_attempt_scope_columns` 验证。未对 014 单独做独立备份恢复演练，沿用 013 drill + 014 仅增可空列/索引的回滚说明。
- 前端 `PublicConsult.tsx`/`/contact` 为 R1 既有改动，本轮未改；未做新浏览器/移动端运行。

## R2-02/R2-03/R2-04 AICourse 真实业务闭环（未执行/阻断）

- 未修改 Prisma schema/migration、`OrganizationLead`、`recruitment.service.ts`、旧 `/api/public/leads`、通知/归因/试听/报名/督学业务；未新增第二 CRM 表或模型。
- 未实现/未运行：真实 PG 最小事件/consent ledger 迁移与备份恢复、数据库唯一约束/并发事务、email-only/E.164/name 可选真实数据模型与导入/通知/页面兼容、版本化 S2S `POST/GET /api/integrations/portal/v1/lead-events`（含服务身份 issuer/aud/scope/secretRef、可信 tenant/org/site 映射、课程/班级意向跨机构拒绝、通知/归因事务后处理幂等、撤回停止培育/AI 任务）。
- 因此 R2-C08/C09/C11/C12/C13/C14/C16/C18/C22 均 `NOT_RUN`；R2-C15 `BLOCKED_REAL_SOURCE`；纯合同/loopback 测试不得标为 `PASS_INTEGRATED_SANDBOX` 或真实联调。

## R2-07 隔离真实服务 + PostgreSQL 闭环（阶段核心，未执行）

- 本环境无 PostgreSQL 服务/`psql`/`pg` 模块，无 AICourse intake route/DB 接线，无法启动真实 AC Next + 隔离 PG + Portal/Next BFF；未用 SQLite/假 transport 冒充真实集成。
- 未执行浏览器 `contact` 填写/推荐/同意→真实 AC OrganizationLead/归因/原后台可见→撤回确认/停止任务，也未执行失败/重试/跨租户真实 API 闭环；R2-C32/C33/C34/C35/C36 全部 `NOT_RUN`。

## R2-08/R2-09/R2-10 目录/UI/身份/MindOS

- 真实源目录/revision、E01 教研映射、师资/作品授权撤权、实时 offer/无源降级仍 `BLOCKED_REAL_SOURCE`（R2-C37/C38/C39）；R1 的公开咨询 API/组件仍基于 Portal 已发布投影确定性规则，非真实 AC 专业推荐。
- 8 站配置与既有 128 路由证据扫描保留（`scan_evidence` passed），但 R2 新 SHA 未重跑完整浏览器 128 路由（R2-C40 仅 fixture 证据）；移动端浏览器咨询/无源降级未跑（R2-C41 NOT_RUN）；CMS 审核/预览/撤权保留既有 006A fixture 证据（C42 PASS_FIXTURE @34034f6，未在 R2 SHA 重跑）；无第二招生 CRM 入口（C43 PASS_FIXTURE，ownership 冻结）。
- 真实身份/RP/服务 scope 签核缺失（C44 `BLOCKED_REAL_SOURCE`）；MindOS 写回 AC 未实现（C45 `NOT_RUN`）；仅保留 006A 合成任务边界（C46 PASS_FIXTURE @0cc1a8a）。

## R2-11 CI/性能/TLS/设备/回滚

- 双仓本地：Portal 35 passed + evidence scan passed；AC Vitest 8 passed；新 SHA CI 未观察、AC 三门禁日志 BLOCKED（C47 BLOCKED）。
- 性能未在新 SHA 重跑（C48 NOT_RUN）；保留 005R5A 基线说明（500ms 为建议非 SLA），未放宽任何权限缓存/TTL。
- 三次同 SHA 严格 TLS、owner SLA 签核、真实设备三端缺失（C49 BLOCKED）；真实源门禁全部 `BLOCKED_REAL_SOURCE`，生产保持 `NO_GO`（C50 PASS_FIXTURE 流程证据：门禁配置/回滚/未授权零改动）。
- 回滚：Portal 可 `git revert 7d6e44f`（迁 014 仅增可空列/索引，回滚用升级前备份恢复或副本删列）；AICourse 可 `git revert 3c8ca05`（仅纯合同文件/fixture/报告，不改 KOC）；未删除历史/tombstone；未触碰生产。

## 逐项验收

见 `tests/acceptance-006a-r2.csv`（50 行，无 `PASS_REAL`/`PASS_INTEGRATED_SANDBOX`）。
