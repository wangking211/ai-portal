# R4-06A 作品中心与成长中心整合 — Phase 0 基线盘点

- 任务包：`AP-PORTAL-006B-02-R4-06A_Works_Center_Integration_V1.0.zip`
- 任务包 SHA-256：`0DC71DE4F44041D4DD4D405071FA3C3CE17DB6753EAB4FF427E09B8C15FFA749`
- 盘点日期：2026-12-31
- Portal 盘点基线：`d985605`（工作期间并行会话继续提交官网相关文档/重定向；本任务只暂存自身文件，不吸收或覆盖并行改动）
- 结论：**复用既有 AP-INNOVATION-001 Showcase，补齐成长中心入口/作品摘要与作者端编辑体验；真实 AICourse 源接口和跨产品授权仍未打通，真实源状态保持 `BLOCKED_REAL_SOURCE`。**

## 1. 现有实现核验

### 1.1 公开与作者页面（已存在，继续复用）

| 路径 | 现状 | R4-06A 处理 |
|---|---|---|
| `/works` | 公开作品广场，消费 `/api/public/works`；源不可用 503、草稿/撤回隐藏 | 不改公开路由契约，仅复用 |
| `/works/[slug]` | 公开作品详情；回源校验 revision/digest/grant | 复用 |
| `/u/[slug]` | 公开个人主页；Career 公开 profile + 已发布 listing | 复用 |
| `/org/[slug]/works` | 机构展厅；限当前站点/租户/机构 | 复用 |
| `/workspace/works` | 已有作者 listing 草稿/提交/撤回页面，但只有单表单与列表 | **升级为作品中心**；仍复用同一页面与同一 `/api/workspace/works` API |
| `/admin/works` | 运营审核、批准/驳回/发布/撤出 | 复用，不新增审核页 |
| sitemap | `state = 'published'` 且回源校验通过才输出 | 复用 |

### 1.2 后端模块与数据表（已存在）

- `src/ai_portal/showcase_routes.py`：公开/工作台/运营路由、源回源与预览媒体保护。
- `src/ai_portal/showcase_source.py`：`PublishableProjection`、`SourceDenied/SourceUnavailable`、`MemoryShowcaseSource`（仅测试）、`HttpShowcaseSource`、`assert_showcase_grant`。
- `src/ai_portal/showcase_store.py`：`showcase_listings` 的 draft/transition/public 投影与写入围栏。
- `src/ai_portal/migrations/008_portal.sql`：`showcase_listings`，唯一约束 `(site_id, slug)` 与 `(site_id, owner_product, work_id, revision_id)`。
- `012`–`019` 系列：CMS/统一迁移/激活根与撤回围栏沿用；`022_portal.sql`：站点级写入围栏、终态撤回；`023_portal.sql`：撤销回执不可复活。
- `docs/ADR-003-showcase-projection.md`：仍为 **待批准**，本任务不改变 ADR 状态。

### 1.3 功能开关与安全门禁

- `AI_PORTAL_SHOWCASE_ENABLED` 默认 `false`（`config.py`），关闭时公开/工作台 Showcase API 返回 404。
- 公开读取每次都回源核验 `public_showcase`、固定 revision/digest/grant_ref/grant_version，并校验成年、年龄验证、团队同意与导师审核。
- Portal 仅保存 listing 展示投影，不保存作品正文、附件、成绩、私密评语或订单主记录。
- 多域隔离：`/api/me/growth`、`/api/workspace` 属 workspace surface；public/admin surface 拒绝。
- 未修改 nginx/DNS/TLS/生产配置，也未打开生产 flag。

## 2. R4-06 与 R4-06A 的差距盘点

| 编号 | 差距 | 基线事实 | 本轮结论 |
|---|---|---|---|
| G-01 | 成长中心导航没有清晰的「作品中心」入口 | `/workspace`、`/workspace/growth` 底部导航只写“我的成果”；成长页签无作品入口 | 在导航、成长页签、成长总览补「作品中心」入口，复用 `/workspace/works` |
| G-02 | 成长总览没有作品成果摘要 | `/api/me/growth/overview` 只聚合 Career；无作品摘要 | 新增只读 `/api/me/growth/works`，由 Portal BFF 从 Showcase listing 组合精选/最近/待完善；不写入 Career |
| G-03 | 作者端仅有最小创建/提交/撤回表单 | 缺状态摘要、筛选、编辑、导入前核验与来源状态说明 | 升级 `WorkspaceWorks` 与既有 `/api/workspace/works`；新增 draft/rejected 元数据 PATCH |
| G-04 | 生命周期状态与任务包不完全同名 | 现有状态：`draft/in_review/approved/published/withdrawn/rejected` | 映射展示为草稿/审核中/待发布/已发布/已撤回/待完善；不新建表、不添加无消费者的 `archived`/`changes_requested` 状态 |
| G-05 | 成长时间线只有 Career 数据 | `portal_app.py` 仅组合 Career 目标/计划/行动/证据 | 当 Showcase flag 开启时，组合 Portal audit 中当前作者自己的作品生命周期事件 |
| G-06 | 真实 AICourse 源接口不存在 | 当前 `HttpShowcaseSource` 调用 `/internal/innovation/v1/publishable-projection`、`/eligible`、`/public-profile`；`E:\workSpace\AIProjectV2\ai-course` 无 `.git` 且代码检索未发现任务包建议的 `/internal/v1/showcase/*` | 保留既有 HTTP adapter 契约，不伪造真实联调；任务包建议路径与现状差异登记为 `BLOCKED_REAL_SOURCE` |
| G-07 | DeepTutor / RI / Content Intelligence / 外部链接无源 adapter | `showcase_source.py` 仅支持 `owner_product=ai-course`；`PURPOSES` 只有四种用途 | 来源筛选项如实展示“未接入”，不生成替代数据；补充 `recruitment_share` 为独立用途常量但不开放其路由 |
| G-08 | Career 作品证据引用/任务绑定未真实接通 | CP-GROWTH 支持 `resource_ref`/绑定与证据投影，但 AICourse 侧无真实授权/绑定联调 | 时间线可显示 Portal 作品事件；真实 AICourse→Career 证据/任务绑定保持 `BLOCKED_REAL_SOURCE` |
| G-09 | 导师分配关系未实现 | Showcase 只区分作者/租户/机构与运营审核；无导师分配表或源关系 | 跨租户/跨机构/非作者已有拒绝；导师按分配关系访问保持 `BLOCKED_REAL_SOURCE` |

## 3. 本轮安全与架构约束

1. 继续遵守 ADR-003 边界：Portal 只保存 listing 投影与审核发布状态。
2. 不新建数据库表、不新增迁移；沿用 `008`/`022`/`023` 的唯一约束、撤回围栏与回执。
3. 所有作者写操作要求登录 session + CSRF；运营写操作仍要求 `site.publish` / 站点权限。
4. 来源不可用、授权撤销、revision/digest 不匹配时，公开入口与成长作品摘要 fail closed，不显示旧缓存。
5. 不修改 `ai-course`、Career、DeepTutor、Robot 仓库；不部署、不打开生产 flag。
6. 真实源缺失与未跑 E2E 必须保留 `BLOCKED_REAL_SOURCE` / `NOT_RUN`，fixture 不得冒充真实集成。

## 4. 基线测试入口

- 既有：`tests/test_006a_showcase.py`、`tests/test_innovation_ap01.py`、`tests/test_005.py`、`tests/test_006b01r3a_b02b1.py`、`tests/test_006b01r3a_b02b2b1.py`、`tests/test_r406_growth.py`。
- 新增：`tests/test_r406a_works_center.py`；验收矩阵：`tests/acceptance-006b02-r4-06a.csv`。

## 5. 后续更新（2027-01-01）

- `wangking211/ai-course` 已按本基线缺口实现 showcase 源端适配，提交 `f769913`：`HomeworkSubmission` 批改快照派生不可变 revision/digest、`ShowcasePurposeGrant` additive 迁移、`/internal/innovation/v1/eligible` 与 `/internal/innovation/v1/publishable-projection`、作者 grant/revoke API、audience-bound 服务 token 与 adult/IdentityLink/teacher-review fail closed；真实隔离 PG16 集成测试通过。后续提交 `6026893` 增加作者端「作品授权」UI（`/user?tab=showcase-grants`、`GET /api/showcase/works`），提交 `2f08785` 增加 UI 组件交互测试（mocked fetch，2 tests）。提交 `d3b4bac` 增加团队成员逐人授权：`ShowcaseWorkContributor` additive 表/迁移、邀请/同意/拒绝/撤回 API、`team_consent_incomplete` 原因与作者端团队授权 UI；所有受邀成员须完成身份映射、成年核验并本人同意，成员或同意状态变化会改变不可变 revision 使旧 grant 失效，单作者 revision 保持兼容。详见 Portal 实现报告 1.3 与 `ai-course/docs/architecture/SHOWCASE_SOURCE_CONTRACT.md`。
- 已完成 Portal `HttpShowcaseSource` 经 loopback HTTP 真实 route handler（隔离 PG16）的 eligible→发布→公开读取→撤权隐藏闭环（基于 `f769913`；`d3b4bac` 团队贡献者链路尚未重跑 Portal loopback HTTP）；完整 Next 构建/staging 的 JOINT-01、其他 purpose UI、预览媒体/公开主页绑定、作者授权/团队逐人授权 UI 真实浏览器 E2E 仍未做，真实 Gate 仍未通过。
