# ADR-008 · R4-05 Portal 只读“我的服务”投影契约

- 状态：已实施（仅 Portal 侧只读投影；不代替 AICourse 交易/履约验收）
- 日期：2026-12-31

## 背景

R4-05 要求统一服务目录、真实交易、多组件履约、我的服务与退款运营。T00 核查确认：

- AICourse 实际存在课程包/订单/支付/退款/订阅/BackgroundJob，但无通用服务组件版本、来源 grant、履约 outbox，且本地工作区无 `.git`。
- Portal 不能建第二交易账本、不保存价格真值、不写权益/退款。
- Portal 现有工作台（R4-04）可以安全承载只读服务聚合，但真实 source 尚不存在；必须 fail closed，不能 fixture 冒充真实服务。

## 决策

### 1. Portal 只读 BFF，不写交易/权益

- 新增 `src/ai_portal/my_services.py`：`ServiceProjectionSource` 协议、`HttpServiceSource`（读取现有受信任服务 API）、`MemoryServiceSource`（仅测试）、`UnavailableServiceSource`（默认）。
- 不新增 Portal SQL migration/表；不创建订单、报价、支付、退款、grant/usage 记录。
- Portal 侧不保存组件/价格/权益；读取结果仅用于展示，不能用于授权产品访问或启动。

### 2. 严格来源校验与 fail-closed

服务端从 R4-04 verified session + 服务端目录派生 `Scope(issuer, sub, tenant, org)`，通过受信服务身份和精确 `scope` 参数调用 source；请求上下文不接受浏览器传入的 tenant/org/sub/价格/支付状态。

source 返回必须包含匹配的 `scope`、`sourceVersion`、`services` 列表；Portal 逐字段校验并只保留白名单字段：

- 服务状态限定：`pending/provisioning/active/partially_active/failed/revocation_pending/revoked/expired/completed/refund_pending/refunded/unavailable`。
- 有效/完成组件必须带真实 `sourceRef` 与 `grantRef`；缺失则 503，不显示 active。
- 组件 `product`/权限类型/ID 严格正则校验；时间戳必须带时区；重复 ID 拒绝。
- `remainingUsage` 仅在 source 提供时显示；非法数值/NaN/负数拒绝。
- 不接受 source 提供的任意 URL/价格/token/财务字段；未知字段不会投影到响应。
- `nextAction.kind=launch` 仅允许在 `active`/`partially_active` 服务上，且 `productId` 必须为受限 product id；最终启动仍走 R4-04 `/api/apps/{id}/launch`（fresh scoped 校验），不信任 source 截图/链接。
- 超时、scope 不匹配、畸形 payload、来源错误/不可达统一 503；来源拒绝 scope 时 403；错误响应不包含上游内部细节。

### 3. 接口

| 接口 | 语义 |
|---|---|
| `GET /api/my-services` | 需 verified session（**fresh=True**）；按当前 scope 读取 source 并校验；`Cache-Control: no-store`；返回 `projectionVersion=r4-05-v1`、`sourceVersion`、`fetchedAt`、`organizationId`、`requestId`、`services`；默认未配置 source 返回 503，不返回假卡 |
| `GET /api/admin/service-exceptions` | 需 `audit.read` 权限（沿用租户管理员/平台管理员）；只读异常列表（`exceptionId/serviceId/componentId/product/status/reason/attempts/retryable/orderRef/traceId/occurredAt`），`readOnly=true`；不提供 POST/PATCH/DELETE，不能直接改财务/权益/退款 |
| `GET /workspace/services`（Next.js） | 复用现有 workspace/WorkspaceActions；401 跳登录，403/503/网络错误明确提示与重试，无服务时显示空态；不伪造服务卡/进度/启动链接；组织切换通过 R4-04 rotation 后重新按新 scope 加载 |

配置（均默认关闭）：

- `AI_PORTAL_SERVICE_SOURCE_BASE`
- `AI_PORTAL_SERVICE_SOURCE_TOKEN`
- `AI_PORTAL_SERVICE_SOURCE_AUDIENCE`（默认 `ai-course`）
- `AI_PORTAL_SERVICE_SERVICES_PATH`（默认 `/internal/portal/v1/my-services`）
- `AI_PORTAL_SERVICE_EXCEPTIONS_PATH`（默认 `/internal/portal/v1/service-exceptions`）
- `AI_PORTAL_SERVICE_ALLOWED_HOSTS`

非 dev/staging/production 若配置 source base 但无 token，启动失败。

### 4. 前端我的服务

- 新增 `/workspace/services` 页面，工作台底部导航增加“我的服务”。
- 展示服务状态（含即将到期）、来源订单/时间、套餐版本、组件状态/有效期/剩余用量（源有才显示）、下一步行动与官方启动入口（复用 R4-04 launch）。
- 不接收/展示任意外部 URL；无 localStorage/sessionStorage；不使用 `dangerouslySetInnerHTML`。
- 只读展示；页面明确声明价格、订单、支付、退款与权益以 AICourse/产品为准。
- 新增移动端网格/键盘焦点样式；未运行真实 R4-05 浏览器 360/390/430/1440 验收。

## 5. 可配置服务套餐内容类型（本轮增量）

Portal CMS 新增内置 `service_offer` 类型，支持运营管理员配置服务详情展示，但不做价格/订单：

- 字段：`id`、`slug`、`title`、`summary`、`audience`、`durationText`、`format`、`prerequisites`、`outcomes`、`learningPath`、`modules`、`deliverables`、`serviceComponents`、`consultHref`、可选 `offerRef`/`offerVersion`、固定 `purchaseMode=consult_only`。
- 严格校验：`price`、`amount`、`currency`、`orderId`、`checkoutUrl`、`payment`、`entitlement`、`grant` 等未知/财务/权益字段直接 422；`consultHref` 仅允许规范化站内路径；`serviceComponents.product`/`componentType` 限定格式。
- 复用现有 CMS 信封/草稿/审核/发布/回滚/站点绑定流程；`/admin/content` 自动出现“服务套餐”Tab（`EntityEditor` 提供基本、路径交付、服务组成、来源边界分区）。
- 公开投影：`/services`、`/services/{slug}`、`/api/public/content/services[/{slug}]`，仅输出审核发布且绑定当前站点的白名单字段；`offerRef`/`offerVersion` 与任何未来内部映射不公开；未绑定站点 404/空列表。
- 页面展示服务组成、学习路径、内容大纲、交付标准与咨询入口，并明确“不提供在线价格、下单或权益配置”；未来对接 AICourse/其他交易履约模块时，价格、订单、支付、退款、权益仍由权威模块提供。

## 2. 未包含/真实阻塞（不得用本 ADR 冒充）

- T01 正式服务目录与 AICourse 正式 offer 版本：未做真实 offer/SKU/sourceRef/价格/审批；Portal 仅提供可配置展示类型和可选 `offerRef`/`offerVersion` 字段，示例 `offers.example.json` 未导入 runtime。价格/订单/支付相关能力本轮按用户决策暂不实现，未来对接权威模块。
- T02 真实报价/幂等下单/沙箱支付/回调签名与并发 fence：未做（AICourse 无 git 基线，不能安全改动与回滚）。
- T03 多组件履约/撤权/outbox/retry/dead-letter/reconcile：未做；DeepTutor 无真实服务 grant/usage/revoke 契约。
- T05 真实退款分配/撤来源/运营审批：未做；仅有只读异常投影 API。
- T06 真实 staging AICourse + DeepTutor + Portal + Auth + sandbox 支付验收与发布：未做；A01–A22 全部没有真实 staging PASS。

## 回滚

仅 Portal 新增代码与页面，无数据库迁移/内容激活/交易数据；可 revert Portal 提交恢复原工作台。默认 source 未配置时不显示任何服务卡；不得回滚已发生的真实授权/退款（如未来存在），关闭新购保留有效服务。
