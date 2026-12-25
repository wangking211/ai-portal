# AP-PORTAL-003A-R2 执行报告

- 执行日期：2026-12-25
- 环境：local / test。无 staging / prod。
- 基线 HEAD：`6225e623c88b619d8b0d59e72631abf2359d560c`（`main`）。本轮改动仍未提交、未推送。
- PR / 本轮 GitHub CI URL：无。未提交代码不能写成 CI PASS。
- 历史 CI：`6225e62` 的既有 Actions 只证明该已提交 SHA，不覆盖本工作区。
- 本地 Python：`python -m pytest -q` → **57 passed**。原 39 项及后续既有测试均保留，未删未跳过。
- 前端：`npm run lint`、`npm run typecheck` 通过。生产构建 BUILD_ID `xhA9lMMR0-qr8z29kfeB2`。
- 锁文件 hash（本机文件，不是 CI 制品）：
  - `requirements.lock` sha256 `dd44c58467bea601d86b905e79d57dc319af803d4be58611bdef949aad7862a8`
  - `frontend/package-lock.json` sha256 `32d4cd072466dcff11f2721bfeb591264a014f3a308e080bc1779833559f3389`
- 本轮未重跑 wheel smoke。
- Browser：`python scripts/run_e2e.py`。`--self-check-fail` 非零退出；随后 production `next start` 场景全部 PASS，进程退出 0。
- 身份 authority：仍是本仓 Authlib 本地 IdP，仅 development/test fixture。course/tutor 独立 origin RP 不是 AICourse / DeepTutor。
- 历史报告保留：`docs/REPORT.md`（001）、`docs/REPORT-003.md`（003）。旧矩阵 `tests/acceptance.csv`、`tests/acceptance-002.csv`、`tests/acceptance-003.csv` 未改写。

## 门禁

| Gate | 结果 | 说明 |
|---|---|---|
| G0 | NOT RUN | 本地 pytest / lint / typecheck / production build / 浏览器脚本已跑。本工作区没有对应 GitHub CI、wheel smoke 与 CI 制品。 |
| G1 | NOT RUN | 本地 SSO、cookie、退出计时、JWKS 旧 token、目录负向已有证据。双浏览器旧 sid、RP TTL 双浏览器、JWKS 重启/并发、代理超时与 HEAD/204/304 仍未按必选证据跑完。 |
| G2 | NOT RUN | 双站桌面/移动、CMS 预览/退回/CAS/发布/回滚、留资撤回、第三站已有本地浏览器证据。真正多语言编辑和跨站 SEO/缓存隔离本轮未闭环。 |
| G3a | BLOCKED | 无平台 registry pin / 003B-R1 真实发布快照。 |
| G3b | BLOCKED | 无 AICourse / DeepTutor staging 授权与真实回执。 |
| G4 | BLOCKED | 无 staging TLS、备份恢复、扫描与压测。 |
| G5 | BLOCKED | 无 MindOS 外部合同与授权。 |

结论：**LOCAL NO_GO / STAGING NO_GO / PRODUCTION NO_GO**。本地 fixture、Host 映射浏览器和 mock/TestClient 只属于本地测试层，不能申请 staging。

## F01–F15

| ID | 处理 | 实际证据 | 剩余风险 |
|---|---|---|---|
| F01 | E2E 任一 FAIL 非零退出；补 CMS/退出/admin cookie | 本地 `scripts/e2e_003.mjs` 全 PASS；故意失败 case 非零 | GitHub browser job 未观察 |
| F02 | `run_e2e.py` 生产启动、readiness 轮询、finally 清理 | 本地 BUILD_ID `xhA9lMMR0-qr8z29kfeB2` | CI 未跑；本机 Chromium 需 `--proxy-server=direct://` |
| F03 | session 绑定 surface/host/sid/client；未绑定会话撤销 | pytest `test_unbound_session_is_revoked`、`test_workspace_session_cannot_cross_admin_host`、浏览器 cookie | 双浏览器重新登录未跑 |
| F04 | 目录 schema、issuer:sub 缓存、失败关闭 | pytest 目录失联与非法结构 | 目录恢复后的浏览器路径未单列 |
| F05 | RP state 绑定浏览器/TTL；非 dev 拒绝启动 | pytest 外浏览器与回放 400；独立 RP 禁用启动 | TTL 过期与双浏览器未跑 |
| F06 | UUID kid、retired_kids、原子写 | pytest kid 不复用；live 轮换后旧 token 仍可验 | 重启与并发轮换未跑 |
| F07 | 轮换需 jwks-admin token；logout scope=account | pytest 目录 token 不能轮换；浏览器全局退出 1735ms | 生产 IdP / back-channel 未接入 |
| F08 | 代理流式上限、allowlist、Origin 转发 | 浏览器超限 413；cookie 元数据 | 超时、HEAD/204/304 未测 |
| F09 | envelope `portal-registry-v1`；无 pin 的自摘要不可信 | pytest 篡改/pending 拒绝 | 外部 pin 仍 BLOCKED |
| F10 | draft `editVersion` CAS | 浏览器第二写 409，首写保留 | 发布指针浏览器负向未单独点选 |
| F11 | locale 读写；无 draft 时按已发布初始化 | pytest locale；CMS 编辑器可再编 | 浏览器未做 en-US 多语言发布对照 |
| F12 | 预览 HTML `no-store` / `noindex`；匿名跳登录 | 浏览器 preview 头与匿名 `/login` | 无 TLS Secure cookie 证据 |
| F13 | noticeVersion、receipt、撤回后重试不复活 | 浏览器 queued→withdrawn；pytest 重试保持 withdrawn | CRM 未接入，保持 queued |
| F14 | 服务端角色与跨租户拒绝 | pytest 跨租户 403；学员 admin 无权 | 同租户多 site 授权映射未完整验收 |
| F15 | 未做真实产品联调 | 无 | 保持 BLOCKED |

## 本地浏览器结果

BUILD_ID `xhA9lMMR0-qr8z29kfeB2`，Chromium host-resolver `MAP *.portal.test 127.0.0.1`，未改系统 hosts。证据在本地 `evidence/003-e2e-results.json` 与截图，不入库。

| 场景 | 结果 |
|---|---|
| dual-site | PASS。desktop/mobile scrollWidth 1440/390；教育首页含大中专；CTA 可见 |
| cross-origin-sso | PASS。course 一次密码后 tutor 无密码框，双方 `user-alice` |
| workspace-admin-cookie | PASS。`portal_workspace_session` / `portal_admin_session`，HttpOnly，host-only；学员 admin 无权 |
| account-logout | PASS。logoutMs=1735；course/tutor 首页回到未登录 |
| cms-review-preview-cas | PASS。保存、预览 no-store/noindex、匿名登录跳转、退回、双浏览器 409、发布后首页标题变更、回滚到版本 1 后恢复原标题 |
| lead-withdraw | PASS。告知版本提交后 queued，撤回成功。证据中的 receipt 已脱敏 |
| proxy-body-limit | PASS。413 |
| third-site | PASS。仅配置新增 `talent.portal.test`，同 BUILD_ID |

HTTP fixture cookie `Secure=false`，这是本地 HTTP 证据，不是 TLS 证据。

## 原 003 矩阵当前对照

`tests/acceptance-003.csv` 仍保留 003 落笔时的历史状态。按本轮本地证据对照，不把未跑项改成 PASS：

| 旧项 | 本轮本地对照 | 说明 |
|---|---|---|
| 003-01 | PASS | HEAD `6225e62` 与旧矩阵已核对 |
| 003-02 | NOT RUN | 本工作区无新 CI / wheel |
| 003-03 | NOT RUN | 本地浏览器脚本通过，GitHub browser CI 未跑 |
| 003-04 | PASS | 本地独立 RP 一次登录 |
| 003-05 | PASS | host-only cookie |
| 003-06 | PASS | 既有 OIDC 负向测试仍在 57 项中 |
| 003-07 | PASS | 本地退出计时；生产 IdP 除外 |
| 003-08 | PASS | live 旧 token 轮换窗口 |
| 003-09 | PASS | 目录失联 fail closed |
| 003-10 | PASS | Host/CSRF 负向 |
| 003-11 | NOT RUN | 413 与 cookie 已测，超时未测 |
| 003-12 | PASS | staging/fixture 启动约束 |
| 003-13 | PASS | 身份与 Portal 目录分离测试 |
| 003-14 | PASS | 第三站 |
| 003-15 | NOT RUN | 多语言浏览器对照未做 |
| 003-16 | PASS | 预览浏览器 |
| 003-17 | PASS | 退回/发布/回滚 |
| 003-18 | PASS | 双浏览器 CAS |
| 003-19 | PASS | 双站桌面移动 |
| 003-20 | NOT RUN | SEO/缓存本轮未重跑 |
| 003-21 | PASS | 留资撤回 |
| 003-22 至 003-34 | BLOCKED | 外部平台、真产品、staging、MindOS |

## R2 矩阵

见 `tests/acceptance-003a-r2.csv`。PASS 只写本轮实际跑过的项。NOT RUN 不是失败隐瞒，也不是通过。

## 其他记录

- 退出 SLA：本地 fixture 实测 1735ms，低于代码中的 60s 建议值。该 SLA 未经安全/业务 owner 批准，不能写成生产承诺。
- JWKS：live 测试记录旧 kid 在重叠窗口可验、新登录 kid 变为 active kid。日志不含私钥或完整 token。
- CMS：本地 DB 迁移测试覆盖 `edit_version` / session 绑定列 / lead 告知列，并用文件快照恢复。这不是 staging 备份演练。
- 真实平台快照与 AC/DT/CRM 回执：未接入，BLOCKED。
- 测试隔离：pytest fixture 现在固定 `AI_PORTAL_IDENTITY_DATA`，避免继承外部环境变量。
- `frontend/AGENTS.md` 是 Next 生成文件，不属于本包交付。

## 下一步

1. 用户确认后再提交/推送，观察该 SHA 的 python / frontend / browser CI。
2. 补跑仍为 NOT RUN 的 P0：双浏览器旧 sid、RP TTL、JWKS 重启并发、代理超时与空响应、多语言与 SEO。
3. G3a/G3b/G4/G5 继续等待 owner 授权。在此之前保持 STAGING NO_GO / PRODUCTION NO_GO。
