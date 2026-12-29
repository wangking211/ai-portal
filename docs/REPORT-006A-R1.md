# REPORT-006A-R1 — 跨产品融合、去重与真实接口联调（阶段报告）

- 日期：2026-12-29
- 任务包：`AP-PORTAL-006A-R1_Cross_Product_Reuse_and_Integration_TaskPack_V1.0.zip`
- 基线：Portal `90120b31d291187a4c39ac8955e4b03ecf844ec0`（`origin/main`）；AICourse `eba5c3c7df3e75f824d58bfe304ff180c168518d`（`origin/main`）；ai-platform 工作区观察 HEAD `a873d5f2`（未改动）。
- 本轮 Portal 代码提交：`f85189f3ff28f08d4afa37fd90e010a16fd8982e`（`006A-R1-01`，后端/前端/迁移/测试/配置），文档提交 `2c54b2a`（报告/验收矩阵/合同测试）；均已推送 `origin/main`。
- 本轮 AICourse 提交：`eac8af2b94113710380d2fb8feeacefbb9e4c1b7`（仅 3 个文件：`apps/pc/src/services/portal-intake.contract.ts`、`__tests__/services/portal-intake.contract.test.ts`、`docs/REPORT-006A-R1-AC.md`；其父提交 `441e9d4` 为工作区并行进行的 KOC 工作，与本任务无关，未改动；`eac8af2` 已位于远端 `origin/main` 历史中，远端 HEAD 为并行 KOC 提交 `175ee66`）。
- 环境：Portal 本地 Windows / Python 3.12 / Node 24 / Chromium（未启动真浏览器）；AICourse 本地 Node 24 / Vitest 4.1.10（jsdom，复用既有依赖）；所有 DB 均为隔离 fresh/合成 SQLite；未连接任何真实源、真实数据库或生产环境。
- 证据引用：`tests/test_006a_r1_handoff.py`、`tests/test_006a_r1_consult_api.py`、`tests/test_006a_r1_contracts.py`、`tests/test_006a_leads.py`、`scripts/migration_drill_013.py`、`content/006a-r1/config/{ownership.json,lead_events.json}`、AICourse `__tests__/services/portal-intake.contract.test.ts`；不含 PII/secret。
- 生产状态：**NO_GO**（未授权部署/DNS/认证/feature flags/数据库迁移；真实源、真实设备、真实 TLS/SLA 均未使用；旧 006A/005R5A 证据仅作历史基线引用，不冒充本轮执行）。

## 职责冻结（T00）

- `content/006a-r1/config/ownership.json` 固化 15 项能力归属：招生 CRM/渠道/班期/督学归 `ai-course`（REUSE），课程目录/真人师资归 `ai-course` 投影，AI 师资归 `deeptutor-platform`，身份归 `ai-platform`，Agent 执行归 `mind-os`；Portal 仅 KEEP 品牌 CMS/公开展厅、ADAPT 公开咨询与**技术投递 outbox**（不建 CRM、不拥有 contacted/interested/trial/enrolled 等业务状态）。
- 调用/数据盘点（Portal，隔离代码核查，非生产使用量）：`leads` 仅保存同意、加密联系方式、目的、幂等与 opaque receipt；`lead_outbox` 仅技术投递状态；`handoff_attempts` 仅尝试记录；既有 `/api/public/leads` 与 `/api/public/leads/withdraw` 保持兼容；无新表；本轮 migration 013 仅给既有三表追加 lease/fencing/同意版本/保留期列。真实生产调用量/数据量未接入，未伪造。
- 去重与弃用：未删除任何旧表/旧路径/历史 tombstone；AICourse 既有 `OrganizationLead`、`recruitment.service.ts`、通知/归因/试听/看板均未复制或改写。旧记录兼容通过 migration 013 合成旧数据 drill 验证；真实生产对账未执行。

## AICourse T01/T02（仅纯合同核心，Vitest 7 passed）

- 新增 `portal-intake.contract.ts`（DB-free 决策层）：严格事件校验（schemaVersion=1、sourceSystem=ai-portal、8 站白名单、eventId/consentId 字符集、consentVersion、noticeVersion、purposeCode、consent=true；withdraw 不允许携带 contact/purpose/consent）；联系方式纯校验支持 email-only、E.164 国际号码与既有大陆手机号，不补齐虚假手机号；`sha256` canonical payload 哈希。
- 幂等/冲突：同一 `sourceSystem+siteId+eventId` 同 payload 重试返回原 opaque receipt/sourceLeadRef 且不重复业务动作；同键异 payload 返回 409 且状态不变；同 eventId 不同站点为独立作用域。
- 同意/撤回：withdraw-first 写 tombstone；迟到 submit 返回 `withdrawn_confirmed` 不恢复同意；已接受后 withdraw 写 tombstone；更高 consentVersion 无显式 `reauthorized=true` 返回 409 `reauthorization_required`；显式新版本才可重新建立同意并复用同一 opaque `sourceLeadRef`；仅 `education-consultation` 目的；不同 consentId 隔离。
- 响应最小化：仅 opaque receipt/sourceLeadRef、状态、版本；不含联系方式；`responseContainsPii` 测试通过。
- **未完成/阻断**：Prisma 最小事件 ledger 迁移、`OrganizationLead`/`recruitment.service.ts` 事务接线、版本化 `/api/integrations/portal/v1/*` 路由、真实/隔离 PostgreSQL 并发与旧接口历史回归均未执行（NOT_RUN）；真实 AICourse owner/部署 SHA/签核/服务身份 BLOCKED_REAL_SOURCE。不得将本纯合同模块当作真实接口联调完成。

## Portal T05/T06（commit `f85189f`）

- Migration `013_portal.sql`：`lead_outbox` 增加 `lease_owner`、`lease_expires_at`、`fencing_token`、`updated_at` 与 due 索引；`leads` 增加 `consent_id`、`consent_version`、`retention_expires_at`、`retention_purged_at`；不新增表、不改写历史行。`scripts/migration_drill_013.py` 在合成 012-era DB 上完成备份（sha256 复核）/升级 013 两次幂等/列与索引检查/旧列数据不变/恢复备份匹配 012，integrity ok（`tests/test_006a_r1_handoff.py::test_006a_r1_migration_013_backup_upgrade_restore_drill`）。
- `lead_handoff.py`：outbox claim 改为 lease + 单调 fencing token；transport 调用在 DB 事务/锁外；到期 lease 可被其他 worker 回收，旧 worker 晚到 finalize 返回 `fenced` 且不覆盖状态；双 worker 在租约有效期内不重复投递；`process_outbox` 使用 due 公平查询，未到期 retry_wait 不再阻塞后续 due 事件；原有有界指数退避/Retry-After/429/5xx/timeout 重试与 dead-letter/needs_review 保留；事件仅含 id/状态/固定错误码/operation/fencingToken，无联系方式/密文/purpose/receipt。
- 撤回传播：`withdraw` 先本地写 tombstone 并取消 handoff 投递/尝试，再创建独立 `operation='withdraw'` outbox 事件（无 contact/purpose/receipt），由 worker 推送直至源确认 → `consent_state='withdrawn_confirmed'`；503 等可重试；晚到 handoff accepted 记录 `late_accepted_withdrawn`，不恢复 consent/status/external_ref；重复 withdraw 幂等不重复创建事件/不重复递增 consentVersion。
- 保留期清理：`purge_expired_leads` 对到期且终态（accepted/resolved/dead_letter/withdrawn）且无活动投递事件的 lead 清空 `contact_encrypted`/`purpose` 并记录 `retention_purged_at`，保留 id/哈希/tombstone；活动中的 pending lead 不会被清理。
- 公开咨询收敛：新增 `POST /api/public/consult/recommendations`（BFF 公开路由，Host binding 决定 site/tenant/locale，忽略 body 的 siteId/locale/tenantId 覆盖；无需/不接受联系方式，不创建 lead）；仅从本站已发布 course/program 投影匹配，最多 3 个候选，返回 `consultOnly=true`、`requiresContact=false`、`ruleVersion`、`uncertain`、`message`、候选 `entityId/revision/title/reason/sourceRef/publicPath`；未发布/跨站候选不出现；学费/录取/签证/就业等输入与无匹配返回“不确定，建议咨询”；投影不可用时降级返回空候选 `degraded=true`；响应 `Cache-Control: no-store`。`consult.py` 纯规则继续作为安全降级，不作为第二套教育专业推荐权威。
- Next.js 前端：新增 `frontend/components/PublicConsult.tsx`（目标/基础/可投入时间/适合人群，展示候选、版本、来源引用、详情链接、仅咨询与降级提示，不要求留资），`/contact` 页渲染；`frontend/lib/proxy.ts` 仅允许 `POST /api/public/consult/recommendations`。`npm run lint`（`next typegen && tsc --noEmit`）通过。
- 测试：`pytest tests/test_006a_r1_handoff.py tests/test_006a_leads.py` → 5 + 3 passed；`pytest tests/test_006a_r1_consult_api.py` → 2 passed；`frontend npm run lint` → 通过；AICourse `vitest run __tests__/services/portal-intake.contract.test.ts` → 7 passed。

## T07/T08/T09 状态

- 身份/RP：复用现有隔离 OIDC 负向测试（缺失 PKCE/错误 redirect 拒绝）与本地 RP 会话/退出测试；真实产品 RP 注册、机构映射、统一 subject/角色/权益与真实服务身份 issuer/aud/scope/签核未完成 → `BLOCKED_REAL_SOURCE`（C33/C34/C36）。
- MindOS：保留 006A 合成任务边界（draft-only、withdraw 取消、具名人工批准外联、执行器永不自动发布/发送/计费）；未复用 AICourse 业务 API 写回，未做真实 MindOS 联调 → C37/C39 NOT_RUN，C38 仅合成合同 fixture。
- 浏览器/移动/性能：Next.js 咨询组件仅通过类型检查，未启动真浏览器闭环，未在新 SHA 做移动端浏览器/响应式实拍；性能未在新 SHA 重跑（保留 005R5A 基线，500ms 为建议非 SLA，未放宽权限缓存）；真机三端缺失 `BLOCKED_DEVICE`；新 SHA 双仓 CI 未观察、三次同 SHA 严格 TLS/SLA 缺失 → BLOCKED。
- 发布门禁：生产保持 NO_GO；无部署/DNS/认证/flag/真实数据变更；回滚可按 Portal `f85189f`、AICourse `eac8af2` 独立 revert；migration 013 以备份恢复演练为回滚依据；AICourse 纯合同文件可单独 revert；未删除历史记录/tombstone。

## 逐项验收

见 `tests/acceptance-006a-r1.csv`（45 行；无 PASS_REAL、无伪造真实源/设备/TLS 证据）。
