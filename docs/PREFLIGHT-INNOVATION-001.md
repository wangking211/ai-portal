# AP-INNOVATION-001 · 00 预检（Portal 仓）

- 日期：2026-12-26
- 任务包：`AP-INNOVATION-001_Talent_Portfolio_Showcase_Commerce_Codex_V1.0.zip`
- 本仓：`wangking211/ai-portal` · `main` · `e23c30108b94de08cbe64a9a224046ee8a49a0de`
- 环境：本地 Windows。未改 DNS，未部署，未付款。
- 未覆盖工作区：`scripts/e2e_003.mjs` 有未提交本地改动；`frontend/AGENTS.md` 仍为未跟踪生成文件。

任务包 AUDIT 记录的 Portal SHA 是 `1bf56a3`。实施前已 fetch，当前 `origin/main` 为 004B 提交 `e23c301`。

## Checkout / SHA

| 工程 | 本地路径 | Git | SHA / 状态 |
|---|---|---|---|
| ai-portal | `products/ai-portal` | `origin/main` | `e23c301` |
| ai-platform | `E:\workSpace\AIProjectV2\ai-platform` | `origin/main` | `5e63d5392c0d24d262fd6272c80bf485eed53b25`（与 AUDIT 一致） |
| ai-course 工作副本 | `E:\workSpace\AIProjectV2\ai-course` | **无 `.git`** | 不能当作权威 checkout |
| ai-course GitHub 对照 | `_github_ai_course` | `origin/main` | `eba5c3c7df3e75f824d58bfe304ff180c168518d`（与 AUDIT 一致） |
| Career 独立仓 | 本机原先缺失；预检只读 clone | `wangking211/career-platform` HEAD | `ed840d7ca754b58eb1e556529f00fe198b731ebe`（与 AUDIT 一致） |
| Career 平台内树 | `ai-platform/products/career-platform` | 随平台仓，无独立 `.git` | 工作区已加 `0019_career_portfolio_public_profile`（未提交） |
| robot 本地树 | `E:\workSpace\AIProjectV2\robot` | **无 `.git`** | GitHub `ls-remote` HEAD `d5efcf0f482c534091e9e66ced71df3772d134d5` |
| assessment | `products/assessment` | `origin/main` | `be1d193`（与 AUDIT 一致；工作区有 `platform.lock.json` 改动） |
| deeptutor-platform | `products/deeptutor-platform` | `origin/main` | `c8861d3`（与 AUDIT 一致） |
| mind-os | `products/mind-os` | `origin/main` | `5c4b67b`（与 AUDIT 一致） |

GitHub API 对 `ai-course` / `career-platform` / `robot` 返回 404，按私有仓处理；SHA 以 `git ls-remote` 为准。

## Career 权威

独立仓 `ed840d7` 只有 60 个文件，迁移头 `0003`，README 仍是 profile/opportunity MVP。  
平台内树已有简历修订、辅导计划、雇主组织、申请人工决定；CA-01 在该树上新增迁移 `0019`。  
**操作确认（2026-12-26）：** 本地工作环境是 `E:\workSpace\AIProjectV2\ai-platform\products\career-platform`，跟随 `ai-platform` 主干 `main`（当前 `5e63d53`，与 `origin/main` 一致）。  
独立仓 `wangking211/career-platform` 不作为本轮写入点，不自动合并。CA-01 只改平台内树。

## 源能力盘点（只读）

- AICourse `HomeworkSubmission` 以 `(homeworkId, userId)` 唯一，再次提交会覆盖 content/attachments/score，并用 `updatedAt`。没有不可变 `source_revision`。
- 批改路由在 `homework.organizationId` 为空时跳过组织角色检查；`gradeSubmission` 服务层只核 tenant。无 org 旁路仍在。
- `ResearchProject.outcomes` 是文本字段，不是成果文件治理。
- `GuardianBinding.consentAt` 不能当作公开展示许可。
- AICourse `Resume.projects` JSON 不是 Career 作品集权威。
- Career 现有公开面是 matching consent / profile tags，没有 `get_public_profile` 或 portfolio attach。
- Portal 目前没有 `/works`、listing 表或源回源客户端。
- Robot 本地树可见 `product` / `order` / `finance` / `commerce-hub` 模块，但无 git、无 AGENTS、支付 sandbox 未核实。P0 只做调查；P1 保持 UNKNOWN/BLOCKED。

## 身份与跨产品试点

- ADR-001 仍有效：登录 authority 只在 Portal Auth 进程。生产 IdP 未部署。
- 本地 OIDC / 测试 RP 不是 AICourse 或 Career 真实 SSO。
- 无 audience-bound 服务身份与 2 tenant × 2 org 真实主体证明。跨产品 JOINT-01 为 BLOCKED，不能用共享管理员 token 绕过。
- 禁止用 email / 手机号做跨产品主体归并。

## Host / 路由

- 未知 Host 继续 404。本轮只做本地 host 验证，不改 `mizhike.com` DNS。
- 现有 CMS catch-all 会吞掉未保留的单段路径。`works` / `u` / `org` / `market` 必须从 CMS 页面路由中保留，避免和作品广场撞车。
- workspace / admin 继续走精确 host allowlist。

## 拟复用文件表

| path:symbol | owner | reuse/extend/new | consumer | evidence | rollback |
|---|---|---|---|---|---|
| `docs/ADR-001-identity-authority.md` | Portal Auth | reuse | BFF / RP | 现有 OIDC 测试 | 不改 issuer |
| `docs/ADR-002-product-boundary.md` | Portal | extend via ADR-003 | 公开展示 | 本预检 | 关闭 showcase flag |
| `src/ai_portal/portal_store.py` 发布/RBAC | Portal | reuse CMS 审核发布分权 | admin | `tests/test_rbac.py` | 不改 CMS 指针语义 |
| `src/ai_portal/content_schema.py` | Portal | extend 保留路由 | CMS / renderer | 现有 schema 测试 | 恢复保留前缀 |
| `src/ai_portal/catalog.py` | Portal | reuse 只读产品投影 | workspace | 现有 catalog | 不新建 registry |
| `src/ai_portal/sanitize.py` | Portal | reuse | 公开文案 | 现有 XSS 约束 | — |
| `src/ai_portal/audit.py` | Portal | reuse | 审核日志 | 现有 audit | — |
| `src/ai_portal/media_upload.py` | Portal | reuse 已批准衍生预览 | 公开 renderer | 004A/004B | 不收原始作品附件 |
| AICourse homework submit/grade | AICourse | extend 必须在源仓 | Career / Portal | 只读盘点 | AC-01 未做 |
| Career profile/consent | Career | extend 必须在权威 checkout | Portal `/u/:slug` | 只读盘点 | CA-01 未做 |
| Robot product/order | Robot | P1 调查 | Portal `/market` | 模块名可见 | 不接入收款 |

新增 listing 表只保存展示投影、源引用和审核状态，不保存作品正文、原始附件、成绩或联系方式。消费者是公开 `/works`、工作台申请、管理端审核。回滚：`AI_PORTAL_SHOWCASE_ENABLED=false` 并停止读取 listing。

## 基线红灯

- 本地 `python -m pytest -q` 作为本轮 Portal 基线，结果写入实施报告。
- GitHub Actions：`e23c301` 的 `ci#13` 页面显示 failed。未取得 job 日志，不把失败原因写成已定位。
- 004B 报告中的本地 HTTP/TLS/staging 通过不是同 SHA GitHub CI。
- AICourse / Career / Robot 本轮未跑对方仓测试。

## Exit

- SHA 与 Career 双仓差异已记录。
- ADR-003 已起草，**尚未获得 owner 批准**。
- 源合同、SSO、真实成人试点主体均未就绪。
- 允许的下一步仅限 Portal 本地 fail-closed 投影：flag 默认关；源不可用则隐藏/503；不把 fixture 写成 JOINT PASS。
