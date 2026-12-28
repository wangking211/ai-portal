# 006A 前置合同准备（咨询 / FAQ / 线索交接）

状态：`BLOCKED_REAL_SOURCE`（仅合同准备，不连接真实源、不建独立招生/交易系统）。本文件对应 `R5A-A8-03`。

## 边界

- Portal 只负责站点展示、咨询线索最小记录、同意/撤回、展示态指针对接与 BFF 会话；不复制 AICourse 的开班/名额/报名/权益/班级主数据，不复制 DeepTutor 辅导内容，不建独立 CRM/交易/支付/营销系统。
- AICourse 是课程、班级、offer、entitlement、真实 lead/报名状态的领域权威；DeepTutor 负责辅导与学习过程；MindOS 只执行数字员工任务和草稿；Portal 不自动发营销、收费、报名、承诺录取/签证/就业或招聘。
- 生产 `AI_PORTAL_SHOWCASE_ENABLED` 与 `enrollOpen` 默认关闭；真实源签字前只提供 `consultOnly=true` 咨询入口。

## FAQ / 推荐规则合同（准备）

1. 输入仅限：AICourse 或 MindOS owner 审核发布的 FAQ/知识条目（带 `sourceRef/version/approvedAt/owner`）、产品注册表公开字段、已发布课程/培养方案/项目模板的 `candidateDigest`/revision。
2. 输出：引用来源的只读展示或“仅咨询”动作；不得生成未批准费用/班期/名额/录取/签证/就业承诺，不得把 `review_required`/`planned` 能力写成已验证。
3. 推荐规则：只按显式规则给出站点/课程/培养方案候选，记录规则版本；跨租户/跨组织不混用；没有真实 offer/entitlement 时只给咨询链接，不展示“立即报名”。
4. 变更/撤回：知识条目或推荐规则更新必须重新审核；真实源不可用或版本过期时 fail-closed 隐藏/降级为咨询。

## 线索（lead）与同意合同

- 当前 Portal 合同：`POST /api/public/leads` 接受 `contact`（手机或邮箱，最小必要）、`purpose`、`consent`（必须 true）、`guardianConsent`（未成年人站点/监护场景）、`noticeVersion=portal-privacy-v1`；幂等键 `Idempotency-Key`；返回 `leadId/handoffStatus` 与一次性撤回凭证（UI 仅展示一次，不写证据）。
- 撤回：`POST /api/public/leads/withdraw` 使用凭证；撤回后不再对外 handoff/营销，保留审计所需最小记录；幂等传播到 AICourse 的机制待真实源合同确认。
- 真实 AICourse handoff 合同待补：endpoint、签名服务身份（issuer/audience/scope/exp）、请求/响应 schema、字段最小化、重试/幂等键、`202/pending` 与 `failed` 状态、撤回同步时延、PII 加密/密钥轮换、日志脱敏、失败告警。
- 人工异常升级：handoff 连续失败/撤回冲突/来源不可用进入人工队列并通知运营 owner；人工接管不得绕过同意/撤回与最小必要字段；保留 owner 与 SLA 待签。

## 待真实源 owner 签核的阻断项

| 项 | owner | 当前状态 |
| --- | --- | --- |
| FAQ/知识条目、推荐规则与版本 | MindOS / AICourse / Portal 内容 owner | `BLOCKED_REAL_SOURCE` |
| lead handoff、撤回幂等传播、凭据与 endpoint | AICourse owner + Portal backend owner | `BLOCKED_REAL_SOURCE` |
| 真实课程/班级/offer/权益与咨询转报名边界 | AICourse owner | `BLOCKED_REAL_SOURCE` |
| 真实成人师资授权、作品许可与机构展厅 | DeepTutor / Career / AICourse owner | `BLOCKED_REAL_SOURCE` |
| 生产发布/flag/SLA 签核 | deploy + feature owner | `NO_GO` |

未取得上述签核前，`tests/acceptance-005r5a.csv` 的 `R5A-A8-03` 保持 `BLOCKED_REAL_SOURCE`，不将 fixture 的合成 lead/作品/师资视为真实合同通过。
