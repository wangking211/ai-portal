# REPORT-006A — 八站运营收口、真实源合同与智能咨询试点（阶段报告）

- 日期：2026-12-29
- 任务包：`AP-PORTAL-006A_Multisite_Operations_Real_Source_AI_Consultation_TaskPack_V1.0.zip`
- 基线：`159fbad902a02d72ea33b05a2c1a5cf15b826fb5`（已推送 `origin/main`，CI run `52320281814`，5/5 jobs，仅适用于该 SHA）
- 本阶段提交（已推送 `origin/main`）：`e3862f9`（PR-0）、`34034f6`（PR-1）、`d3335dc`（PR-2）、`d56ef1f`（PR-3）、`0cc1a8a`（PR-4）、`b1dddb9`（PR-5 报告/验收矩阵），以及本次推送状态修订提交。截至本报告未观察到新 SHA 的 5-job CI；`52320281814` 仅适用于 `159fbad`。
- 环境：隔离 fresh DB、`APP_ENV=test`、显式 `AI_PORTAL_R5A_FIXTURE=1`（浏览器 harness）、loopback `127.0.0.1`、严格 allowlist `<siteId>.r5.portal.test` / `<siteId>.ops.test`（测试内合成 host）、合成数据；本地 Windows 10 / Python 3.12 / Node 24 / Chromium。真实源、真实设备、真实 TLS、生产环境均未使用。
- 生产状态：**NO_GO**（未授权部署/DNS/认证/feature flag/内容变更；默认关闭全部真实源、showcase 与真实 lead 交接）。
- 验收矩阵：`tests/acceptance-006a.csv`（40 项，逐项填写 testedSha/evidence/status）。
- 配置基线：`content/006a/config/source_gate.json`（5 源全部 `BLOCKED_REAL_SOURCE`）、`content/006a/config/site_ops.json`（8 站 × course/program = 16 操作，`TEST_FIXTURE_ONLY`、`productionActivation=false`，保持 `NOT_RUN` 声明）。
- 证据与回滚：全部改动仅在仓库代码/测试/脚本/文档及本地 gitignored `evidence/`；未触碰生产数据库、DNS、证书、OIDC 注册、feature flags 或真实内容。每个 PR 为独立提交，可单独 `git revert`；未新增数据库表/迁移（复用 `leads`、`lead_outbox`、`handoff_attempts`、`content_*`）。

## 状态汇总

> `PASS_FIXTURE` 仅表示隔离 fixture/本地测试/合同逻辑证据，不代表真实源、真实设备、真实 TLS 或生产 GO；本报告不产生 `PASS_REAL`。

- `PASS_FIXTURE`：C01–C18、C21、C23、C27–C34、C36（其中 C02/C18 为 API/证据级 fixture，C27–C29、C36 为纯模块/合成沙箱 fixture 级合同测试）。
- `BLOCKED_REAL_SOURCE`：C22、C24、C25、C26、C35、C37（C37 仅现有隔离 RP/OIDC 负向测试通过，真实产品 RP 注册仍缺失）。
- `BLOCKED_DEVICE`：C19（iOS Safari / Android Chrome / 微信 WebView 真实设备缺失）。
- `NOT_RUN`：C20（未在新 SHA 重跑性能分项；仅保留 005R5A 既有基线说明）。
- `BLOCKED`：C38（新 SHA 未推送、无同 SHA 5-job CI 观察）、C39（三次同 SHA 严格 TLS 与 owner SLA 签核缺失）。
- `NO_GO`：C40（生产默认 NO_GO，逐 feature 记录见下；未授权生产零改动）。

## 006A-00 基线治理（PR-0，commit `e3862f9`）

- 更新了 `docs/REPORT-005R5A.md` 与 `tests/acceptance-005r5a.csv`：回填 GitHub CI run `52320281814`（head `159fbad`，5/5 jobs success）事实：
  - Python `219 passed / 1 skipped / 892 warnings`；skip 为 `tests/test_005r4_catalog.py` 中仅 `AI_PORTAL_BENCH=1` 运行的门控 benchmark，非失败；warnings 为依赖弃用/测试环境提示，不改变门禁。
  - 并发 3×14 passed、wheel smoke、frontend lint/typecheck/build、browser 003/005R3/005R5A 与三套 evidence scan、isolated HTTPS/TLS、staging gate 成功；artifact `portal-browser-e2e 18061635998`、`portal-tls-e2e 18061766784` 未过期。
  - 审计以 CI job 状态/日志为准，未下载原始 artifact；本地浏览器证据 testedSha `4f02b47` 与性能证据 `ed0fd4f` 不同，不混写为同 SHA 全部通过。
- 保留 blocker：三次同 SHA 严格 TLS（每次完整 reset）、真实设备三端、真实源 owner 合同/签名、owner SLA 签核均未满足；历史 evidence 未修改。
- 006A 合同校验：`src/ai_portal/source_gate.py` 与 `scripts/validate_006a_contracts.py` 验证 5 源均缺 owner/authority/deployedSha/routes/issuer/audience/secretRef/scope/schema/revocation/ownerApproval 且无签核证据，任何 `APPROVED_REAL` 缺少字段或 `secretRef` 形似值均拒绝；8 站 16 操作声明与 40 项验收矩阵结构校验。测试：`tests/test_006a_contracts.py`（7 passed）。

## 006A-01 CMS 冲突、预览撤权与作品 fixture（PR-1，commit `34034f6`）

- 冲突：确认/解绑/复制/归档/409 stale/跨组织与 CSRF 拒绝/无公开复活；`tests/test_006a_cms.py`；011→012 迁移备份/恢复演练由 `scripts/migration_drill_012.py` 执行并通过。
- 预览：TTL 受控时钟过期 404、`private, no-store`、跨租户/篡改 404、A→B 变更后旧 handle 409、新 handle 可用；新增 `ContentStore.media_refs_approved`，引用媒体撤权/未批准时 typed preview 创建与读取 409，发布既有关卡仍 409。
- 作品：`tests/test_006a_showcase.py`（26 个合成成年作品 + 1 个仅 eligible；分页 [12,12,2] 去重、`no-store`、搜索/分类/空态、个人/机构页、负面许可拒绝、重复提交幂等、全量撤权后列表/搜索/分类/详情/个人/机构同步隐藏、来源不可用 503 fail-closed 不泄露 DTO）；`ShowcaseStore.create_draft` 修复 `IntegrityError` 后未 rollback 导致跨实例 `database is locked` 的问题。
- 来源适配加固：新增 `src/ai_portal/source_http.py`（https 强制、仅 loopback 测试允许 http、origin-only、精确 host allowlist、`follow_redirects=False`、3xx 拒绝、401/403/404/410/409→denied、429/5xx→unavailable、声明/实际响应大小上限、`X-Request-Id`），由 `content_authz._source_get` 与 `showcase_source.HttpShowcaseSource._get` 共用；新增 `AI_PORTAL_SHOWCASE_ALLOWED_HOSTS` / `AI_PORTAL_FACULTY_ALLOWED_HOSTS` / `AI_PORTAL_OFFER_ALLOWED_HOSTS`。
- 测试运行：`pytest tests/test_006a_cms.py tests/test_006a_showcase.py tests/test_006a_contracts.py -q` → **13 passed**（135.19s，隔离 fresh DB）；`tests/test_005r2.py -k http`、`tests/test_005r5a.py -k "http or showcase"` 等 4 passed。

## 006A-02 八站双类型运营与批量草稿（PR-2，commit `d3335dc`）

- 新增 `POST /api/admin/sites/{site_id}/content/batch-precheck`：逐行类型/DTO/slug 重复/作用域存在性校验，返回每行 errors；请求体 `publish=true` 或 `mode=publish` 返回 400；不写入任何行；reviewer（无 `site.draft`）403。
- `tests/test_006a_ops.py::test_006a_eight_site_sixteen_operations_and_batch_precheck`：**1 passed**（220.07s，隔离 fresh DB）。使用独立 `editor`（site_editor）与 `reviewer`（site_reviewer）账号，对 8 站 × course/program 执行：创建→绑定→编辑预览→提审→审核通过→发布→公开详情核验→修订→绑定 rev2→再次发布→回滚 rev1→公开详情核验，产出 16 条独立记录到本地 `evidence/006a-multisite-ops.json`（gitignored），每条包含模板要求全部字段：`siteId, contentType, entityId, beforeRevision, afterRevision, editorRole, reviewerRole, previewCheck, releaseId, publicCheck, rollbackCheck, duration, errors, feedback, evidenceRef`。
- 16 条记录（全部 `previewCheck/publicCheck/rollbackCheck=true`、`errors=[]`，duration 为本地隔离 TestClient 合成耗时，不等于生产性能）：

| siteId | contentType | entityId | rev | releaseId | duration(ms) | evidenceRef |
|---|---|---|---|---:|---:|---|
| education | course | ce_75a18d93f26efd2c9687fd65 | 1→2→rollback 1 | rel_eec2b56c18d2fda5fb0a01d9 | 14457.47 | tests/test_006a_ops.py::test_006a_eight_site_sixteen_operations_and_batch_precheck |
| education | program | ce_d34f01bda4eb11f0d24b7299 | 1→2→rollback 1 | rel_9188f0402be6a249c9c997b6 | 10196.04 | 同上 |
| ai-engineer | course | ce_a40ec5899c4197feeb2cfb3e | 1→2→rollback 1 | rel_6527118239091a7a319fe388 | 15101.16 | 同上 |
| ai-engineer | program | ce_af404459f86fa98f8d39f4d3 | 1→2→rollback 1 | rel_9f0eb19d64f2b72284d9c793 | 22277.02 | 同上 |
| college-talent | course | ce_f027186ef263b4ba99a474ff | 1→2→rollback 1 | rel_6d981772d76e3637b9e90344 | 12137.25 | 同上 |
| college-talent | program | ce_59eabe4ad3e7915994eb1550 | 1→2→rollback 1 | rel_6119bd78859728a0e4edb009 | 10768.49 | 同上 |
| enterprise-ai | course | ce_00300f714c8271b7f2922b23 | 1→2→rollback 1 | rel_142a274fa961474fe274dcd5 | 17488.32 | 同上 |
| enterprise-ai | program | ce_906d5f968635bb30c046d939 | 1→2→rollback 1 | rel_91f53ad3150039be57f15fba | 12375.38 | 同上 |
| career-skills | course | ce_8e6dd287e15fb6b0924c1b47 | 1→2→rollback 1 | rel_731720f7bb6b54f713931a0e | 12549.97 | 同上 |
| career-skills | program | ce_b54873e22c49008ba161acb8 | 1→2→rollback 1 | rel_fd3b93b803085db735832191 | 11447.25 | 同上 |
| educator-ai | course | ce_18f65e5dd38c8d7712f865f9 | 1→2→rollback 1 | rel_893b17e07f93f34670fa49a2 | 13170.74 | 同上 |
| educator-ai | program | ce_2779cbd7cae7082d81b8cc9a | 1→2→rollback 1 | rel_d41adcd57909afc51c45be8f | 12241.63 | 同上 |
| global-education | course | ce_8f85a34574e18f925b1e740c | 1→2→rollback 1 | rel_05e265241ecce1c27832b5e6 | 10577.06 | 同上 |
| global-education | program | ce_e63491632932c635c045a481 | 1→2→rollback 1 | rel_94f2d1c863caad685d66bb60 | 12024.24 | 同上 |
| youth-ai | course | ce_c3e8f9a6e6a5eb23edad674d | 1→2→rollback 1 | rel_77bdf4eb18c436f2ec745857 | 11699.61 | 同上 |
| youth-ai | program | ce_f959ed7153f98cb1b4d0f21c | 1→2→rollback 1 | rel_8475f80d69e6d34978fa35e5 | 13280.51 | 同上 |

- 人工演练与自动测试分开：上表为自动 API/存储 fixture 测试；未进行人工浏览器演练，不伪称人工记录。

## 006A-03 真实源合同与安全适配（PR-3，commit `d56ef1f`）

- `tests/test_006a_sources.py`（8 passed，含 fail-closed worker）：origin 校验（https、loopback http、拒绝凭证/path/query/fragment、精确 host allowlist）、响应大小上限（声明/实际）、`_source_get` 超时/3xx 重定向/401/403/404/410/409/429/5xx/超限/非对象 JSON 映射、请求头（Bearer token、audience、随机 `X-Request-Id`、`follow_redirects=False`、timeout）、`HttpFacultySource`/`HttpOfferSource` DTO 白名单（未知字段丢弃、缺字段 fail-closed、offer 请求 ID 不匹配拒绝、revoked 非 False 默认 true、launchPath 不采用源端值）、5 源 manifest 全阻断。
- 真实源均无具名 owner/authority/deployedSha/approvedOrigin/routes/issuer/aud/secretRef/schema/revoke 合同与签核 evidence → `BLOCKED_REAL_SOURCE`（C22/C24/C25/C26/C35）；未发送任何真实请求、未伪造许可/签名。
- C24 E01 映射、C25 授权师资、C26 成年真实作品及团队许可均因真实源/许可缺失保持 `BLOCKED_REAL_SOURCE`；现有 fixture 仅验证合成数据结构与合同边界。

## 006A-04 咨询规则、FAQ、Lead 交接与数字员工边界（PR-4，commit `0cc1a8a`）

- `src/ai_portal/consult.py` + `tests/test_006a_consult.py`（4 passed）：FAQ 字段/URL 校验；仅 approved、未过期、同站同 locale、全部 sourceRefs 已发布且未撤权/未下架/站点匹配时可见；撤权/过期立即隐藏。推荐规则仅从规则 `publishedEntityRefs` 的已发布且版本匹配候选选择，过滤草稿/跨站/跨 locale/跨租户/排除项/受众/先修/可投入学时，输出 `highlights + refs + consultOnly + ruleVersion`，重复调用确定性一致且不改输入；费用/学费/录取/签证/就业等输入直接返回 `不确定，建议咨询`，不生成价格/师资/承诺；知识不可用/无候选回退。以上为合同级纯函数 fixture 测试，**未接入 Content Studio/公网 API 实体化存储（该部分未运行，不产生真实数据）**。
- `src/ai_portal/lead_handoff.py` + `tests/test_006a_leads.py`（3 passed）：复用现有 `leads`/`lead_outbox`/`handoff_attempts`（无新表）；同事务创建 lead+outbox+attempt；Idempotency-Key 与 tenant/site 作用域绑定，同键同 payload 返回原 leadId 且不回显联系方式，异 payload 409；outbox 状态机 pending→delivering→accepted/retry_wait/needs_review/dead_letter/resolved/withdrawn；仅 timeout/429/5xx 重试（有界指数退避 + Retry-After 下限 + 可注入有界 jitter）；401/403/schema mismatch 进入 needs_review；达上限进入 dead_letter 且 error 仅固定错误码；撤回优先：retry_wait 直接取消，投递中撤回时晚到 accepted 记为 `late_accepted_withdrawn` 且不恢复 consent/status/external_ref；新增人工接管 `POST /api/admin/leads/{lead_id}/takeover`（`retry`/`resolve`），要求 `lead.handoff` + CSRF + 站点作用域，撤回 lead 返回 409，人工 retry 仅重新入队仍需源侧 accepted，人工 resolve 不伪造 accepted；审计/事件/错误字段不含联系方式、密文、purpose、receipt。原 `POST /api/admin/leads/{lead_id}/handoff` 改为重新入队并保持原有 202 语义。
- `scripts/lead_outbox_worker.py`：真实交付入口按 source gate fail-closed，当前输出 `BLOCKED_REAL_SOURCE ... no request sent` 并返回退出码 2（测试覆盖）；真实 AICourse 授权合约/签核缺失 → C35 `BLOCKED_REAL_SOURCE`。
- `src/ai_portal/mindos_boundary.py` + 测试：合成任务仅包含 draft 动作、默认 `requiresHumanApproval=true`、禁止自动发布/外联/计费/携带联系方式；Withdraw 取消任务并清空动作、禁止外联；仅具名人工可批准，外联仍需单独人工批准且执行器永远返回 `executed=false`（合成沙箱边界），真实 MindOS 集成保持阻断。
- 回归：既有 lead 测试 `tests/test_portal_http.py::test_lead_requires_consent_and_is_idempotent`、`test_lead_rate_limit`、`tests/test_r2_closure.py::test_lead_notice_and_withdraw`、`tests/test_r3_closure.py::test_lead_and_audit_follow_site_scope`、`tests/test_r1_hardening.py::test_lead_idempotency_rejects_payload_mismatch` → 5 passed；`tests/test_006a_sources.py tests/test_006a_consult.py tests/test_006a_leads.py tests/test_006a_contracts.py tests/test_oidc_negative.py` → 23 passed（17.96s）。

## 006A-05 路由、性能与真机

- 128 路由证据保留：`python scripts/scan_evidence.py --profile 005r5a` → `evidence scan passed`（既有 128 行 route matrix/screenshot/self-check 证据未被改动；新 SHA 未重跑浏览器 128 路由 e2e）。
- 响应式关键路径：未进行 320/390/768/1440 新浏览器脚本验证；API 级 course/program 列表详情由 `test_006a_ops.py` 覆盖，works 分页/详情由 `test_006a_showcase.py` 覆盖，product/faculty/project 既有 typed 列表/详情由 005 系列测试与保留的 128 路由证据覆盖。
- 性能：未在新 SHA 运行 `scripts/r5a_perf_breakdown.py`；仅保留 005R5A 既有基线（ed0fd4f）供对照：cold `/api/me` 713.4ms，warm p50/p95 6.2/10.3ms，BFF `/api/me` p95 56.8ms，fresh admin content list p50/p95 709.6/801.6ms，SSR `/courses` p95 100.8ms，in-process catalog p95 6.4ms/2 queries，SSR concurrency 1/5/20 p95 79.2/174.7/1287.9ms；500ms 建议目标未达成，不是 SLA；未修改 auth TTL。C20 保持 `NOT_RUN`。
- 真机：无 iOS Safari/Android Chrome/微信 WebView 实机记录 → C19 `BLOCKED_DEVICE`；Chromium 视口仿真不等同真机。

## 真实源与真实设备 blocker（持续）

- AICourse / DeepTutor / Career Platform / ai-platform / MindOS 均无 owner/authority/deployedSha/routes/issuer/audience/scope/secretRef/revocation 合同与签核 evidence → `BLOCKED_REAL_SOURCE`（006A-C22/C24/C25/C26/C35 等）；不发送任何真实请求、不伪造许可。
- iOS Safari / Android Chrome / 微信 WebView 真实设备未提供 → `BLOCKED_DEVICE`（006A-C19）。
- 三次同 SHA 严格 TLS、owner SLA 签核与生产发布审批缺失 → `BLOCKED` / `NO_GO`（006A-C38/C39/C40）。
- 新提交已推送 `origin/main`，但截至本报告未观察到新 SHA 的 5-job CI、三次严格 TLS、真实浏览器/真机 artifact；CI run `52320281814` 仅属于 `159fbad`。

## 逐 feature 发布/回滚记录（NO_GO）

| feature | 默认状态 | 决策 | 回滚方式 |
|---|---|---|---|
| CMS 冲突/预览/媒体撤权加固 | 现有代码路径，无新生产 flag | NO_GO（未获生产发布审批） | `git revert 34034f6`；无 schema/迁移变更 |
| 作品 showcase 源与投影（合成） | 既有 `showcase` 开关默认关闭 | NO_GO | `git revert 34034f6`（含 `source_http.py` 若未单独保留） |
| batch-precheck 与 8 站运营脚本/测试 | 仅测试/管理 API，不对外 | NO_GO | `git revert d3335dc`；无数据迁移 |
| 真实源适配加固/合同 | 全部真实源未配置（`BLOCKED_REAL_SOURCE`） | NO_GO | `git revert 34034f6`/`d56ef1f`；不触碰生产配置 |
| FAQ/推荐 deterministic 模块 | 未接入公开路由/Studio，无默认开启 | NO_GO（合同级 fixture） | `git revert 0cc1a8a` |
| Lead outbox 状态机/人工接管 | 真实交付 worker fail-closed；无真实源配置 | NO_GO（仅合成 transport 测试） | `git revert 0cc1a8a`；保留 consent/withdraw tombstone，未新增表，无需数据回滚 |
| MindOS 合成任务边界 | 纯模块，无真实执行 | NO_GO | `git revert 0cc1a8a` |

- 生产发布/DNS/证书/OIDC 注册/feature flags/真实内容均未授权、未改动；如未来授权，先备份隔离库并按 PR 逐个 revert/恢复，停止 outbox worker，保留 consent tombstone。

## 逐项验收

最终状态见 `tests/acceptance-006a.csv`（40 行逐项填写 testedSha、evidence 与允许状态）。
