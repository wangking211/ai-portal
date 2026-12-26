# AP-PORTAL-005 执行回执

- 日期：2026-12-26
- 任务包：`AP-PORTAL-005_Content_Curriculum_Faculty_Showcase_CMS_TaskPack_V1.0.zip`
- repo / 基线 SHA / 新 SHA / 分支：`ai-portal` / `79fc2ad33bb1f853973c6cc981a4ef551d7e993a` / 尚未提交 / `main`
- 环境：Windows 本地 pytest 与 frontend typecheck。未改 DNS，未发布生产，未打开作品 flag，未导入作品样例。
- 验收矩阵：`tests/acceptance-005.csv`
- `frontend/AGENTS.md` 仍为未跟踪生成文件，不纳入交付。
- 同一次提交包含此前 004B 生产核对留下的域名校正：职业学院使用 `skills.mizhike.com`，`career.mizhike.com` 继续保留给 Career Platform。这不是 005 内容发布。

## 每项任务

| 任务 | 结果 |
| --- | --- |
| 005-00 基线与 CI | PARTIAL。基线 SHA 与任务包一致。本地 pytest / frontend typecheck 已跑。同 SHA GitHub CI、browser、TLS、staging **NOT_RUN** |
| 005-01 结构化内容库 | PASS_LOCAL。ADR-004、migration 009、dry-run/草稿导入、审核发布分权、pinned revision |
| 005-02 课程/培养方案 | PARTIAL。57 课 / 23 方案可草稿导入；发布后 typed 目录/详情仅咨询。真实 AICourse offer **NOT_RUN** |
| 005-03 产品详情 | PARTIAL。12 产品可草稿导入；未验证能力标 planned，CTA 仅咨询。registry 真实入口 **NOT_RUN** |
| 005-04 师资 | PARTIAL。8 个角色模板，无虚构姓名/头像。真实师资授权档案 **NOT_RUN** |
| 005-05 作品中心 | PARTIAL。flag 仍默认关闭；展厅映射、有界分页、profile 逐条回源。真实源浏览器验收 **NOT_RUN** |
| 005-06 跨产品源合同 | BLOCKED。无 2 tenant × 2 org 真实源；Career 另仓未合并 |
| 005-07 AI 内容运营及咨询 | NOT_RUN。P1 |
| 005-08 视觉与移动 | PARTIAL。typed 详情主栏+侧栏、课程折叠、手机贴底 CTA。8 站截图与真机 **NOT_RUN** |

## 已实现

- 任务包 config 以 UTF-8 放入 `content/005/`，不当作 CMS v2 importer。
- 新增 `content_entities` / `content_revisions` / `content_site_bindings` / `content_import_receipts` / `showcase_org_halls`。
- 导入先 dry-run，再写草稿；幂等 hash；作品样例永不入库；不自动发布。
- 公开 typed 路由只在站点 binding 已发布后覆盖 CMS。`gen-101` 这种一对一旧 slug 可在审核发布后切到真实课程；`aigc-101` 等方向页保持旧 URL，不把方向当成课程。
- 无 `sourceCourseId` 时报名关闭，只提供咨询。PR-22 保持 elective。
- CMS v2 增加必须 pin revision 的 `content_ref`。
- 后台 `/admin/content` 已具备 dry-run、草稿导入、提交、批准、拒绝、撤回、归档、按站发布/回滚的主路径。管理后台剩余完善按用户要求延后。
- 师资公开页在无真实档案时显示“师资安排待确认”；AI 导师角色带 AI 标识。
- 作品 flag 默认关闭。机构展厅按批准 org slug 映射；profile 上的 Career 作品必须能回源核验 listing。

## 迁移与回滚

- 新迁移：`src/ai_portal/migrations/009_portal.sql`
- 回滚：停止写新 binding，公开 typed 路由回到既有 CMS 页面。不回滚已发布 CMS revision，不改 Auth。
- 兼容：未发布 005 内容时，原 `/courses`、`/programs`、产品页继续走 CMS。

## 测试命令与结果

- `python -m pytest -q tests/test_005.py`：**8 passed**
- `python -m pytest -q`：**131 passed**
- `cd frontend && npm run typecheck`：通过
- `cd frontend && npm run lint`：通过
- 同 SHA GitHub CI URL：**NOT_RUN**
- HTTP/TLS/staging E2E：**NOT_RUN**
- 8 站桌面/平板/手机截图、iOS/Android/微信：**NOT_RUN**

以上是本地证据，不是同 SHA CI，也不是生产 GO。

## 源系统与真实内容

- 课程 `sourceCourseId` 仍为空，availability 为 planned。
- 产品 `sourceRegistryId` 为空，capabilityClaimsState 为 review_required。
- 师资只有角色模板，没有真实姓名、头像、证件。
- 作品继续走既有 listing + 源 grant；Memory stub 只用于测试。
- 任务包 `career-skills` 关系仍写 `career.mizhike.com`；现网职业学院域是 `skills.mizhike.com`。导入按 `siteId` 绑定，本轮未改生产域名。

## 未完成 / 阻断

- 同 SHA GitHub python/frontend/browser/tls/staging
- 005 内容库生产导入与发布（需书面批准）
- 真实 AICourse offer、师资授权、registry 产品入口
- 作品 flag、2×2 真实源联调、Career 权威树
- P1 AI 运营与咨询编排
- 8 站视觉截图与移动真机
- 管理后台剩余完善
- 生产 GO

是否可上线：**NO GO**。作品 flag、DNS、发行和收费仍需单独确认。
