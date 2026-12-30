# REPORT-006B-01-R3A-B02B2B2A — Isolated Revocation Ingress & Live Auth Gates

- 日期：2026-12-30
- 基线：`75cb440`（`origin/main`，审计事务优化文档提交；代码基线 `e273a37`；此前 B02B2A `d1f94ad` 与 B02B2B1 `7b4179a` 均已合入）
- 任务包：`AP-PORTAL-006B-01-R3A-B02B2B2A_Isolated_Revocation_Ingress_and_Live_Auth_Gates_V1.0.zip`
- 环境：本地 Windows / Python 3.12 / 真实产品迁移 001–023、真实 `audit.py`、真实 `portal_app` host/surface middleware、隔离临时 DB、FastAPI TestClient；无真实网络/真实凭据/真实 PII/生产部署。
- 边界：本包仅交付 **test-only isolated ingress adapter 候选**，不默认在 `portal_app.py` 注册；不新增业务/技术表、不改 022/023；真实 AICourse 签名协议、平台服务身份/事件总线接入未确认，真实事件双站端到端、PII 清理、重授权与未成年人 gate 仍待后续；生产 `NO_GO`，真实源 `BLOCKED_REAL_SOURCE`。

## 任务包核对与实施

- 任务包 12 个文件 `SHA256SUMS` 本地逐项 `ALL_OK`。
- 按 README 将 `implementation/showcase_revocation_ingress.py` 复制为 `src/ai_portal/showcase_revocation_ingress.py`（安装候选，未在 portal_app 默认注册）；`tests/fixtures/*` 未覆盖产品源码。
- 对候选 adapter 做了小范围防御加固：校验 `PilotKey` 类型、key_id 为字符串、tenant 引用非空/无空白/无控制字符/长度受限；事务包装层在 `RevocationError` 分类之外对 `sqlite3.Error/OSError/其他异常` 一律 fail-closed 返回 503 + `Retry-After: 2`，不泄露内部细节。
- 未改动 `showcase_revocation.py`、`023_portal.sql`、`022_portal.sql`、`audit.py`；当前仍为 23 migrations / 40 tables / 14 triggers，零新 schema。
- 任务包自带 `tests/verify_ingress.py` 在本机 Windows 上出现 9/10 个 `tearDown` `PermissionError`：其 fixture 使用 `with sqlite3.connect(self.db)` 未真正关闭连接，Windows 无法删除仍打开的 SQLite 文件（类型错误发生在临时目录清理阶段，不是 HTTP 断言失败）。未修改任务包；产品测试使用 `contextlib.closing` 与真实迁移重新覆盖全部场景并通过。

## 产品测试（`tests/test_006b01r3a_b02b2b2a.py`）

1. **注册门禁、密钥注册与真实 middleware（A02/A03/A04）**
   - `register_isolated_revocation` 仅在 `app_env="test"` 且 `enabled is True` 注册；test+false、production、staging、development、unknown 全部返回 False 且路径 404。
   - 拒绝空 registry/空 key_id/空或带空白 tenant/非 `ai-course` 产品/短 secret/重复 secret/无效有效期；registry 超过 64 个 key 也会在注册时拒绝。
   - 在真实 `create_portal_app` 上显式注册后：未知 Host、admin surface Host 仍被真实 host/surface middleware 返回 404；`/api/test/showcase-revocation` 只在 public host 的允许路径下可达，不绕过现有 middleware。
   - 过期 key、`sent_at` 超出 ±300s、未知 key、错误 secret、缺 header、重复 key-id header、body 篡改均 401；同租户轮换 key 可用；tenant-a key 签名 tenant-b body 为 403，tenant-b key 独立处理；重签重试返回同 ACK 且不新增 receipt/audit。
2. **签名协议、契约拒绝、ACK 语义与公开读否决（A05/A06/A08）**
   - 真实 023 事务：事件撤回 corporate + lab 两站同一 tenant/work/revision/grant_ref/grant_version 的 listing；tenant-b listing 不受影响；audit 两行仅 actor/tenant/resource/action/detail=None，无 grant/work/revision/event/标题/贡献者/秘密。
   - 首次及重复投递均返回 200 `{"status":"accepted"}`，`Cache-Control: no-store`，无撤回数量或标识；同 event_id 改 work 返回 409；非法/重复 JSON key/NaN/非法 UTF-8/超深嵌套/非对象 400；坏版本/额外字段/未知事件类型 422；8193 bytes 413；非严格 Content-Type/gzip encoding 415。
   - 事件前真实 public works detail 200；事件后 detail 404、列表不含作品、sitemap 排除 work-ingress、pages 仍 200；无真实浏览器端到端（A08 保持 PARTIAL_FIXTURE，媒体/profile/rollback 由 B02B1/B02B2B1 产品回归覆盖）。
3. **故障原子性与重试（A07）**
   - audit_events 触发器注入第二站失败 -> 503 + `Retry-After: 2` + no-store；receipt=0，两站状态/edit_version 均保持原值。
   - 注入连接工厂 `sqlite3.OperationalError` -> 503；另一连接 `BEGIN IMMEDIATE` 持锁 -> 503；解除故障/释放锁后重试 200，两站精确撤回且 audit=2。

## 验收结果

| 编号 | 状态 | 说明 |
|---|---|---|
| A01 | PASS_FIXTURE | 基线 B02B2A/B02B2B1 已合入且 CI #48/#49/#53 五 job success；023 与零新 schema 保持；产品测试与旧 022/023 回归通过 |
| A02 | PASS_FIXTURE | test+explicit enabled 才注册；其他 env 全部不注册 404；实际 host/surface middleware 不绕过 |
| A03 | PASS_FIXTURE | 服务端 key→product/tenant authority；跨租户 403/未知 key/坏签名/篡改/缺头 401；不从请求构造 authority |
| A04 | PASS_FIXTURE | 时间窗、key 有效期、轮换 key、重签重试、重复密钥拒绝、歧义 header 拒绝；真实密钥管理留 B02B2B2B |
| A05 | PASS_FIXTURE | 流式 size cap/Content-Type/encoding/UTF-8/duplicate keys/非法数字/超深/非对象/事件字段与版本全部拒绝 |
| A06 | PASS_FIXTURE | ACK 仅提交后返回；精确跨站撤回与审计；无主体/授权/数量泄露；重复同 ACK 不增审计；冲突 409 |
| A07 | PASS_FIXTURE | 审计故障/连接异常/忙锁均 503 + Retry-After 2，无部分提交；重试后两站精确撤回 |
| A08 | PARTIAL_FIXTURE | 事件前/后 public works/详情/sitemap/pages 已验证，跨租户隔离；B02B1/B02B2B1 覆盖媒体/profile/rollback；无真实浏览器/真实源端到端 |
| A09 | BLOCKED_REAL_SOURCE | evidence/SOURCE_INVENTORY.md：ai-platform 有 foundation-auth 原语但无共享 durable event bus/runtime；AICourse handler 不可核实；未执行真实双站源事件 E2E |
| A10 | NOT_RUN | B02B2C：隐私 inventory/最小 tombstone/共享媒体/备份恢复/再授权/未成年人 gate 均未实施 |
| A11 | PARTIAL_FIXTURE | GitHub Actions run #55（`52754273633`，head `4318820`）python/frontend/browser/tls/staging 五 job 全部 success；python job 全量 pytest + atomic + wheel smoke；browser job 仅既有 003/005R3/005R5A，**无 B02B2B2A 专项双站浏览器场景**，不视为专项浏览器通过 |
| A12 | PASS_FIXTURE | 报告/矩阵/evidence 诚实记录；无生产部署/生产迁移/真实个人信息/真实凭据 |

矩阵文件：`tests/acceptance-006b01-r3a-b02b2b2a.csv`（12 行）。

## 本地验证结果

- 新增产品测试 `pytest tests/test_006b01r3a_b02b2b2a.py -q` → **3 passed**（7.53s）。
- 相关回归 `pytest tests/test_006b01r3a_b02b2b2a.py tests/test_006b01r3a_b02b2b1.py tests/test_006b01r3a_b02b2a.py tests/test_006b01r3a_b02b1.py tests/test_006b01r3_contracts.py tests/test_migration_hardening.py tests/test_audit_transaction_boundaries.py -q` → **36 passed, 61 subtests passed**（79.82s）。
- 本地 wheel/compile 与其他套件未在本窗口重复运行完整 pytest；同一代码提交 `4318820b7b0b2d0a5f3e1f1025a70c5a0ae6c905` 的 GitHub Actions run **#55**（`52754273633`）python/frontend/browser/tls/staging 五 job 全部 success（2026-12-30 经 GitHub API 复核），python job 执行全量 pytest、atomic 与 dist wheel smoke；browser 仍仅既有套件，无 B02B2B2A 专项双站浏览器场景。
- 真实源 inventory 已补记于 `evidence/SOURCE_INVENTORY.md`（未修改任何上游仓库或凭据）。

## 后续边界

- B02B2B2B：真实 AICourse 授权撤权 outbox、真实内部入口/服务身份（优先 foundation-auth 的 scoped service token/JWT 或既有事件框架）、签名/密钥轮换评审、两站+第二租户真实隔离源试点；不可把本包测试 HMAC 当生产协议。
- B02B2C：最小化 tombstone/PII 与共享媒体清理、备份恢复防复活、新 revision 重授权、未成年人默认禁止 gate。
- 生产仍 `NO_GO`；真实源仍 `BLOCKED_REAL_SOURCE`；R4-PREP 归档未改动；`frontend/AGENTS.md` 保持未跟踪未提交。
