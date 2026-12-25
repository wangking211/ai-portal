# AP-PORTAL-003 执行报告

- 执行日期：2026-12-24
- 环境：local / test。无 staging / prod。
- Portal base：`025a7d0eda7b9bfb5686927b191a5910bb2bc85b`
- Portal head：分支 `ap-portal-003a`。本报告随该分支提交；提交哈希以 Git 为准。推送后的 003 CI 与 PR 另记。
- ai-platform：`5e63d5392c0d24d262fd6272c80bf485eed53b25`，`platform/product-registry/registry.json` 仍未登记 ai-portal。
- AICourse：`fbc0d6225a838c138a63d9ad9facaa34782164fa`
- DeepTutor：`c8861d3a2b26d95d25456e6a04487d5f66511a48`
- 上一轮 GitHub CI：[Actions 51598887884](https://github.com/wangking211/ai-portal/actions/runs/51598887884) 对应 `025a7d0`。003 分支推送后的 CI 在本报告落笔时尚未观察。
- 本地测试：`python -m pytest -q` → 39 passed。隔离 venv 安装 wheel 后可定位包内 `migrations` 与 `fixtures`。日志未在本轮重新落盘为 CI 制品。
- Next production BUILD_ID：`LBrljaKpcREnF3qXmbYTq`
- 身份 authority：仍是本仓 Authlib 本地 IdP，仅 development/test fixture。生产需成熟 OIDC Provider。

## 门禁

| Gate | 结果 | 说明 |
|---|---|---|
| G0 | FAIL | HEAD 与旧矩阵已核对，本地 pytest/typecheck/build/wheel smoke 已跑。003 分支 CI 与浏览器 CI 在本报告落笔时仍未观察到通过。 |
| G1 | FAIL | 本地独立 origin 一次登录、host-only cookie 已做。全局退出 SLA、JWKS 旧 token 实登窗口、反向代理多 Set-Cookie 未完成。 |
| G2 | FAIL | 同构建双站桌面/移动与 CMS 多块发布已做。预览浏览器、退回、并发冲突 UI、同意撤回未闭环。 |
| G3a | BLOCKED | 平台 registry pin 无 owner PR。本地 digest 负向测试已跑，不能代替平台发布快照。 |
| G3b | BLOCKED | 无 AICourse / DeepTutor staging 授权与真实账号。 |
| G4 | BLOCKED | 无 staging TLS、备份恢复、扫描与压测。 |
| G5 | BLOCKED | 无 MindOS 外部合同与授权。 |

结论：**LOCAL GO（继续开发） / STAGING NO_GO / PRODUCTION NO_GO**。本地 RP、fixture、Host 映射浏览器只属于本地测试层。

## 本轮已做

- 每 RP 独立 client secret 文件；目录 token 与 Next 代理 token 分离。
- staging 启动不再要求无用 demo 密码；身份目录与 Portal 目录必须分离。
- JWKS 轮换保留旧钥重叠窗口，过期后剔除。
- 独立 origin 测试 RP：`course.portal.test:8201`、`tutor.portal.test:8202`。不是生产 AICourse / DeepTutor。
- workspace / admin 使用不同 host-only cookie：`portal_workspace_session`、`portal_admin_session`。
- CMS 加载现有多块，提交审核后才能发布；本地浏览器由 editor 提交、reviewer 发布 revision 2，首页仍保留 hero / product_matrix / cta。
- 注册表快照必须 digest + source，不再把未验证 JSON 标成 signed-snapshot。
- Playwright Chromium host-resolver 映射 `*.portal.test`，未改开发机全局 hosts。本机系统代理会导致 Chrome 502，E2E 启动参数关闭代理。Auth issuer 在本地进程间仍是 `http://127.0.0.1:8100`，因为未改 hosts，Python RP 无法解析 `auth.portal.test`。

## 浏览器证据

生产构建 `LBrljaKpcREnF3qXmbYTq`，Chrome，未改 hosts：

- `http://www.portal.test:3010/` 1440 与 390，`scrollWidth` 分别为 1440 / 390
- `http://edu.portal.test:3010/` 教育站四类方案可见
- course RP 登录一次后，tutor RP 无密码框，双方 `/api/me` 均为 `user-alice`
- `app.portal.test` cookie `portal_workspace_session`；`admin.portal.test` cookie `portal_admin_session`；互不泄漏
- CMS：editor 保存/提交，reviewer 发布；公开 API revision 2，三块仍在

截图在本地 `evidence/003-*.png`，按仓库规则不入库。

## 旧验收

001 / 002 矩阵仍保留在 `tests/acceptance.csv` 与 `tests/acceptance-002.csv`。002 的 CI 项在 `025a7d0` 已有 Actions 成功证据，但不能把那次 green 写成 003 通过。

## 阻断

| 项 | 状态 | 负责人 |
|---|---|---|
| 003 PR / 新 CI | NOT RUN | portal owner |
| 浏览器 CI | NOT RUN | portal owner |
| 退出 SLA 计时、JWKS 旧 token 实登、代理多 cookie | FAIL / NOT RUN | portal owner |
| CMS 预览/退回/冲突/撤回浏览器闭环 | FAIL | portal owner |
| 平台 registry pin | BLOCKED | platform owner |
| AICourse / DeepTutor 真 SSO 与咨询回执 | BLOCKED | 各产品 owner |
| staging / MindOS | BLOCKED | deploy / MindOS owner |

未完成项没有用预期结果填 PASS。
