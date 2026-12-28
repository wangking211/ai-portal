# REPORT-005R5 — 运营内容、八站体验与试点验收（阶段报告）

- 日期：2026-12-28
- 任务包：`AP-PORTAL-005R5_Portal_Content_Operations_and_Multisite_Pilot_TaskPack_V1.0.zip`
- baseline SHA：`7e72149ebb30f840f61bb8166cd9924e15af5905`
- 本阶段新增提交：`2cf2b70`（R5-00 收口）、`960cf2c`（R5 验收矩阵/阶段报告）、`0f83d15`（8 站 dry-run mapping）、`014f2b2`（隔离 draft seed）
- deployed SHA：无。本阶段未部署生产，未修改生产 DNS/认证/feature flags/真实师生资料/对外发布；已有生产部署沿用此前 `1bf56a3`，不属于 005R5 上线。
- 环境：Windows 10，Python 3.12.9，SQLite 3.45.3，Node 24.15.0（本地）；GitHub Actions Linux/Python 3.12.16/Node 22/Chromium 161（CI 隔离 `portal.test`）。
- 验收矩阵：`tests/acceptance-005r5.csv`（43 项）
- 包完整性：`python tests/verify_pack.py`（PYTHONUTF8=1）→ `PASS pack only: 9 tasks, 43 NOT_RUN checks, 8 sites, 57 site-course references`；本阶段未改写任务包原文件。

## 状态汇总

| 状态 | 数量 |
| --- | ---: |
| `PASS_FIXTURE` | 7 |
| `NOT_RUN` | 25 |
| `BLOCKED_REAL_SOURCE` | 8 |
| `BLOCKED` | 1 |
| `BLOCKED_DEVICE` | 1 |
| `NO_GO` | 1 |

R5-00 已完成并给出实际证据；R5-01～R5-07 仍为未执行/受阻项，不把后端 fixture 或旧 003/005R3 证据当作 R5 UI 验收通过。

## R5-00 — 005R4 证据收口（已完成，fixture/隔离环境）

### R4 报告、矩阵与 CI

- 新增 `docs/REPORT-005R4.md`、`tests/acceptance-005r4.csv`（49 项逐项回填）、`scripts/migration_drill_012.py`、`tests/test_005r5.py`。
- CI `7e72149`：<https://github.com/wangking211/ai-portal/actions/runs/52215178910>，5 jobs 全部 success：
  - python `161468023442`：`204 passed, 1 skipped`（1 skipped 为 `AI_PORTAL_BENCH=1` opt-in）；并发门禁 repeat 1/2/3 各 `14 passed`；`wheel smoke passed`。
  - frontend `161468023851`：成功。
  - staging `161469384608`：`staging-access-noindex PASS`。
  - browser `161469384612`：003 legacy 全 PASS；005R3 `11 PASS_FIXTURE`；自检 FAIL 非零；两份 evidence scan passed；artifact `portal-browser-e2e` id `18017314703`。
  - tls `161469384634`：10 场景 PASS；`tls-revoke-timing maxRejectMs=44943`；`ownerSlaApproved=false`。
- 原 CI 18 失败（run `51973604006`，`aba811c`，python job `160693858474`）已在 `REPORT-005R4.md` 记录：`tests/test_005r1.py::test_concurrent_revision_cas_and_import_fault_injection` → `sqlite3.IntegrityError: UNIQUE constraint failed: content_revisions.entity_id, content_revisions.revision`；测试保留，无跳过/rerun 掩盖。
- 本地复验 `tests/test_005r4_atomic.py`：**14 passed**（164.39s）；`tests/test_005r5.py`：**3 passed**（1.21s）。

### R5-00-02 10k benchmark（实跑，未达建议目标）

命令：`AI_PORTAL_BENCH=1 AI_PORTAL_BENCH_LABEL=r5-closure python -m pytest -q -s tests/test_005r4_catalog.py::test_catalog_benchmark_10k`

- 结果：`1 passed in 174.60s`；证据（本地脱敏，gitignore）`evidence/005r4-catalog-bench-r5-closure.json`。
- 机器/环境：Windows 10（10.0.19045），Python 3.12.9，SQLite 3.45.3，AMD64；普通桌面负载；TestClient 进程内计时，**非生产服务/SLA**。
- fixture：10,000 entities，5 scopes；pageSize=50；editor keyset 遍历 3100 items / 62 pages，无重复、无越权。
- p50/p95（ms）：

| case | p50 | p95 | queries/request | peak traced KiB |
| --- | ---: | ---: | ---: | ---: |
| platform first page | 617.2 | 979.5 | 10 | 360.7 |
| platform page 42 | 838.9 | 920.5 | 10 | 346.7 |
| platform type=product | 736.0 | 874.8 | 10 | 347.4 |
| platform search `100%_通过` | 919.6 | 1017.7 | 10 | 355.7 |
| editor first page | 812.0 | 866.4 | 9 | 341.7 |
| editor siteId filter | 616.7 | 852.3 | 10 | 319.0 |
| editor search `条目 1` | 691.9 | 882.4 | 9 | 351.1 |
| auth/session baseline (`GET /api/admin/content/conflicts`) | 757.5 | 876.2 | - | - |
| store `catalog_page` only (search, 50 rows) | 5.8 | 11.0 | - | - |

- `EXPLAIN QUERY PLAN`：platform `SEARCH e USING INDEX idx_content_entities_catalog ((entity_type,stable_slug,entity_id)>(?,?,?))`，editor scope 另有 `SEARCH b USING COVERING INDEX idx_content_bindings_entity (entity_id=? AND site_id=?)`；search/查询均使用新索引。
- 结论：**HTTP p95 852.3–1017.7 ms，超过 500 ms 建议目标，不能记为达标**。无关 auth/session baseline 为 p50 757.5 / p95 876.2 ms，而纯 `store.catalog_page`（search, 50 rows）为 p50 5.8 / p95 11.0 ms；主要耗时不在目录 SQL，而在 TestClient/请求栈/本机环境。无历史同条件基线数据，不能宣称相对旧实现提升比例；**500 ms 仅为建议目标（非批准 SLA，报告旧文中的 “50ms” 为笔误）**，测量仅 TestClient 本机非生产，真实近似生产 HTTP 分解待做（005R5A A7）。

### R5-00-03 011 → 012 备份升级与恢复（PASS_FIXTURE）

命令：`python scripts/migration_drill_012.py --workdir <empty temp> --out evidence/005r4-migration-011-012.json` → exit 0。

- 合成 011 schema（基于 `content_migration_drill` 的 009 fixture + 010/011，不含生产数据），一致备份并记录 SHA-256。
- 应用 012：创建 `idx_content_entities_catalog`、`idx_content_bindings_entity`；再次迁移幂等；全部表数据摘要与升级前一致；`integrity_check=ok`、`foreign_key_check=0`。
- `EXPLAIN`：目录 `SCAN content_entities USING COVERING INDEX idx_content_entities_catalog`；binding `SEARCH content_site_bindings USING COVERING INDEX idx_content_bindings_entity (entity_id=?)`。
- 备份恢复：schema migrations 仅 001–011，无 012 索引，表数据/索引与升级前完全一致，integrity ok。
- 回滚：恢复 011 备份；若只回退 012，可 `DROP INDEX idx_content_entities_catalog; DROP INDEX idx_content_bindings_entity; DELETE FROM schema_migrations WHERE filename='012_portal.sql';`。
- `tests/test_005r5.py::test_012_migration_drill_backs_up_upgrades_and_restores_011` 固化此演练。

### R5-00-04 同 SHA TLS / owner SLA（BLOCKED）

- `7e72149` 仅有一次 TLS job `161469384634`：10 场景 PASS，`maxRejectMs=44943`，`ownerSlaApproved=false`。
- 三次独立同 SHA TLS、owner 批准 SLA 均未完成 → 状态 `BLOCKED` / 发布 `NO_GO`；隔离 TLS 不等于生产 HTTPS/SLA 批准。

## R5-01 — 专业编辑器操作验收（NOT_RUN）

- 尚未新增 `scripts/e2e_005r5.mjs`（或 studio/portal/showcase 拆套），CI 当前仅运行 `e2e_003.mjs` 与 `e2e_005r3.mjs`。
- 未在浏览器实际执行：课程模块增删排序/学时/考核、培养方案 refs/选修、产品 verified claim、角色/人/AI 师资授权、项目任务、typed zh-CN/en-US 两 release 与历史手选回滚、冲突四动作、跨 scope 慢响应、媒体授权/preview 过期等新 R5 流程。
- 现有可引用但不等价于 R5 验收的证据：`e2e_005r3.mjs` 11 项 R3 流程（PASS_FIXTURE，CI run 52215178910）；`tests/test_005r3.py`、`tests/test_005r4_atomic.py` 后端测试。**R5-01-08 仅部分覆盖**：旧预览/409/异步站点证据对应预览隔离与 stale 子项，媒体授权/撤回、typed 实体 locale 隔离未实测；不自动标整个 PASS，剩余子项在 005R5A A3-08 拆开验收。R5-01-09 为 NOT_RUN。

## R5-02 — 八站内容配置与运营包（隔离 draft seed 与 mapping/dry-run PASS_FIXTURE；其余 NOT_RUN）

- 规划配置已复制到 `content/005r5/config/`（仅规划输入，非生产 seed；`content/005r5/README.md` 明确禁止发布/改生产 DNS、认证、flags、内容），SHA-256：
  - `portal_content_drafts.json`：`a4992293c8db7d43e615eff11a802b68d72db2af8ea97d6f9e5b91f35b3538f0`
  - `course_launch_matrix.json`：`53f27594367acbe4684c1979ed81d404d9f9ea75b1a3b4e77c60cd5b2baa1aad`
  - `site_launch.json`：`d4d522bb17ac1db4e14bd0faaa185e9937595f7ccf1a87d4def8cdb844f00af7`
  - `source_manifest.json`：`119a9521c0d858012081055184d967384e8fc937b532d33364c9d249d8db60e7`
- 规划状态：8 个站点均为 `DRAFT_ONLY`，`mediaRef=null`；57 条 site-course 引用全部 `availability=planned`、`sourceCourseId/sourceRevision=null`；未编造课价/开班/导师姓名/客户案例；`career.mizhike.com` 保留，规划使用 `skills.mizhike.com`。
- **R5-02-02 mapping/dry-run（PASS_FIXTURE）**：`scripts/r5_content_mapping.py --out evidence/005r5-content-mapping.json` → exit 0：
  - 8 个站点的 `featuredProgramRefs` 与 `course_launch_matrix` programs 一致；57 条课程引用全部存在于 `content/005/config/courses.json`；productRefs（12 个产品）/facultyRoleRefs（8 个角色）与 provider 目录一致；规划 host 与 `content/005/config/site_relations.json` 域名一致，且未占用保留产品 host。
  - 对每个站点调用既有只读 `dry_run_catalog`：`ok=true`；记录 `catalogHash`、每站 draft 内容 hash、配置 hash；`dbWrites=0`、`published=0`、`productionHostsTouched=[]`；隔离主机映射为 `<siteId>.r5.portal.test`（仅规划，未改 DNS）。
  - `source_manifest.json` 5 源保持 `BLOCKED_REAL_SOURCE`；未自动发布、未创建/变更真实 CMS release（非完整 CMS import diff/seed）。
  - `tests/test_005r5.py::test_r5_content_mapping_dry_run_validates_eight_sites_without_writes` 固化。
- **R5-02-01 八站隔离 seed（PASS_FIXTURE，最低限度 draft seed）**：`scripts/r5_isolated_seed.py --workdir <empty temp> --out evidence/005r5-isolated-seed.json` → exit 0：新 SQLite DB 中注册 8 个站点（全部 `<siteId>.r5.portal.test`），每站写入最小规划草稿 `/` 与 `/contact`（共 16 个 draft 页），`publishedPointers=0`、`verifiedDomains=0`、`productionHostsTouched=[]`；拒绝复用已有 DB。该 seed 仅用于隔离环境验证，不含完整 004b 主题/内容与真实媒体，不视为 8 站体验完成。
- 尚未执行：CMS 站点主题/导航运营修改（R5-02-03）、8 站 host/canonical/SEO 与草稿隔离验证（R5-02-04/05）、完整 8 站 CMS 草稿与 004b 视觉内容。现有 004b `from-template` 与 005 typed import 仅作后续复用基础（fixture 测试通过），不视为 R5-02 完成。

## R5-03 — 课程产品详情与资料生产流程（NOT_RUN）

- 未以 GEN-104、FDE-202、PR-05/04 为锚点执行课程/产品/培养方案/师资/项目详情与课程生产→教研评审→源课程版本→Portal 草稿→逐站审核流程。
- E01 教材未核实目录代码/版本/学时映射，不自动匹配；教材全文/实验答案/内部知识包仍归 AICourse/RI/DeepTutor。
- 无真实 offer/entitlement，公开仅保留规划/咨询（但 R5 内容下的咨询降级行为尚未端到端验证，记 NOT_RUN）。

## R5-04 — 作品中心（NOT_RUN）

- 现有 `workspace/works`、`admin/works`、`works/[...]`、`org/[...]`、`u/[slug]` 与 `showcase` 后端策略测试存在（`tests/test_innovation_ap01.py` 8 项 fixture 测试通过，flag 默认 off），但 R5 要求的完整浏览器 UI 闭环（选源→展示授权→提交→审查→发布→匿名目录/详情/组织展厅→撤回）、搜索/分类/分页/空态/反馈入口、跨 org/伪造 slug/超时/撤权媒体不可见负测 **未在浏览器执行**。
- 无许可仅展示“预期成果”模板、样例隔离、无交易/无未成年公开等策略仍需 R5 UI+源端证据；不把测试存在写成 R5 通过。

## R5-05 — 视觉差异化及移动验收（NOT_RUN / BLOCKED_DEVICE）

- 尚未产生 8 站 × 4 宽度（320/390/768/1440）× 首页/列表/长详情/咨询 ≥128 张截图证据，也没有对应 site+width+route+SHA 记录。
- 未执行 R5 新增移动交互/键盘/对比度/表单回填/登录返回路径/canonical/sitemap/robots/hreflang/未知 host 全矩阵。
- 真机 iOS Safari / Android Chrome / 微信 WebView 无设备，`BLOCKED_DEVICE`。
- 旧 003 e2e 的少量桌面/移动视口证据不等于 R5-05 八站矩阵。

## R5-06 — 真源对接与上下游职责（BLOCKED_REAL_SOURCE）

- `config/source_manifest.json` 5 个源全部无 owner、无 deployedSha、routes 空、issuer/audience/secretRef 为空，状态 `BLOCKED_REAL_SOURCE`。
- 未连接/调用任何真实源接口或生产 token；未验证真实 AICourse catalog/offer/entitlement/works、DeepTutor faculty/knowledge/course version、Career public profile、ai-platform registry/SSO、MindOS approved FAQ。
- 未验证独立签名服务身份（scope/issuer/aud/exp）、approved HTTPS origin、sourceRev、撤权、跨 tenant/org、媒体许可、source unavailable；fixture fail-closed 测试（R4/R5 现有）不能记 `PASS_REAL`。
- 还需各源 owner 提供合同/路由/版本/签名凭据并签字；在此之前不开放 `enrollOpen`、不激活 showcase、只保留咨询降级。

## R5-07 — 四站试点及运营交付（NOT_RUN / BLOCKED_REAL_SOURCE）

- 未在 education/ai-engineer/college-talent/enterprise-ai 隔离站完成“每站至少 2 条实际已审内容”的 fixture/real 试点；运营培训演练与耗时/错误/反馈未记录。
- 成人课程 + 授权导师/AI 导师 + 成年授权作品的真实闭环因源授权与许可缺失，`BLOCKED_REAL_SOURCE`。
- 线索 consent/最小字段/withdraw 幂等传播/异常转人工尚无 AICourse 真源合同；本地 Portal lead withdraw 的旧 003 测试不等于 R5-07 通过。

## R5-08 — 报告、GO/NO_GO 与 006 入口

- `tests/acceptance-005r5.csv`、`docs/REPORT-005R5.md` 已创建并如实填写；R5-00 有实际本地/CI 证据，其余保留 `NOT_RUN`/`BLOCKED_REAL_SOURCE`/`BLOCKED_DEVICE`/`NO_GO`。
- 无 owner 审批；feature 独立判定与回滚：

| feature | 判定 | owner | 说明 / 回滚 |
| --- | --- | --- | --- |
| R5-00 证据收口（R4 报告、012 演练、benchmark） | `PASS_FIXTURE`（仅收口证据） | 未指定 | 已提交 `2cf2b70`；非生产部署；回滚 revert 该提交即可 |
| R5-01 六类编辑器与内容工作室 UI | `NO_GO` | 未指定 | 无 R5 浏览器证据；默认关闭；不发布 |
| R5-02 八站内容配置/运营 | `NO_GO` | 未指定 | 未 seed/未运营演练；仅 `portal.test` 隔离开发 |
| R5-03 课程/产品详情生产流程 | `NO_GO` | 未指定 | 内容规划未验证，E01 未核实；仅咨询 |
| R5-04 作品中心 showcase | `NO_GO` | 未指定 | flag 默认关闭；R5 UI 闭环未验 |
| R5-05 八站视觉/移动 | `NO_GO` | 未指定 | 无 128 截图/真机；`BLOCKED_DEVICE` |
| R5-06 真源接入 | `BLOCKED_REAL_SOURCE` | 各源 owner | 未签核；不得开启 `enrollOpen`/showcase |
| R5-07 四站试点/线索 | `BLOCKED_REAL_SOURCE` | 各源/运营 owner | 无真实授权内容；线索 handoff 合同未签 |
| 生产 DNS/认证/flags/发布 | `NO_GO` | deploy owner | 本阶段未做任何生产变更；owner 批准前默认关闭 |

- 回滚计划：本阶段实际提交集合为 `2cf2b70`..`fcbd7ab`（`2cf2b70`、`960cf2c`、`0f83d15`、`014f2b2`、`fcbd7ab`，另含后续报告勘误提交），仅为仓库文档/脚本/测试，无运行时/生产变更；如需整体回滚，应 revert 该实际提交集合（或 revert 整段 merge/区间），仅 revert `2cf2b70` 不完整。后续若上线，先备份 SQLite/媒体，按部署前备份恢复并关闭 flags。
- 006 入口（未完成，`BLOCKED_REAL_SOURCE`）：先取得 approved FAQ/知识条目、lead intake 最少字段/consent/withdraw 幂等/异常人工升级合同；再评估智能咨询/推荐/渠道归因/线索跟进。教务排课属 AICourse、AI 助教属 DeepTutor、MindOS 仅数字员工任务和草稿；Portal 不复制业务系统或新增独立招生/交易系统。
- 未完成项/负责人：R5-01～R5-05 待 Portal 前端/测试 owner 在隔离 `.test` 环境实现并由 CI 同 SHA 验证；R5-06/R5-07/006 待 AICourse、DeepTutor、Career、ai-platform、MindOS 源 owner 签核授权与提供实际合同/凭据；真实设备待测试 owner 提供或继续 `BLOCKED_DEVICE`；生产发布待 deploy owner 与 feature owner 分别书面批准。

## 附加说明：本仓库当前 CI

- 最新完整绿色同候选基线（005R5 收口时）：`7e72149`（run `52215178910`，5/5 jobs success）。
- 005R5 最终提交 `fcbd7ab` 的 CI 24（run `52287263778`）：**5/5 jobs success**（python job `161701764451`：`210 passed, 1 skipped, 892 warnings, 71.13s`；并发门禁 3 轮各 `14 passed`；`wheel smoke passed`；frontend、browser、staging、tls 均 success；TLS 最后读 `maxRejectMs=44943`，`ownerSlaApproved=false`）。这是一次同候选全绿，不等于三次同 SHA 严格 TLS、owner SLA 批准或生产 GO。
- 此前 `2cf2b70`（run `52285394444`）在报告生成时 TLS 仍 in_progress，`960cf2c`/`0f83d15`/`014f2b2` 处于排队/进行中；这些中间状态已被 `fcbd7ab` 的 CI 24 取代，旧报告中的 stale/部分状态按此更正。
