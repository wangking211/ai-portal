# AP-PORTAL-001 执行报告

- 目标仓库：实施仓 `wangking211/ai-portal`（工作目录 `products/ai-portal`）。任务包原文目标仓为 `wangking211/ai-platform`。
- 平台基线：`ai-platform` `main` @ `5e63d5392c0d24d262fd6272c80bf485eed53b25`
- 最终 commit / 分支 / PR：尚未提交。本地已 `git init`，remote 指向 `https://github.com/wangking211/ai-portal.git`。用户未要求 commit/push。
- 实际路径与依赖：Python 3.12 + FastAPI Portal + Flask/Authlib IdP。草案 OpenAPI 已对照实现本地子集。平台 `foundation-auth` 仍是 HS256，不是 OIDC。
- ADR：`docs/ADR-001-identity-authority.md`、`docs/ADR-002-product-boundary.md`

## 任务状态

| ID | 状态 | 证据 |
|---|---|---|
| 001-A | PASS | `docs/current-state.md` |
| 001-B | FAIL | 产品可独立测试；`registry.json` / 平台 CI pin 未改，无 CI 日志 |
| 001-C | PASS（本地） | 本地真实 Authlib IdP；`tests/test_oidc_live.py`；浏览器登录 |
| 001-D | PASS（本地） | 会话、组织切换 403、退出撤销；`tests/test_session_org.py` |
| 001-E | FAIL | Host 路由 HTTP 已验证；教育站浏览器截图缺失（本机不解析 `edu.example.test`） |
| 001-F | PASS（本地 API） | 草稿不公开、发布、回滚；`tests/test_rbac.py`、`tests/test_session_org.py` |
| 001-G | FAIL | 桌面导航/咨询/sitemap 已测；移动端截图未形成可靠窄屏证据 |
| 001-H | PASS（本地 RP） | alice 只看到 AICourse；deeptutor launch 403 |
| 001-I | PASS（本地） | 编辑员不能发布；学员访问 `/admin` 403 |
| 001-J | PASS（本地 queued） | 同意/限流/净化/幂等已测；转交保持 queued，未写入真实 AICourse 招生记录 |
| 001-K | BLOCKED | 无 AICourse/DeepTutor staging 授权与真实账号 |
| 001-L | NOT STARTED | 其余产品仅登记为 pending |
| 001-M | NOT STARTED | MindOS 任务委派未做 |
| 001-N | FAIL | 无 CI、依赖扫描、备份恢复、性能演练 |
| 001-O | FAIL | 本报告已写；无 commit |

## 门禁

| Gate | 结果 | 说明 |
|---|---|---|
| G0 | PASS | 盘点完成 |
| G1 | 本地有条件通过 / 生产未通过 | 本地两个测试 RP + PKCE 成立。不是生产 SSO。平台 registry 未接入。 |
| G2 | FAIL | 多站点 HTTP 可用，但 E2E-09/13 未满足全部证据 |
| G3 | BLOCKED | 真实 AICourse / DeepTutor 未接入。本地 `/rp/aicourse` 只是测试 RP |
| G4 | FAIL | 无 staging、扫描、回滚演练、commit |

阻塞负责人：平台 registry/CI pin（platform owner）；staging IdP/DNS/证书（deploy owner）；AICourse/DeepTutor 接入（各产品 owner）。

## 测试命令

```text
python -m pytest -q
# 18 passed
```

日志：`evidence/pytest.log`

浏览器（本地真实进程，非 mock）：

- 打开 `http://127.0.0.1:8080/` 集团站
- 咨询表单返回 lead `b5b26844-db69-44d5-8426-06cf0ffa312b`，状态 `queued`
- alice 登录后进入工作台，仅显示 AICourse
- 打开本地 RP 后 `sub=user-alice`，未再次输入密码
- 退出后首页恢复“登录”
- editor 可进后台；alice 访问 `/admin` 返回 forbidden

截图：`evidence/corporate-home.png`、`evidence/workspace-alice.png`、`evidence/admin-editor.png`

HTTP Host 对照：

- `evidence/corporate.html` vs `evidence/education.html`
- unknown host 404：`evidence/unknown-host.json`
- 未信任 `X-Forwarded-Host`：`evidence/forged-host.json`

## 身份

- Authority：本地 `http://127.0.0.1:8100` Auth 进程
- Discovery：`evidence/oidc-discovery.json`
- tenant 映射：identity `users.tenant_id`，会话服务端校验
- 旧账号：未迁移
- 退出：Portal 本地 session 撤销 + IdP `/oauth/logout`。真实产品全局退出未验证

## 产品接入矩阵

| 产品 | 状态 |
|---|---|
| 本地 rp-alpha / rp-beta / aicourse-local / deeptutor-local | 真实本地 OIDC RP |
| AICourse 生产/staging | 未接入 |
| DeepTutor 生产/staging | 未接入 |
| RI / Assessment / Career / AITalent / MindOS | 未接入 |

## 部署与回滚

仅本地双进程。无 staging。内容回滚 API 已测。见 `docs/RUNBOOK.md`。

## 风险与后续

1. 提交并推送 `ai-portal` 后，再由平台 owner 登记 registry 与 CI pin。
2. 配置 `edu.example.test` 等本地/测试 DNS，补两站浏览器截图。
3. 补限流、移动端、CSRF、依赖扫描。
4. 接通 AICourse lead API 与真实产品 OIDC 客户端。
5. 生产 IdP、JWKS 轮换、备份与回滚演练。

未执行的测试没有标 PASS。本地 RP 与 queued 转交已按模拟/本地证据区分，不称为生产接入完成。
