# ADR-006 · 统一内容信封与类型注册表（P0 增量）

- 状态：已实施 P0 增量；页面/发布内核全量收敛与 PostgreSQL 仍为后续阶段
- 日期：2026-12-29
- 关联：ADR-003、ADR-004、ADR-005、`src/ai_portal/content_registry.py`

## 背景

Portal 当前有三套内容/发布栈：CMS 页面（`site_revisions`/`page_revisions`/`published_pointers`）、typed 内容（`content_entities`/`content_revisions`/`content_site_bindings`/`content_site_releases`/`content_release_pointers`）与 Showcase（`showcase_listings`）。每增加一种内容形态若继续新增表、校验器、路由与前端分支，会放大 schema、迁移与测试成本；FAQ 与确定性咨询规则此前仅为纯函数，尚未接入现有内容与发布流程。

## 决策

1. **统一内容信封**：复用现有 `content_entities` / `content_revisions` / `content_site_bindings` / `content_site_releases` / `content_release_pointers` 承载 Portal 拥有的所有可版本化内容；不新增内容表。
2. **类型注册表**：`src/ai_portal/content_registry.py` 是内容类型元数据单一入口（label、schemaVersion、允许 override 字段、公开路径、说明），`GET /api/admin/content/types` 提供给 Studio 动态构建类型页签。新增类型优先成为注册项 + 校验器，而不是新表/新路由栈。
3. **首批新类型**：
   - `faq`：复用 `consult.validate_faq` 校验问题/已审核回答/来源引用/审核时间/到期时间/审核状态；公开 `/faq`、`/faq/{slug}` 与 `/api/public/content/faqs`，只展示未过期/未下线 FAQ；
   - `consult_rule`：复用 `consult.validate_rule` 校验版本/受众/目标/先修/已发布候选引用/排除项；公开咨询 API 优先读取本站已发布的 `consult_rule`（`ruleSource: published-content`），没有时回退既有生成规则（`fallback-generated`）；规则本身不暴露到公开内容 API。
4. **边界不合并**：`media_assets`、`leads`/`lead_outbox`/`handoff_attempts`、身份/RP/审计、外部权威产品数据（AICourse/DeepTutor/Career）继续独立；外部内容只保留带 sourceRef/revision/expiry/revocation 的投影。
5. **既有安全语义保留**：不可变 revision、候选 digest、四眼审批、预览 HMAC/TTL、媒体撤权、发布/回滚、source gate、冲突处理与审计均未放宽；FAQ/规则发布仍走统一 submit/approve/bind/publish/rollback 流程。

## 已实现与测试

- `content_registry.py` + `/api/admin/content/types`（需 Studio 会话；no-store）+ Studio 动态类型页签与 FAQ/咨询规则编辑表单（含 JSON 字段校验提示）。
- `content_types.py` 新增 `faq` / `consult_rule` 类型校验；`content_authz.py` 公开字段白名单；`content_public.py` FAQ 列表/详情/sitemap；`portal_app.py` 咨询 API 读取已发布 `consult_rule`。
- 测试：`tests/test_006a_r3_content_registry.py`（3 passed：注册表/API、FAQ 信封与过期隐藏、已发布规则驱动咨询）；回归 `tests/test_005.py tests/test_005r1.py tests/test_005r3.py tests/test_006a_cms.py`（31 passed）；`frontend npm run lint`（`next typegen && tsc --noEmit`）通过。

## P0 第二增量：通用内容关系索引（已实施）

- `015_portal.sql` 新增派生表 `content_relations`（仅索引，不复制源数据；可整表重建/回滚 `DROP TABLE`）。
- `content_relations.py` 从当前 revision 提取 `courseRefs/programRefs/teacherRefs/projectRefs/facultyRoleRefs/roleRefs/publishedEntityRefs` 等引用，维护 `from_entity_id -> target_type/to_ref/to_entity_id`，`ContentStore` 在 upsert 时同步、启动时对旧库自动回填、支持 `rebuild_relations()`。
- 管理端内容详情 `related` 改为走关系索引，返回 outgoing（含未解析引用 `unresolved` 供编辑修复）与 incoming 反向引用；`relation_impact()` 汇总 `unresolvedOutgoing/incoming/outgoing`。
- 测试：`tests/test_006a_r3_relations.py`（2 passed：双向关系/修订更新/未解析引用影响/重建、consult_rule 引用与迁移表）；合同/回归组合 19 passed。

## P0 第三增量：公开投影版本与缓存（已实施）

- `ContentStore.projection_version(site_id, locale)` 基于 `content_release_pointers` 的 generation/current_release_id/updated_at 计算稳定版本；发布/回滚/下架/撤权/归档等写事务清理缓存并改变版本。
- `published_bindings` 增加按 `(site_id, locale, entity_type)` + 投影版本键控的进程内缓存（返回浅拷贝列表，payload dict 视为只读）；公开页 ETag 纳入 content version；不改变既有 `no-store`/生产缓存头语义与媒体撤权即时性。
- 测试：`tests/test_006a_r3_projection_cache.py`（publish→ETag/版本变化、rollback、archive 失效、缓存命中与无效化）；内容回归 26 passed。

## 后续阶段（尚未实施）

- P0 余项：内容表 `schema_version` 列与 DB 约束；历史 `*_bak_009`/重复回执归档；关系索引的发布前硬门禁/影响提示 UI；跨实例共享缓存/失效（如引入 Redis/PostgreSQL 读模型）。
- P1：CMS `page` 迁为统一注册类型、页面/typed/作品共用候选/审批/发布/回滚/计划发布服务；翻译组 + fallback；Studio 全量 schema 驱动表单。
- P2：PostgreSQL 多实例路径、物化公开读模型/搜索索引、Webhook/内容运营指标、审计链与队列告警。
- 回滚：本增量可单独 revert；FAQ/consult_rule 数据仍存于既有内容表，无新增表/迁移；如需隐藏新类型，从注册表/`ENTITY_TYPES` 移除并停止发布即可，历史已发布内容按统一撤权/回滚处理。
