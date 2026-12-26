# ADR-005 · 独立公开快照、owner scope 与导入 CAS

- 状态：**本轮实施草案**（AP-PORTAL-005R1）
- 日期：2026-12-26
- 关联：ADR-004、任务包 `contracts/PUBLICATION.md`

## 背景

005 的公开读仍读取站点 binding 的草稿字段。编辑 override、slug、visible 或 repin 可能改变线上。实体 ID 全局按 type-slug 生成，导入未按 owner 隔离。dry-run hash 只覆盖 catalog。师资公开 DTO 含内部 payload。009 结构需兼容迁移。

## 为何不能只复用 009

公开读必须与草稿 binding 分离。`content_site_bindings.published_pointer` 仍保留给管理端兼容，但匿名读取只走 `content_release_pointers` → `content_site_releases`。没有不可变 release 就无法保证草稿不影响线上，也无法按本站历史快照回滚。

## 决策

1. 新增 `content_site_releases`、`content_release_pointers`、`content_entity_aliases`、`content_import_proofs`、`content_scope_conflicts`、`content_import_receipts_v2`。备份表 `*_bak_009` 用于迁移还原。
2. 内部实体 ID 为 owner+type+locale+slug 的不可猜测摘要；公开 URI 仍是站点内 type+slug。旧 `course-gen-101` 仅作为同 owner 别名。
3. 发布冻结 revision、override、slug、visible、ordering、locale、媒体引用、审批人和事件号。回滚只能选择本站历史未撤权 release。
4. 本站撤回只清本站 pointer；全局撤回需 owner 权限和 `confirmImpact`，并标记 release revoked，禁止回滚复活。
5. dry-run proof 绑定 catalog、站点、租户、组织、locale、actor、当前版本集合、schema 和有效期。冲突默认阻断。receipt 与导入同事务。
6. 真人师资发布和公开读必须核验 grant；源不可用则关闭。课程 `sourceCourseId` 不足以打开报名。
7. typed overlay 由 `AI_PORTAL_TYPED_OVERLAY` 控制；test/dev 默认开启以保持 005 行为，production/staging 默认关闭，启用需单独批准。
8. 消费者：`/api/public/content*`、typed 页面、CMS `content_ref`、`/admin/content`。删除策略：停用 overlay 后公开回到已审核 CMS 页；撤权内容不得回退到旧泄露页。

## 非目标

不改 DNS，不自动发布，不打开作品 flag，不把 Memory stub 写成真实源接入。
