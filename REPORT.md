# AP-PORTAL-002 实施报告

- Portal base：`a7bedd1e1fc65a6a48b18bfbdc62ddc2aa72316c`（实施前 HEAD，与任务包基线一致）
- Portal head：本轮提交到 `wangking211/ai-portal` `main`；push 后以 `origin/main` 实际 SHA 为准。
- Platform：`5e63d5392c0d24d262fd6272c80bf485eed53b25`（未改 registry / CI pin）
- AICourse：本地路径 `E:\workSpace\AIProjectV2\_github_ai_course` HEAD `fbc0d6225a838c138a63d9ad9facaa34782164fa`；`E:\workSpace\AIProjectV2\ai-course` 无 `.git`
- DeepTutor：`c8861d3a2b26d95d25456e6a04487d5f66511a48`
- 身份 authority：继续使用本仓 Authlib 本地 IdP，仅 development/test fixture。生产应替换为具备运维能力的成熟 OIDC Provider，并更新 ADR-001。
- Next frontend ADR：`docs/ADR-003-nextjs-frontend.md`。锁定 `next@16.5.3`、`react@19.2.3`、`react-dom@19.2.3`。锁文件：`frontend/package-lock.json`、`requirements.lock`。
- Next BUILD_ID：`jtxv7eYUJoQG0nY9FURTQ`（生产构建）。本地验证使用 `next dev`，不是该 production server。

## 门禁

| Gate | 结果 | 说明 |
|---|---|---|
| R0 | FAIL | 原 18 项已本地复跑通过；随后 31 项通过。GitHub CI 未跑，无 CI URL。wheel 本地 smoke 通过。 |
| R1 | FAIL | F01–F08/F11 多项本地修复并有单测。跨两个真实 origin 一次密码、独立 callback cookie、全局退出时限未做浏览器证明。 |
| R2 | FAIL | Next 双站可用 Host 头验证；集团站桌面/移动浏览器已测。教育站无本机 DNS，缺双域桌面/移动截图。CMS UI 已实现，未完成角色浏览器 E2E。 |
| R3 | BLOCKED | 无 AICourse/DeepTutor staging 授权、真实账号与平台 pin PR。本地 `/rp/aicourse` 仍是测试 RP。 |
| R4 | BLOCKED | 无 staging TLS、备份恢复、扫描与压力演练。 |

结论：**LOCAL GO（继续开发） / STAGING NO_GO / PRODUCTION NO_GO**。不得将本地 RP、mock 或仓库自报当作真实产品验收。

## R0 复测

```text
# 实施前
python -m pytest -q
# 18 passed, 17 warnings in 60.55s
# 日志 evidence/r0-pytest-baseline.log

# 整改后
python -m pytest -q
# 31 passed
# 日志 evidence/pytest-002.log
```

原 24 项验收未全部用浏览器重拍。001 报告中的“尚未提交”已过时：基线 commit 已在 `origin/main`。

## F01–F14

| ID | 处理 | 证据 | 剩余风险 |
|---|---|---|---|
| F01 | Portal 只连 portal DB；目录走 Auth `/internal/directory` | `tests/test_r1_hardening.py::test_portal_source_does_not_open_identity_db` | 本地仍共享 data 目录文件权限，staging 需分卷/分凭据 |
| F02 | `APP_ENV` fail closed；demo seed / local RP 仅 dev/test | `test_staging_boot_refuses_demo_defaults` | 未做 staging 实机启动 |
| F03 | 登录 CSRF、state 绑定 browser/host/client、原子消费 | 登录负向与 live PKCE 测试已改走 CSRF | 跨 origin 浏览器 SSO 未跑 |
| F04 | 全路由 Host/surface；dev 单 host 仅 loopback 名 | `test_unknown_host_and_wrong_surface_rejected` | workspace/admin 独立 host cookie 未做浏览器取证 |
| F05 | 目录停用后 `/api/me` 401；IdP logout 撤销 token | `test_disabled_account_loses_portal_access` | 无 back-channel logout；多 RP 浏览器退出未测 |
| F06 | 会话仍按目录组织成员校验 | 原 org switch 403 测试 | 尚无独立组织级角色模型 |
| F07 | Cookie 写操作 CSRF + 安全头 | `test_csrf_required_for_cookie_writes` | 未做完整浏览器 CSRF 矩阵 |
| F08 | revision = max+1；publish 要求 draft + CAS | `test_rollback_then_new_draft_uses_monotonic_revision` | 未做多进程并发压测 |
| F09 | Admin CMS API + Next 编辑/发布/回滚 UI | API 角色测试；UI 未完成浏览器角色流 | 审核流仍偏薄 |
| F10 | 目录投影区分 local-rp / pending；非 dev 拒绝 localhost launch | `/api/apps` 测试 | 平台 registry 仍未登记 |
| F11 | HMAC 去重、payload hash、lead+outbox 同事务 | 幂等冲突 409；浏览器提交 lead queued | AICourse 移交仍 queued，无外部回执 |
| F12 | 旧第二 RP 测试仍是二次登录，不是同一浏览器跨 origin | 无新浏览器 trace | 保持 FAIL/NOT RUN |
| F13 | `/ready` 查 DB+目录；JWKS 可轮换并保留旧钥；wheel 含 migrations/fixtures | wheel smoke；`test_jwks_rotation_keeps_old_public_key` | 未验证旧 token 在轮换窗口内的完整登录 |
| F14 | 品牌改为知习行；课程标规划中；无假案例 | 集团站桌面/390 移动浏览器；教育站 Host HTTP/Next | 教育站浏览器域名未解析 |

## 32 项新验收

见 `tests/acceptance-002.csv`。摘要：本地 API/单测通过若干 P0；CI、双 origin SSO、真实产品、staging 为 FAIL / NOT RUN / BLOCKED。

## 浏览器与 HTTP

本地真实进程，非 mock：

- Next `http://127.0.0.1:3010/` 集团站桌面与 390×844，无横向溢出（`scrollWidth=390`）
- 咨询表单提交成功，lead `a24ef144-6831-4c68-9bf9-245472a722ef`，状态 `queued`
- `/workspace` 未登录跳到 Auth PKCE 登录页
- `Host: edu.example.test` 时 Next 渲染知习行教育与课程中心“规划中”
- 未知 Host 404；伪造 `X-Forwarded-Host` 仍返回 corporate

教育站与双域同构建的浏览器 DNS 截图未完成。开发机 hosts 未改。

## 身份与产品

- issuer：本地 `http://127.0.0.1:8100`
- 映射：issuer + sub → tenant/organization；Portal 不读 password_hash
- AICourse 现有 SSO 仍要求 email；本 IdP discovery 仍是 `openid profile`，未伪造 verified email。真实接入应预配映射并关闭未批准 JIT
- DeepTutor 本轮未改产品仓
- 平台 `registry.json` 未加入 ai-portal；`products/device-control` 缺失风险仍在，未为 Portal 跳过全量检查

## 未完成与负责人

| 项 | 状态 | 负责人 |
|---|---|---|
| GitHub Actions 实跑 | 以 push 后的 Actions 结果为准；提交当时尚未完成 CI | portal owner |
| 跨 origin 浏览器 SSO / 独立 cookie | NOT RUN | portal owner |
| 平台 registry + CI pin | BLOCKED | platform owner |
| AICourse / DeepTutor staging SSO 与 lead/目录 API | BLOCKED | 各产品 owner |
| staging TLS / 备份 / 扫描 / 压测 | BLOCKED | deploy owner |
| MindOS 数字员工 | BLOCKED | MindOS owner，需授权 |

用户已要求提交并推送。GitHub CI 未在提交前完成，不得把本地 pytest 写成 CI 通过。
