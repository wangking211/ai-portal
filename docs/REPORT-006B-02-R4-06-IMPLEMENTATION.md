# R4-06 统一个人成长中心 — Portal 隔离实现报告

- 任务包：`AP-PORTAL-006B-02-R4-06_Personal_Growth_Center_TaskPack_V1.0.zip`
- 基线报告：`docs/REPORT-006B-02-R4-06-BASELINE.md`
- 运行模式：**隔离开发/测试（isolated_test_only_until_security_gates_pass）**
- 当前状态：**Portal 已按上游 CP-GROWTH 契约完成适配并提交推送；未生产部署**
- 生产结论：**不改变任何真实 Gate；R4-06 生产安全门禁仍为 BLOCKED**

## 上游基线对齐说明

提交前复核发现 `ai-platform/main` 已包含 CP-GROWTH 个人成长闭环：

- Career 迁移头 `0037_career_service_commercialization`
- `career_api/growth/*`：profile、goals、plans/revisions/actions、evidence、grants、reviews、portfolio 等
- 读写 scope：`career:growth:read/write`
- `CAREER_GROWTH_ENABLED` 默认 `false`

因此本轮不向 `ai-platform` 推送任何 Career 代码；Portal 只作为 BFF/入口消费 CP-GROWTH 既有契约。此前旧基线上的 Career 简化草稿已从工作区撤回并备份到本地临时目录，不进入仓库。

## Portal 实现范围

### 1. BFF 与安全边界

- `src/ai_portal/growth.py`
  - `HttpGrowthSource` 调用上游 `/v1/growth/*`，按请求方法签发 dev/test 短生命周期集成 token：读使用 `career:growth:read`，写使用 `career:growth:write`
  - 仅允许 `development/test`；staging/production 由 `build_growth_source` 返回 fail-closed `UnavailableGrowthSource`
  - 校验 source origin、超时、响应大小和顶层结构；透传 `ETag`
- `src/ai_portal/portal_app.py`
  - 单资源代理：
    - `GET/PATCH /api/me/growth/profile`（CP-GROWTH 无档案的 404 映射为诚实的 `exists=false, version=0` 空状态；首次创建不要求 `If-Match`）
    - `GET/POST /api/me/growth/goals`、`PATCH /api/me/growth/goals/{goal_id}`
    - `GET/POST /api/me/growth/plans`、`GET /api/me/growth/plans/{plan_id}`
    - `POST /api/me/growth/plans/{plan_id}/revisions`
    - `POST /api/me/growth/revisions/{revision_id}/submit|accept|reject`
    - `PATCH /api/me/growth/actions/{action_id}`
    - `GET /api/me/growth/evidence`
    - `GET/POST /api/me/growth/grants`、`POST /api/me/growth/grants/{grant_id}/revoke`
  - 组合聚合：
    - `GET /api/me/growth/overview`：在 Portal BFF 内联合读取 Career profile/goals/plans/evidence/capabilities，衍生档案完整度、活跃目标/计划、待处理行动、最近动态、证据摘要与来源同步状态
    - `GET /api/me/growth/timeline`：从 Career 目标/计划/行动/证据聚合时间线
  - 写请求强制 fresh session + CSRF/Origin；转发 `If-Match` 与 `Idempotency-Key`；拒绝时写 `growth_denied` 审计
  - Portal 不落任何成长业务表；source 不可用返回 503，拒绝返回 403；不伪造空进度
- `src/ai_portal/config.py`：`AI_PORTAL_CAREER_SOURCE_*` 仅 dev/test；非开发环境配置会被安全启动检查拒绝
- `hosts.py`：`/api/me/growth` 归 workspace surface；public 隔离，admin 禁止
- `frontend/lib/proxy.ts`：代理白名单匹配 growth 全部读写路径并透传 `If-Match`/`Idempotency-Key`

### 2. Portal 前端「我的成长」

- `frontend/app/workspace/growth/page.tsx` + `frontend/components/WorkspaceGrowth.tsx` + `frontend/lib/growth.ts`
- 8 个页签：成长总览 / 个人档案 / 我的目标 / 成长计划 / 成长时间线 / 能力证据 / 成长报告 / 授权与隐私
- 字段与 CP-GROWTH 对齐：
  - 档案：`life_stage`、兴趣、自评能力、约束、目标国家/专业、出生年份；展示未成年人/监护人确认提示
  - 目标：`title/kind/status/start_date/end_date/alternative/source`；创建使用 `Idempotency-Key`，更新状态使用 `If-Match`
  - 计划：创建含里程碑与至少 1 项行动的 CP-GROWTH 计划；展示修订状态；支持 DRAFT 提交、REVIEW 确认生效/拒绝；仅在 ACTIVE 修订上更新行动状态与 check-in；只显示最小来源引用，不复制源对象
  - 时间线/证据：展示 CP-GROWTH 证据投影、来源、质量、状态、`official_certification` 与授权引用；不显示原始回答/分数/聊天全文
  - 授权：按 CP-GROWTH grantee 类型（ADVISOR/TEACHER/MENTOR）与允许的 purpose/scopes 创建授权，并支持撤销
  - 报告：仅规则汇总，明确 AI 生成关闭
- 工作台与服务页底部导航加入「我的成长」
- 无 `localStorage`/`document.cookie`/危险 HTML；错误与状态使用 `role="alert"/"status"`；输入均有 label，关键按钮满足触控尺寸

## 验证记录

| 检查 | 结果 |
|---|---|
| `python -m pytest tests/test_r406_growth.py -q` | **3 passed** |
| `python -m pytest tests/test_r406_growth.py tests/test_r405_my_services.py tests/test_r404_sso_workspace.py tests/test_r402_visual_contract.py -q` | **22 passed** |
| `npm run typecheck` | 通过 |
| `npm run build` | 通过（含 `/workspace/growth` 路由） |
| 真实 Career 进程联调 | **NOT_RUN**（未启动隔离 Career API；仅 MemoryGrowthSource 契约测试） |
| 真实浏览器 360/390/430/1440 套件 | **NOT_RUN** |
| 真实用户/顾问/教师走查 | **NOT_RUN** |

## 验收矩阵

详见 `tests/acceptance-006b02-r4-06.csv`（真实身份、PostgreSQL RLS、真实来源、浏览器 E2E 等仍为 BLOCKED/NOT_RUN）。

## 上线前仍需完成

1. Career 生产 OIDC/JWKS + membership、真实 PostgreSQL RLS 与安全评审；
2. 隔离环境启动 `CAREER_GROWTH_ENABLED=true` 与 Portal `AI_PORTAL_CAREER_SOURCE_*`，完成真实 HTTP 联调（当前仅 Memory fixture 通过）；
3. AICourse、DeepTutor、Assessment 经授权的真实证据事件/资源绑定联调；
4. 真实浏览器 E2E、移动端无横向滚动与用户/顾问/教师走查；
5. 生产默认保持 fail-closed，不得在门禁通过前启用或部署为生产服务。

## 本地验证

```powershell
cd E:\workSpace\AIProjectV2\ai-platform\products\ai-portal
python -m pytest tests/test_r406_growth.py -q
cd frontend
npm run typecheck
npm run build
```
