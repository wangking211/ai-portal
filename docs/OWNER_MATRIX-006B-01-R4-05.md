# OWNER_MATRIX — AP-PORTAL-006B-01-R4-05 T00 权威与存量检查

- 核查日期：2026-12-31
- 任务包：`AP-PORTAL-006B-01-R4-05_Unified_Service_Catalog_Commerce_and_Fulfillment_TaskPack_V1.0.zip`
- 参考包完整性：`SHA256SUMS` 12/12 匹配；参考 `python -m unittest discover -s tests -v` → 14 tests OK（仅独立 oracle，不是产品/交易/履约验收）。
- 核查方式：只读检查实际工作区与源码；未修改 AICourse / DeepTutor / `ai-platform` 根目录；未发起真实交易或生产变更。

## 1. 实际仓库/工作区基线

| 工作区 | 路径 | Git / HEAD / 分支 / dirty | 说明 |
|---|---|---|---|
| ai-portal（本轮实现仓） | `E:\workSpace\AIProjectV2\ai-platform\products\ai-portal` | 独立嵌套 git 仓；baseline `ea36d0e364bc37c3f9e8f5d92a39d8e524c6f66f`，`main`；改动前仅未跟踪 `frontend/AGENTS.md` | 已含 R4-04 Portal 侧代码；R4-04 run #65 五 job success；R4-04 真实 staging/真实 RP 仍未验收 |
| ai-platform 根 | `E:\workSpace\AIProjectV2\ai-platform` | `main`，HEAD `a873d5f28f7e907f98f2ca8de56f6551d332ad5f`；dirty `products/README.md`（用户既有修改，未触碰） | 平台 `foundation-auth/directory` 不作为交易/权益账本 |
| ai-course | `E:\workSpace\AIProjectV2\ai-course` | **不是 git 仓库**（无 `.git`，有 `.svn` 目录）；无法核对任务包 AUDIT 声称的 `d383e9c...`，无法提交可回滚 PR | 实际权威 schema 在根 `prisma/schema.prisma`（约 336KB），不是 `apps/pc/prisma/schema.prisma`；本地有完整订单/支付/退款/课程包代码，但本轮未修改 |
| deeptutor-platform | `E:\workSpace\AIProjectV2\ai-platform\products\deeptutor-platform` | 独立嵌套 git 仓；`main`，HEAD `c8861d3a2b26d95d25456e6a04487d5f66511a48`；clean | 身份仍是 shadow upstream 映射；未发现 Portal 服务 grant/usage/revoke 接口；本轮未修改 |

R4-03 完成情况：工作区内未找到 R4-03 已合并/已实测的完成证据；本矩阵不假定 R4-03 招生 handoff 已完成，R4-04 真实 SSO gate 亦未完成。

## 2. 真实能力/权威矩阵

| 能力 | 现有入口/权威 | 已有证据 | 是否复用/结论 | 缺口（T02/T03 需要） |
|---|---|---|---|---|
| 纯课程包 | AICourse `CoursePackage` / `CoursePackageItem` / `CoursePackageEnrollment` / `CoursePackagePush`；管理员与学员 `/api/course-packages`、`/api/admin/course-packages` | schema 与购买路由存在；`CoursePackageItem` 仅 `courseId`；`CoursePackageEnrollment` unique(`packageId`,`userId`) | 纯课程可继续复用，不模拟非课服务为课程 | 无通用多产品组件版本、sourceRef/grantRef、组织级多来源重叠；不能直接承载 DeepTutor/Assessment 等非课服务 |
| 订单与报价 | AICourse `Order` / `OrderItem`；`/api/orders`、`/api/course-packages/[id]/purchase`、`/api/payment/create`、`order-settlement.service.ts` | 服务端按 Course/Package 重新计算价格；Order 有 Decimal 金额/币种/orderType/deposit 等；OrderItem `courseId` 必填 | AICourse 是唯一交易/订单权威；Portal 不建订单/价格/支付表 | 无独立报价 quote/ttl、不可变组件快照、通用非课 `OrderItem`；R4-05 所需最小扩展未做（本地无 git 基线，保持 BLOCKED） |
| 支付/回调 | AICourse `Payment` / `Merchant` / `PaymentConfig`；`payment/create|notify|query|wechat|alipay` 路由；`settlePaidOrder` | Payment 有 `idempotencyKey` unique、callback 字段；订单结算幂等入口 | 复用现有支付通道路径，不另接第二套 | 未在本轮运行真实 sandbox/回调签名/错商户/错金额/重放测试；无服务级 fulfillment outbox |
| 退款 | AICourse `Refund`；`refund.service.ts`、`refund-outcome.service.ts`、管理端退款审批路由 | 退款单状态、审批、课程/订阅结果回滚逻辑存在 | AICourse 为退款/财务权威；Portal 只读异常投影 | 无按服务组件/来源 grantRef 的退款分配与部分退款撤权；无“退款完成 vs 撤权完成”双状态；本轮不改 AICourse |
| 订阅 | AICourse `SubscriptionPlan` / `Subscription`；`subscription.service.ts` | `Subscription` unique(`userId`,`tenantId`,`type`)，有起止时间；benefits 为文本 | 仅可评估既有订阅，不作为通用服务权益 | 非组织级多来源、benefits 非结构化、不满足多组件/重叠来源/按来源撤权模型 |
| 课程权益守卫 | AICourse `resolveCourseContentAccess`、`enrollment-access.service.ts`、lesson/progress/attachment 等路由 | 依赖 Enrollment/报名状态与有效期；源码存在 | 产品侧必须继续校验自身资源权限；Portal 不授权 | 未验证真实 SSO + 真实课程/班级/导师隔离；无 R4-05 多组件 grant |
| 履约/可靠任务 | AICourse `BackgroundJob`（type/dedupeKey/lease/attempts/nextRunAt/status）及 worker cron | 现有长任务队列 | 只能作为可复用基础，不能当 service fulfillment 账本 | 无通用服务履约记录、来源 grant/ref、撤权终态、事件 outbox/inbox、重试/死信/reconcile；本轮未在 AICourse 建表 |
| 外部服务权益 | DeepTutor 代码/模型 | 当前为 shadow identity/上游账号映射；搜索未发现 Portal 服务 grant/usage/revoke 接口 | T03 需要真实 DT 授权/计数/撤销契约 | 无法确认真实权益；按任务包 blocked，不显示 active |
| Portal CMS/目录投影 | `content_registry.py`/`content_types.py`/`content_store.py`：course/program/product/faculty/faq/consult_rule 等；`HttpOfferSource` 预留路径 `/internal/portal/v1/offers` | R4-01/02 CMS 已发布/审批/站点绑定；`_public_availability` 对 course 读取 offer source，源拒绝/故障回退 planned | 复用现有 CMS；Portal 只保存展示投影 | AICourse 未找到 `/internal/portal/v1/offers` 或服务目录 source 实现；无 `service_offer` 内容类型/正式 offer 引用；本轮不把示例 `offers.example.json` 导入 runtime |
| Portal 工作台/我的服务 | R4-04 `/workspace`、`/api/me`、`/api/apps`、`WorkspaceActions`；本轮新增 `/api/my-services`、`/workspace/services`、`/api/admin/service-exceptions` | 本轮 Portal 只读 BFF/页面测试通过（fixture source）；默认 source 未配置时 503，不伪造服务卡 | 复用 Next.js workspace、R4-04 launch/org switch/CSRF/审计 | 真实 AICourse 服务源接口与 staging 未实现/未接入；我的服务无真实数据，真实运营异常不可用 |
| R4-04 SSO/组织隔离 | `sso_policy.py` / `workspace_access.py` / `portal_store.py` / 现有 Auth | 本地 fixture/CI 通过；真实 staging/AICourse/DeepTutor 未通过 | R4-05 任何开通业务依赖真实 R4-04 gate；当前只可做只读/影子联调 | 真实 RP、真实三机构账号、真实撤权/全局退出未验收 |

## 3. 拟定示例套餐处理

- `config/offers.example.json` 仅作规划样例：`mode=planning_only`、`releaseAllowed=false`、6 个 `status=draft`、`price=null`、全部 `sourceRef=null`；仅 `ai-developer-8w` 标 `pilot=true`。
- 本轮**未**将该文件复制到 Portal 运行数据、未创建 CMS 发布、未生成价格/订单/权益/SKU；任何正式 offer 必须由 AICourse 维护真实版本、真实产品 SKU/资源、价格/条款/退款审批后在授权范围灰度开放。

## 4. 权威/边界结论

1. **AICourse 是唯一交易/订单/支付/退款/教育服务履约协调权威**；Portal 只做 CMS 展示、工作台入口投影与只读“我的服务”聚合，不能写价格/回调/权益/退款状态。
2. **DeepTutor / Assessment / Career / RI / MindOS / AITalent 尚未提供可验证的服务授权契约**；不能为未确认组件显示 active 或开放购买。
3. **不新增 Portal 交易/订单/履约表**：本轮无 Portal SQL 迁移（保持 25 个 migration，最后 `023_portal.sql`）；未来必要 schema 最小增量应落在 AICourse 既有模型/通用履约记录，且先解决 AICourse 无 git 基线与 owner/PR 流程。
4. **真实 Gate 仍 BLOCKED**：无真实 offer/SKU 映射、无定价/条款/退款审批、无真实 AICourse/DeepTutor staging 与 sandbox 支付证据、无真实 R4-04 SSO/组织隔离验收；不得宣告 A01–A22 通过。

## 5. 本轮可配置能力增量（不含价格/订单）

- Portal CMS 新增内置内容类型 `service_offer`（“服务套餐”）：管理员在 `/admin/content` 的“服务套餐”Tab 配置服务名称、摘要、适用对象、周期、交付方式、先修要求、预期成果、学习路径、内容大纲、交付标准、服务组成、咨询入口及可选的 `offerRef`/`offerVersion`。
- `service_offer` **明确禁止** price/amount/currency/orderId/checkoutUrl/payment/entitlement/grant 等字段（未知字段 422），固定 `purchaseMode=consult_only`；CMS 只保存展示投影，不保存价格/订单/权益。
- 公开页面通过既有统一 CMS 发布/回滚、站点绑定与多语言机制输出：`/services` 列表、`/services/{slug}` 详情、`/api/public/content/services[/{slug}]`；未绑定站点不可见，`offerRef`/`offerVersion` 等内部引用不进入公开 payload。
- 详情页明确告知“不提供在线价格、下单或权益配置”，咨询入口仅接受站内路径；未来对接 AICourse 等交易/履约模块时再以权威字段映射，不在 CMS 内伪造成交或授权。
- 价格、订单、支付、退款、履约仍由 AICourse/未来权威模块负责，本轮未实现、未测试真实交易。
