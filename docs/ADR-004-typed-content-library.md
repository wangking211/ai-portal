# ADR-004 · 类型化内容库与站点绑定

- 状态：**本轮实施草案**（AP-PORTAL-005）
- 日期：2026-12-26
- 关联：ADR-002、ADR-003、`contracts/CONTENT.md`（任务包）

## 背景

004B 的 CMS v2 只保存站点页面块。005 需要 57 门课程、23 个培养方案、12 个产品和 8 个师资角色在多站点复用，并固定已发布 revision。页面块不能表达来源 digest、字段出处、跨站绑定和逐站审核。任务包 config 不是 CMS v2 导入格式。

## 决策

1. 新增 `content_entities` / `content_revisions` / `content_site_bindings`。现有 `page_revisions` 继续服务营销页。
2. 实体类型仅限 `product` / `course` / `program` / `faculty_role` / `faculty_profile` / `project_template`。作品不建第二套 Work 表，只引用已有 listing。
3. 导入先 dry-run，再写草稿。不自动发布，不导入作品样例，不写虚构姓名、班期、价格。
4. 站点公开读取只走已发布 binding 的 pinned revision。共享实体更新形成新 revision，不改旧站指针。
5. CMS v2 新增 `content_ref` 块，必须 pin revision。旧块保持可读。
6. 课程报名、班期、费用只在 AICourse 映射且 offer 可查时开放；否则仅咨询。
7. 作品 flag、生产发布、DNS、收费仍需独立批准。

## 新表理由

- 消费者：导入 dry-run、后台内容总览、公开课程/方案/产品/师资页、站点绑定与回滚。
- 现有表不能保存 typed payload、source digest、pinned revision 和逐站 override。
- 删除策略：停用公开 typed 路由后，历史 revision 保留审计；CMS 页面不受影响。

## 回滚

停止写入新 binding，公开 typed 路由回退到既有 CMS 页面。不回滚已发布 CMS revision，不改 Auth。

## 未批准事项

- 生产自动发布 005 内容库
- 把规划课程写成已开班
- 虚构师资或作品入库
- 打开作品 flag 或交易
