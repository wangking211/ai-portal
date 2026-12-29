# REPORT-006B-01-R1 — CI 恢复、安全投影与 Versioned Schema/Block Kernel

- 日期：2026-12-29
- 任务包：`AP-PORTAL-006B-01-R1_CI_Safety_and_Schema_Kernel_TaskPack_V1.0.zip`
- 基线：`262660bfd69e8558f04982e93e716cd8cc64ecf5`（`origin/main`）
- 本轮提交：`ebe9bfa`（F01 依赖/锁）、`972467eb4070d7497a71e6be9d894b4e00f7ddfb`（F02–F09 代码/迁移/前端/测试）、本报告/验收矩阵为后续提交。
- 环境：本地 Windows / Python 3.12（jsonschema 4.26.0）/ Node 24 / Next.js 16.5.3；隔离 SQLite fresh/合成数据；未连接任何真实源、生产环境或真实 PII。R2 AICourse 真实招生/PG 闭环仍独立阻断。
- 生产状态：**NO_GO**；fixture `article` 仅在 `APP_ENV=test|development` 且显式 `AI_PORTAL_ENABLE_FIXTURE_ARTICLE=1`（或测试直接注册）时启用，默认/生产不暴露。

## F01 依赖与构建（PR0a）

- `pyproject.toml` runtime dependencies 增加 `jsonschema>=4.23`；`requirements.lock` 锁定 `jsonschema==4.26.0`；测试集合中的 `tests/test_006b01_contracts.py` 不再因缺包失败（此前 CI run `52515155375` python failure 根因）。
- `pyproject.toml` package-data 增加 `schemas/*.json`；`src/ai_portal/schemas/article-v1.schema.json` 随 wheel 打包；`scripts/wheel_smoke.py` 校验 `import jsonschema`、`resource_dir("schemas")` 与 `article_schema()`。
- 本地验证：`python -m pip wheel . --no-deps --no-build-isolation` 构建成功；安装到临时 target 后在源码树外运行 `wheel_smoke.py` → `registry schema resources: ...\ai_portal\schemas\article-v1.schema.json`、`wheel smoke passed`；`frontend npm run lint` 通过；`jsonschema 4.26.0` 可导入。未在冷 Linux CI fresh venv 观察；本机全局 `pip check` 有无关既有包（mahilo/opentelemetry 等）环境噪声，不作为项目通过证据；完整测试集/新 SHA GitHub CI 未运行 → R1-C02/C04 保持 NOT_RUN/BLOCKED。

## F02 公开投影安全（PR0b）

- 移除 `ContentStore.published_bindings` 的最终投影缓存（原缓存 key 仅含 site/locale/type/pointer version，无法感知外部 faculty grant 撤权/超时、offer 到期/版本变化、冲突/媒体/策略变化）。每次读取重新执行 SQL 策略、`public_from_release`、`faculty_source.resolve/assert_faculty_grant`、`offer_source.resolve_offer/valid_until` 等动态检查，并返回全新对象（无共享可变 payload）。
- `/api/public/pages` ETag 纳入 `contentVersion` 与媒体解析结果；含媒体页按动态 `no-store` 处理，避免媒体撤销后 304/旧缓存；`/api/public/site` ETag 纳入实际 payload digest（媒体/导航变化失效 304）。
- 测试 `tests/test_006b01r1_projection_safety.py`（3 passed）：
  - warm faculty list 后直接撤销/超时 grant（无需 pointer 更新），list/detail/page 立即隐藏且恢复后重新可见；
  - offer 到期、sourceRevision 不匹配、源不可用时 list/detail/page availability 与 ETag 一致变化；sitemap 路由同步；
  - 冲突记录插入/解除后 warm 读取立即隐藏/恢复；`/api/public/site` 304 失效；动态 typed 页保持 `no-store` 且不返回过期 304。

## F03 关系权限补全（PR0b）

- `content_routes._related` 改为使用 `accessible_sites(session,user)` 计算 viewer 可见 owner scopes 与 site ids：product `relatedSiteIds` 仅返回当前用户可访问站点；platform template 共享读取仍可用；跨 scope 目标不解析/不泄露。
- 只读绑定/共享模板视图隐藏 `unresolved` 原始引用（只有可编辑源 owner/平台管理员可见），避免只读用户读取作者未解析引用；既有关系索引权限测试继续通过。
- 测试 `tests/test_006b01r1_related_sites.py`：editor 仅看到 corporate 站点关联；平台模板未解析引用 platform admin 可见、org editor 隐藏。`tests/test_006a_r3_relation_security.py`/`test_006a_r3_relations.py` 继续通过。

## F04 只读清单与备份对账（PR0b）

- `scripts/content_inventory.py` 改为 SQLite URI `mode=ro&query_only=ON` + 单个 `BEGIN` 读事务快照（不执行 `PRAGMA journal_mode=WAL`、不写库）；对缺表安全；新增 `contentRevisions`（规范化 revision payload 哈希）与 `releasePointers`（指针+release 目标哈希）digest，所有输出仅计数/哈希，无 PII/内容明文。
- 测试 `tests/test_006b01_inventory.py`：已提交数据备份恢复后 counts/digests 一致；未提交 writer 事务期间只读快照 digest 不变且主库文件字节不变；committed 修改后新快照 digest 改变；稀疏库缺表不崩溃。

## F05/F06 Versioned Registry 与 Revision Schema（PR1a）

- `content_registry.py` 升级为 versioned/allowlisted 注册表：
  - 既有 8 种 kind（product/course/program/faculty_role/faculty_profile/project_template/faq/consult_rule）保持兼容，schemaVersion 仍为 `portal.content/v1`，元数据增加 versions/status/schemaPath/renderKey/publicFields/lockedSourceFields/siteOverrideFields/routePolicy/references/blockPolicy/form/internalOnly；
  - 新增 `article/v1` fixture kind：包装 JSON Schema `src/ai_portal/schemas/article-v1.schema.json`（additionalProperties:false、类型/枚举/长度/块数上限）+ 语义钩子（重复 block id、rich_text 无 HTML/控制字符、CTA 仅内部规范化安全路径、SEO 文本安全、content_ref 允许 kind/locale）；
  - 仅 `APP_ENV=test|development` 且显式 `AI_PORTAL_ENABLE_FIXTURE_ARTICLE=1` 时 `portal_app` 自动注册；默认/生产不注册，公开 API 404/创建 422；
  - `GET /api/admin/content/types` 保留并返回版本化元数据；新增 `GET /api/admin/content/schema/{kind}?schemaVersion=`（Studio 会话、no-store、未知 kind 404、不支持的版本 400、article 返回严格 schema）。
- `016_portal.sql` 仅给 `content_revisions` 增加可空 `schema_version TEXT`；`upsert_draft` 写入当前版本，历史 NULL 行按注册的 legacy 版本读取且不修改历史 payload/digest；`admin_dict`/candidate 暴露 schemaVersion；public 读取遇到未知 stored schema version 直接 fail closed（不显示、不回退草稿）。
- 测试 `tests/test_006b01r1_kernel.py`：
  - 015→016 隔离升级/再次 apply 幂等/旧列 payload+digest 不变/备份恢复 015 无列；
  - 历史 NULL 版本读取 `portal.content/v1`、显式新修订写新版本；未知版本 `unknown/v9` 公开列表/详情 404；
  - article 严格 schema 未知字段/非法 kind/缺 SEO/重复 id/非法 href/HTML/超 40 块全部拒绝；版本不匹配拒绝。

## F07/F08/F09 统一组件/引用/通用生命周期（PR1b/PR1c）

- article 组件（hero/rich_text/content_ref/cta）与 SEO 使用上述严格 schema+语义校验；未新增 block 表/文章专用 CRUD/物理表。关系索引抽取 article `content_ref`（`block:<id>`），保留 cross-org 未解析可见性控制。
- 引用约束：
  - `walk_reference_graph` 提供 cycle/depth/expansion 上限（cycle/depth/expansion 异常测试）；
  - article 发布/回滚前 `_assert_article_refs_publishable`：content_ref 必须 locale 一致、同 site 可解析、kind 匹配、目标未归档/撤回且当前已发布 release 可见；未解析/跨组织/未发布引用发布返回 409；草稿可保留但公开读取不到；
  - `release_candidate` 为 article 附加 `dependencyManifest`（引用列表+sha256 digest）参与 candidateDigest 审阅；公开读取 `resolve_article_item` 仅解析当前已发布目标，目标下架时省略该 block、不泄露标题。
- 通用生命周期测试（同一组既有 admin create/revise/submit/approve/bind/preview/publish/rollback/withdraw 路由）：
  - 草稿不公开；未发布/跨组织引用发布 409；发布后 `/api/public/content/articles/{slug}`、`/api/public/articles/{slug}`、`/api/public/pages?route=/articles...`、sitemap 与 resolved content_ref（course title/href）一致；
  - preview 匿名 401/403、缺 CSRF 403、stale CAS 409；rev2 发布后 rollback rev1 成功；目标课程下架后公开文章省略引用 block；再发布 rev2 后回滚到引用已下架课程的 rev1 被 409 阻止；
  - 禁用 article 后 schema 404、创建 422、公开 404；数据库无 article 专用表，仅 `content_entities` 行。
- 前端：`TypedContent.tsx` 增加 article 通用 blocks 渲染；`EntityEditor.tsx` 增加 article 基础/组件 JSON 表单与服务端错误展示；`proxy.ts` 放行 `GET /api/admin/content/schema/{kind}`；`npm run lint` 通过。

## 验证命令与结果

- `pytest tests/test_006b01r1_kernel.py tests/test_006b01r1_projection_safety.py tests/test_006b01r1_related_sites.py tests/test_006b01_inventory.py tests/test_006a_r3_relation_security.py tests/test_006a_r3_projection_cache.py tests/test_006b01_contracts.py -q` → **14 passed**（173.62s）
- `pytest tests/test_006b01_inventory.py tests/test_006a_r3_projection_cache.py` → passed
- wheel 构建 + target 安装 + `wheel_smoke.py` → `wheel smoke passed`
- `frontend npm run lint` → 通过
- 旧内容回归（`tests/test_005.py tests/test_005r3.py tests/test_005r2.py`）→ **31 passed**（257.61s，含既有 8 类内容、来源锁定、发布/撤回/回滚/来源适配）；`pytest tests/test_006b01r1_contracts.py tests/test_006b01_contracts.py` → 4 passed。
- 未执行：完整全量测试集、冷 Linux fresh venv CI、同一新 SHA 前端 build/003/005R3/005R5A 浏览器与 128 路由新证据、GitHub CI/TLS/设备/owner SLA。之前 `a20d65c` 的 003/005R5A/005R3/128 证据保留为历史，不冒充当前 SHA；F01 R1-C02/C04、F10 R1-C37/C38 保持 NOT_RUN/BLOCKED。

## 逐项验收

- `tests/acceptance-006b01-r1.csv`：本轮 39 项逐项状态/证据；无 `PASS_REAL`/`PASS_INTEGRATED_SANDBOX`。
- `tests/acceptance-006b01.csv`：保留 36 行历史并更新 U04/U05/U07 等可在本轮 fixture 证据支持的行，其余保持 NOT_RUN/BLOCKED，历史证据不删。

## 下一阶段建议

1. 同 SHA GitHub CI 通过（clean Linux install + full pytest + frontend browser/TLS/staging + evidence scan）后再进入 R2。
2. R2/U06：用同一 registry/block kernel 做 page/showcase shadow import（dry-run、digest、旧 URL/route 保留、reconcile），不双写权威。
3. R3/U07：统一 review/release dependency snapshot 与跨 kind 撤回/回滚；R4/U08-U09：Studio schema 自动表单、多站点/localization；R5/U10：AI 草稿与真实源授权（仍 BLOCKED_REAL_SOURCE）。
