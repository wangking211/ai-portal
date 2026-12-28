# REPORT-005R4 — 005R4 证据收口（R5-00）

- 日期：2026-12-28
- 任务包：`AP-PORTAL-005R4_Atomic_CMS_CI_Recovery_MultiSite_Pilot_TaskPack_V1.0.zip`（按 005R5 R5-00 要求补录）
- baseline SHA：`aba811cf7264a2376a483357bac2e853d92a88a3`（005R3 后提交）
- tested SHA：`7e72149ebb30f840f61bb8166cd9924e15af5905`
- deployed SHA：无。005R4 **未部署到生产**；本次只在本机与 GitHub Actions 隔离 `portal.test` 环境执行，未修改生产 DNS、认证、feature flags、真实师生资料或对外开放内容。
- 原验收矩阵：`tests/acceptance-005r4.csv`（49 项，由 R4 任务包矩阵逐项回填）
- CI：<https://github.com/wangking211/ai-portal/actions/runs/52215178910>（5 jobs 全部 success）
- owner / 发布批准：未指定；无 owner GO 批准，feature 默认 `NO_GO`

## 状态汇总

`tests/acceptance-005r4.csv` 49 项统计：

| 状态 | 数量 | 说明 |
| --- | ---: | --- |
| `PASS_FIXTURE` | 27 | 事务/并发/目录/权限/扫描等后端与隔离 CI fixture 证据 |
| `NOT_RUN` | 11 | 缺少 R4 浏览器 UI 闭环：typed locale 回滚、六类编辑器 UI、8 站、作品 UI、移动端证据等 |
| `BLOCKED_REAL_SOURCE` | 8 | 真实源 manifest/签名/课程/师资/作品/pilot/006 合同未获源 owner 授权 |
| `BLOCKED` | 1 | 三次同候选 HTTPS 与 owner 批准 SLA 未完成 |
| `BLOCKED_DEVICE` | 1 | 无 iOS Safari / Android Chrome / 微信 WebView 真机 |
| `NO_GO` | 1 | 无 owner 审批，默认关闭 |

**不得**把后端 fixture 测试通过写成 UI 验收通过，也不得把隔离 CI 写成生产上线。

## CI 与 R4-00 CI 18 恢复

### 原失败证据（aba811c）

GitHub Actions run `51973604006`（push `aba811c`）的 python job `160693858474` 失败，前端 job 成功，其余 job 被跳过。失败摘要：

```text
FAILED tests/test_005r1.py::test_concurrent_revision_cas_and_import_fault_injection
sqlite3.IntegrityError: UNIQUE constraint failed: content_revisions.entity_id, content_revisions.revision
```

完整日志保留在本地取证目录（脱敏），仓库不提交原始 CI 日志。失败测试未被删除、跳过或通过 rerun 掩盖。

### 修复后同 SHA CI（7e72149）

run `52215178910`，head SHA `7e72149ebb30f840f61bb8166cd9924e15af5905`，created `2026-12-28T03:13:07Z`：

| job | job id | 结果 | 关键输出 |
| --- | --- | --- | --- |
| python | `161468023442` | success | `204 passed, 1 skipped`；`1 skipped` 是 `AI_PORTAL_BENCH=1` opt-in benchmark；并发门禁 repeat 1/2/3 各 `14 passed`；`wheel smoke passed` |
| frontend | `161468023851` | success | `npm ci`、`lint`、`typecheck`、`build` 成功 |
| staging | `161469384608` | success | `staging-access-noindex PASS`，staging 访问门禁通过 |
| browser | `161469384612` | success | 003 legacy 与 005R3 两套 fresh-state、同 BUILD_ID；003 全部 PASS；005R3 `11 PASS_FIXTURE`；自检 FAIL 非零；两份 evidence scan passed；artifact `portal-browser-e2e` id `18017314703` |
| tls | `161469384634` | success | 10 个隔离 HTTPS 场景 PASS；`tls-revoke-timing maxRejectMs=44943`；`ownerSlaApproved=false` |

本机补充复验（2026-12-28，`7e72149` 工作树）：

- `python -m pytest -q -p no:cacheprovider tests/test_005r4_atomic.py`：**14 passed**（164.39s，Windows 10 / Python 3.12.9 / SQLite 3.45.3）。
- 本机未安装同版本 Chromium（下载受限），R4 期间未重跑浏览器；上表 browser 证据来自同 SHA GitHub Actions Linux Chromium 161。

### 事务与并发证据

`tests/test_005r4_atomic.py` 包含 14 个测试：

- `test_paused_reader_cannot_allocate_a_stale_revision`：暂停 reader 后 writer 抢跑，CAS 409，不分配重复 revision。
- `test_barrier_edits_thirty_rounds`（30 轮 barrier + 独立连接）、`test_two_processes_ten_rounds`（10 轮多进程）。
- `test_http_concurrent_revisions_thirty_rounds`、`test_http_busy_writer_returns_503_without_writing`（busy 受控 503）。
- `test_fault_between_revision_insert_and_entity_update_rolls_back`、`test_import_fault_at_receipt_leaves_nothing`（fault 注入全回滚，无 receipt/pointer 变化）。
- `test_import_replay_scope_expiry_and_manual_edit`（同 proof/receipt 幂等、不同 hash/scope/过期 409、手工修改竞争 snapshot 重核）。
- `test_binding_create_once_and_overwrite_needs_version`、`test_rollback_and_withdraw_race_then_global_revoke_never_revives`、`test_conflict_resolution_races_rollback_and_archive_never_revives`。
- `test_verified_product_marketing_revision_keeps_claims`：verified claims 保留，API 与 DB 一致。

`tests/test_005r3.py` 另有产品 registry/claims 与师资源事实只读的后端负测。上述均为 **fixture**；真实源签名、真实课程/offer/师资/作品未联调（见下文）。

## R4-05 目录性能 benchmark（opt-in 实跑）

运行命令（2026-12-28，本机 Windows 10、Python 3.12.9、SQLite 3.45.3、AMD64、普通桌面负载，TestClient 进程内计时）：

```text
AI_PORTAL_BENCH=1 AI_PORTAL_BENCH_LABEL=r5-closure python -m pytest -q -s tests/test_005r4_catalog.py::test_catalog_benchmark_10k
1 passed in 174.60s
```

- fixture：10,000 entities；scopes `demo-tenant-a:org-a` 2500、`demo-tenant-a:org-x` 2500、`demo-tenant-b:org-b` 2500、`demo-tenant-c:org-c` 2000、`platform:template` 500；每 25 条绑定 editor 站点；pageSize=50。
- editor keyset 全量遍历：3100 items / 62 pages，无重复/无越权。
- 证据文件（本地脱敏，不入库）：`evidence/005r4-catalog-bench-r5-closure.json`。

| case | items | p50 ms | p95 ms | queries/request | peak traced KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| platform first page | 50 | 617.2 | 979.5 | 10 | 360.7 |
| platform page 42 | 50 | 838.9 | 920.5 | 10 | 346.7 |
| platform type=product | 50 | 736.0 | 874.8 | 10 | 347.4 |
| platform search `100%_通过` | 50 | 919.6 | 1017.7 | 10 | 355.7 |
| editor first page | 50 | 812.0 | 866.4 | 9 | 341.7 |
| editor siteId filter | 50 | 616.7 | 852.3 | 10 | 319.0 |
| editor search `条目 1` | 50 | 691.9 | 882.4 | 9 | 351.1 |
| auth/session baseline (`GET /api/admin/content/conflicts`) | - | 757.5 | 876.2 | - | - |
| store `catalog_page` only (search, 50 rows) | 50 | 5.8 | 11.0 | - | - |

说明与结论：

- `EXPLAIN QUERY PLAN` 确认使用 `idx_content_entities_catalog (entity_type,stable_slug,entity_id)` 与 `idx_content_bindings_entity (entity_id,site_id)`；无旧全表扫描/排序临时表。
- **HTTP p95 852–1018 ms，未达到任务包建议目标 ≤500 ms**；但同一环境下无关的 auth/session baseline 也是 757 ms p95，纯 `store.catalog_page` 仅 5.8/11.0 ms。说明该数值主要受 TestClient/请求栈与桌面环境影响，不能当作生产服务时延。需要真实 Uvicorn（或部署环境）+ 多次采样的近似生产测量，才能判断 500 ms 建议目标是否可达。
- 无历史同条件 baseline 数据，不能声称相对旧实现加速比例；`queries/request` 9–10 包含鉴权/目录等请求内查询，不是 SQL 迭代 N+1 的证据，但需要后续在真实 HTTP 服务中确认。
- 任务包明确：50 条/页 p95≤500 ms 是**建议目标，非批准 SLA**；本次不将其记为达标或 SLA 批准。

## Migration 011 → 012 备份升级与恢复

脚本：`scripts/migration_drill_012.py`（新增，使用 `content_migration_drill` 的合成 009 fixture，不含生产数据）。

运行：

```text
python scripts/migration_drill_012.py --workdir <empty temp dir> --out evidence/005r4-migration-011-012.json
exit 0
```

结果（2026-12-28 本机，evidence 文件本地保存）：

- 构造 011 schema + 数据，011 备份一致（`sqlite3.Connection.backup`），备份 SHA-256 记录；升级前无 012 索引。
- 应用 012 后：`idx_content_entities_catalog` 与 `idx_content_bindings_entity` 创建；`migrations` 含 001–012；再次执行迁移幂等（前后行摘要/索引一致）；数据表摘要与升级前一致；`PRAGMA integrity_check = ok`、`foreign_key_check = 0`。
- `EXPLAIN QUERY PLAN`：目录排序 `SCAN content_entities USING COVERING INDEX idx_content_entities_catalog`；binding 查询 `SEARCH content_site_bindings USING COVERING INDEX idx_content_bindings_entity (entity_id=?)`。
- 从 011 备份恢复：schema migrations 仅 001–011、无 012 索引，全部表摘要/索引与升级前一致，`integrity_check = ok`。
- 回滚路径：SQLite 备份恢复；若仅回退 012，可 `DROP INDEX idx_content_entities_catalog; DROP INDEX idx_content_bindings_entity; DELETE FROM schema_migrations WHERE filename='012_portal.sql';`（脚本验证的恢复路径是完整备份恢复）。

此演练不连接生产数据库；生产备份/恢复仍由既有 `/usr/local/bin/ai-portal-backup.sh` 与部署前备份负责，本报告不宣称已对生产执行 012。

## R3 未完成项与 R4 新增/未完成映射

详见 `tests/acceptance-005r4.csv`。要点：

- **已补**：CI 18 原失败复现与确定性修复；30 轮/10 进程/HTTP 并发；导入 proof/receipt/snapshot/receipt fault；binding expectedVersion；publish/rollback/withdraw/global revoke 竞争；verified claims；SQL keyset 与游标/搜索/scope 隔离；10k benchmark 实跑；011→012 备份升级/恢复演练；CI 两套浏览器 + evidence scan 门禁。
- **仍未完成（NOT_RUN）**：typed locale 两 release/手动回滚 UI；六类编辑器 UI 全链路（课程模块增删排序/学时、培养方案引用、产品/师资/项目 UI）；四动作冲突 UI；8 站隔离 seed 与差异化、32 视口 128 截图、课程/产品/项目/师资详情、作品中心 UI 全流程与撤权、移动端/真机；均在 R5 的 R5-01～R5-05 逐项处理。
- **真实源（BLOCKED_REAL_SOURCE）**：`config/source_manifest.json` 所有源仍未获得实际 repo/owner/deployedSHA/route/schema/auth 与签名凭据；未调用生产 token，未接入真实 AICourse/DeepTutor/Career/ai-platform 源。计划由 R5-06 逐仓核验。
- **TLS/owner**：7e72149 单次隔离 TLS 10 场景通过，撤权最大延迟约 44.9s；**不是** 3 次同候选证据，`ownerSlaApproved=false`，仍 `NO_GO`。

## 8 站、作品中心、移动端

- 8 站隔离 seed/CMS 主题、32 视口×路线≥128 截图、课程/产品/项目/师资详情、作品中心完整 UI：**NOT_RUN**（R4 未产生新证据；R5-02～R5-05 继续）。
- 作品中心后端策略负测：`tests/test_innovation_ap01.py` 覆盖默认 flag off、draft 不匿名、source 不可用 fail-closed、跨租户/非贡献者拒绝、未成年/商业授权拒绝、未知 host/XSS、Career profile 来源校验（`PASS_FIXTURE`）；**UI 全流程与完整撤权/缓存复验未执行**。
- 真机 iOS Safari/Android Chrome/微信 WebView：**BLOCKED_DEVICE**（无设备/真机环境）。

## 真实源 manifest

`config/source_manifest.json` 各源状态均为 `BLOCKED_REAL_SOURCE`。本次只读检查 Portal 仓与公开 GitHub 关键词搜索，不足以证明源接口存在/可用；未填写伪造 owner/deployedSha/route/签名。R5-06 的真实源任务：

- AICourse：published catalog + sourceCourseId/revision/digest + approved outline/offer（validUntil/scope）/entitlement；
- DeepTutor/AICourse：faculty grant（purpose/public name/claims/portrait/tenant/org/site/expiry/revoked/version）与 AI tutor 版本；
- Career public-profile 与 AICourse work publishable projection、contributor consent、成年确认与媒体授权；
- ai-platform registry launch/identity；MindOS approved FAQ/任务/草稿；
- 所有源端均需 owner 在授权隔离环境提供实际 route/method/schema/contractVersion、签名 audience/issuer/TTL/expiry 证据；未取得前 R5-06 对应项保持 `BLOCKED_REAL_SOURCE`。

## 发布判定（feature 独立）

| 功能 | 判定 | owner | 说明 / 回滚计划 |
| --- | --- | --- | --- |
| Content Studio 原子写/导入/发布后端（R4 修复） | `NO_GO` | 未指定 | fixture 与 CI 通过；UI 未全覆盖、owner 未批；回滚：恢复上一部署包与 SQLite 备份、关停相关 endpoint/flags |
| Typed Editor UI 全链路（六类实体与冲突） | `NO_GO` | 未指定 | 多个 UI 验收 `NOT_RUN`；默认 flag 关闭 |
| 多站 8 主题/SEO/移动内容运营 | `NO_GO` | 未指定 | 未执行 isolated seed 与截图；仅 `portal.test` 环境可继续 |
| 作品中心 `showcase` | `NO_GO` | 未指定 | feature flag 默认关闭；仅后端策略 fixture 通过 |
| 真实源接入（课程/师资/作品/registry/FAQ） | `BLOCKED_REAL_SOURCE` | 各源 owner | 未签核，无生产 token；不得开启 `enrollOpen` 或激活 showcase |
| 生产发布/flag/DNS/认证变更 | `NO_GO` | deploy owner | 本报告不授权任何生产变更；owner 书面批准前默认关闭 |

## 下一阶段 006 入口

- 006 需先获得：approved FAQ/知识条目与版本、lead intake 合同（最少字段/consent/withdraw 幂等传播/异常人工升级规则）、真实源 owner 签核；本轮未实现智能咨询/推荐/归因/线索跟进/转化。
- 不重复业务系统权威：教务排课归 AICourse，AI 助教归 DeepTutor，MindOS 仅数字员工任务与草稿；Portal 不复制主数据、不创建交易/支付/录取承诺。
- 需补：真实源双 tenant×双 org 负测、成人课程+授权导师/AI 导师+成年作品闭环、owner 三次同 SHA HTTPS/SLA 批准、8 站内容与移动证据（R5-01～R5-08）。
