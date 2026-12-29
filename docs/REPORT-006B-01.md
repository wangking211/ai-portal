# REPORT-006B-01 — 统一内容模型与 CMS 收敛（阶段报告）

- 日期：2026-12-29
- 任务包：`AP-PORTAL-006B-01_Unified_Content_Model_CMS_Consolidation_TaskPack_V1.0.zip`
- 基线：`a01a20b3ba9ddffa3e82f38ff35d032aaf017f5d`（`origin/main`，含 R2 `bc55801`、内容注册表 `a42dac6`、关系索引 `a01a20b`；前一轮投影缓存 `4502966` 为本地增量起点的一部分）。
- 本轮提交：`a20d65cdc05ede0a3ebaf2bd3e01fb9f984094ce`（`006B-PR0`：U01 浏览器选择器修复 + U02 关系权限/歧义修复）、`da993087facc2ac32a3e243897e5a318513fec82`（`006B-U03`：内容清单/备份 digests 脚本、006B 合同样例与浏览器 Edge channel 回退）及后续文档/验收提交。
- 环境：本地 Windows / Python 3.12 / Node 24 / Next.js 16.5.3 生产构建（buildId `EjR890xukTXITqHOrOL-Q`）；隔离 fixture 数据、loopback、合成账号；浏览器通过本机 Edge（Playwright `chromium` 缺二进制，e2e_003 增加 Edge channel 回退，仅测试 harness 变更，不改变产品 UI/权限）；未连接任何生产环境/真实源/真实数据。
- 生产状态：**NO_GO**；R2 AICourse 真实招生闭环仍独立阻断，未宣称完成。

## PR0 / U01：CI 浏览器选择器修复与回归

- 根因（按任务包审计）：`003` 在 `/contact` 定位 `[role=status]` 命中 2 个元素；`005R5A` 定位 `form.lead` 命中 2 个元素（新增公开咨询组件与留资表单共用样式/状态）。
- 修复（不改变门禁、不使用 `first()` 掩盖重复）：
  - `PublicConsult.tsx` 表单改为独立语义 `className="consult-form"` + `aria-label="公开咨询匹配表单"`，匹配状态使用 `aria-label="推荐匹配状态"`；`globals.css` 为 `.consult-form` 复用 `.lead` 样式；
  - `LeadForm.tsx` 增加 `aria-label="咨询留资表单"`；
  - `e2e_003.mjs` 的留资/撤回流程改为 `form[aria-label="咨询留资表单"]` 作用域内定位输入、按钮与 `[role="status"]`；`e2e_005r5a.mjs` 的 `form.lead` 语义选择器全部替换为同一唯一 `aria-label`；`e2e_003.mjs` 增加本机 Edge channel 回退（不改产品代码）。
- 验证（隔离 fixture，`AI_PORTAL_TESTED_SHA=a20d65cdc05ede0a3ebaf2bd3e01fb9f984094ce`，真实 Next 构建 + FastAPI/Auth/RP）：
  - `python scripts/run_e2e.py`（`e2e_003.mjs`）：`evidence/003-e2e-results.json` **16 项全部 PASS**（含 `lead-withdraw`、`cms-locale-publish`、`seo-cache-isolation` 等；intentional self-check-fail 退出 1，正常 run exit 0）；`scan_evidence --profile http` 通过；
  - `python scripts/run_e2e.py`（`e2e_005r5a.mjs`）：`evidence/005r5a-e2e-results.json` **19 项 PASS_FIXTURE**，`evidence/005r5a-route-results.json` **128 条路由全部 PASS_FIXTURE**；`scan_evidence --profile 005r5a` 通过；
  - `python scripts/run_e2e.py`（`e2e_005r3.mjs`）：`evidence/005r3-e2e-results.json` **11 项 PASS_FIXTURE**（含冲突队列权限与慢站切换），intentional self-check-fail 退出 1；`scan_evidence --profile 005r3` 通过；
  - `node --check scripts/e2e_003.mjs scripts/e2e_005r5a.mjs` 通过；`frontend npm run lint`（`next typegen && tsc --noEmit`）通过；`npm run build` 成功。
- 说明：本地浏览器证据使用本机 Edge，不是 Chromium 自带二进制/真实移动设备/真实 TLS；证据为 `TEST_FIXTURE_ONLY`。

## PR0 / U02：内容关系索引权限与歧义修复

- `content_relations.resolve_target`：
  - `target_type=entity` 仅允许源 `owner_scope` 或共享 `platform:template`，跨租户实体不再被解析；
  - 业务 id/slug 解析只查源 owner scope + platform template，且**确定性**：同 scope 唯一命中优先；同 scope 多命中返回 `None`（不随机 `LIMIT 1`）；无同 scope 时仅唯一 platform template 可解析，多个模板命中返回 `None`。
- `related_entities` / `relation_impact` 增加 `allowed_owner_scopes`（`None` 仅平台管理员）：
  - outgoing 解析目标若越权不返回目标标题/ID，按未解析/隐藏处理；incoming 仅按 `to_entity_id` 关联，不再用裸 slug/business id 跨作用域匹配；
  - 来源实体按 viewer owner scopes 过滤（含 `platform:template` 只读共享）；
  - `content_routes._related` 从当前用户角色/组织计算 allowed scopes 后调用（平台管理员不受限）。
- 测试：`tests/test_006a_r3_relation_security.py`（2 passed）+ `tests/test_006a_r3_relations.py`（2 passed）：
  - 跨 tenant 同 business id outgoing 不解析、不泄露目标标题；
  - 跨 org 同 slug incoming 不泄露，非授权 scope 不可见；
  - `platform:template` 合法引用/反向引用按 viewer scope 过滤；
  - 同 business id 多模板歧义不随机选；历史 unresolved 在目标创建后 `rebuild_relations()` 可解析；
  - 非授权站点实体 API 返回 403/404。

## PR1 部分 / U03：旧栈清单与备份对账（fixture 级）

- 新增 `scripts/content_inventory.py`（只读）：输出三类内容栈相关表清单/行数、typed 实体按类型/状态计数、站点绑定/发布计数、`content_relations` 行数、`*_bak_009` 历史备份表清单、128 路由矩阵行数、以及不含 PII 的 manifest/page/relation digest。
- `tests/test_006b01_inventory.py`：在隔离 fresh DB 创建并发布课程后校验清单计数、digest 存在且无 PII 字段；使用 SQLite online backup 复制/恢复后清单计数与 digest 完全一致。
- 既有迁移 013/015 备份/升级/恢复演练继续通过；生产真实数据量/真实 schema 快照未获取，未执行 DR；迁移/切换方案见 `docs/MIGRATION.md` 与 pack 文档，本地不操作生产数据。

## 尚未执行 / 阻断（后续 PR）

- U04 注册表升级为 versioned schema/field policy/发布前校验、测试专用 `article` 类型通用 CRUD/发布、未知字段/非法 schema 拒绝：**NOT_RUN**（当前仅 8 种已注册类型与既有校验）。
- U05 通用 block/引用/SEO schema 与 renderer 白名单测试：**NOT_RUN**（现有 `content_schema.py` 保留，无新统一 block 模型）。
- U06 page/showcase 统一模型 shadow import / 旧 URL 对账 / 断点恢复：**NOT_RUN**（三栈仍并存，未迁移页面/作品数据）。
- U07 统一 review/publish/rollback 内核、依赖快照、撤权/回滚不复活全链：**NOT_RUN**（现有 typed/CMS 各自路径保留）。
- U08 Schema-driven Studio 完整统一、blocks/关联/预览：**NOT_RUN**（本轮仅关系/选择器修复，未重构 Studio）。
- U09 多站点模板、locale fallback、路由碰撞、移动端/128 路由回归：**NOT_RUN**（128 路由 fixture 回归已通过，但未做统一模型下的多站点扩展）。
- U10 AI 草稿/审核/真实源授权/全链同 SHA CI：**BLOCKED_REAL_SOURCE / NOT_RUN**；真实源 owner/签核、三次严格 TLS、真实设备、owner SLA 未满足，生产保持 `NO_GO`。
- 新 SHA 的 GitHub CI 未观察；任务包提供的 CI run `52491319169` 为修复前观察记录，不作为本轮通过证据。

## 逐项验收

见 `tests/acceptance-006b01.csv`（36 项；无 `PASS_REAL`/`PASS_INTEGRATED_SANDBOX`）。
