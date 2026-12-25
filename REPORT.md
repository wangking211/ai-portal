# AP-PORTAL-003B-00R1 执行回执

- 执行日期：2026-12-25
- repo / base SHA / new SHA / branch：`wangking211/ai-portal` / `5c382cfb75785e8f608b40a46ac094dae9c4aba2` / 尚未提交 / `fix/portal-003b-00r1`
- 环境：local Windows 隔离 HTTP/HTTPS。无新 SHA GitHub CI。未把本地结果写成 CI PASS。
- 本包不提前发布 production，不绕过 TLS，不改公共 DNS，不使用真实学生数据。
- 历史报告保留：003B-00 全文见 `docs/REPORT-003B-00.md`。R3 见 `docs/REPORT-003A-R3.md`。`tests/acceptance-003b-00.csv` 与 `tests/acceptance-003a-r3.csv` 未改写。本轮矩阵见 `tests/acceptance-003b-00r1.csv`。
- 工作区同时出现未完成的 AP-PORTAL-004A 文件。那些改动不属于 00R1，本回执不把 004A 写成 00R1 交付或验收。

## 工程差异、补丁适配、字体

- 基线 `5c382cf` 上 `git apply --check` 通过后应用 `patches/0001-offline-build-tls-evidence.patch`。
- 00R1 适配点：
  - 去掉 `next/font/google`，改用 CSS 系统字体栈。原 `Source Sans 3` / `Libre Baskerville` 若本机已安装仍会被优先采用；未引入未核验 WOFF2。
  - TLS runner 在安装浏览器信任前探测未知 CA，错误必须匹配 `ERR_CERT_AUTHORITY_INVALID`。探测环境去掉 CA/SPKI 变量。
  - Windows 正向浏览器继续使用测试 CA/leaf SPKI pin；Linux CI 才走 NSS。本机未改用户信任库。
  - 扫描门禁要求 10 个唯一 TLS 场景，以及 10 次撤权重复 + oldSid + freeze + entitlement 共 13 个样本均 `<=60000ms`。
  - CI 新增必需 `staging` job。staging 首页 404 只表示门禁打开，`contentAvailable=false`，不写成已发布内容。
  - 视觉核对发现 admin 编辑页 390px 被 select/fieldset 撑出横向滚动，补了 `max-width: 100%` / `min-width: 0` 约束。1440 布局保持原结构。
- `frontend/AGENTS.md` 是 Next 生成文件，不纳入交付。
- 锁文件 hash 未变：
  - `requirements.lock` sha256 `dd44c58467bea601d86b905e79d57dc319af803d4be58611bdef949aad7862a8`
  - `frontend/package-lock.json` sha256 `32d4cd072466dcff11f2721bfeb591264a014f3a308e080bc1779833559f3389`

## 基线 CI（只证明 5c382cf，不含本轮代码）

- [Actions 51778476015](https://github.com/wangking211/ai-portal/actions/runs/51778476015)
  - python `160072089324` success
  - frontend `160072089081` success
  - browser `160072576627` success
  - tls `160072576568` failure：`next/font/google` 拉取失败，TLS E2E 未启动
- browser artifact `portal-browser-e2e` digest `sha256:dc6062f90e756e7cd2061aec14041e5dee044b4ec70c3cb229b0a8e1f431ace7`
- TLS 失败后仅上传 `portal-tls-scan-summary` digest `sha256:8a908b1b1f8f8d9a68319eb580a1785595185eb0716c8633407134dc56e59c93`

## 本地测试数量

隔离 00R1 工作区（004A 写入前）：

- `python tests/test_tls_evidence_gate.py`：10 passed。合成证据，不是浏览器实测。
- `python -m pytest -q`：**90 passed**，100 warnings，348.79s。原 80 项保留，新增 10 项合成门禁。
- `frontend`：`npm run lint`、`npm run typecheck` 通过。
- 阻断代理后的 `npm run build` 成功。当时 BUILD_ID `cOaQHVDiDfKCfnBjh5Y07`。产物中无 `fonts.googleapis.com` / `fonts.gstatic.com`。
- wheel：`python -m build` 成功。独立 venv 安装后可读 `001`–`004` migrations 与 fixtures。这是本地证据，不是新 SHA CI wheel smoke。
- HTTP Browser：`python scripts/run_e2e.py`。故意失败退出码 1；15 场景全部 PASS；`scan_evidence.py` 通过。BUILD_ID `aFLR_HPBos4FpR2sAYhcU`。`relogin-old-sid revokeMs=44621`。
- 视觉：本地 Playwright Chromium + `MAP *.portal.test 127.0.0.1`。首页、教育站、工作台、admin 列表/编辑、咨询表单在 1440/390 检查标题换行、导航、按钮、输入框。系统字体栈生效。Cursor 浏览器无法解析 `*.portal.test`，该空白页不是产品回归证据。
- 隔离 HTTPS：见下节。
- 本地 staging profile：无 token `401`；带 token 后 robots `Disallow: /` 且 `X-Robots-Tag: noindex, nofollow`；允许后首页 `404`，`contentAvailable=false`。结束后 8080/3010 释放。这不是已批准 staging 部署。

004A 文件写入后的当前混合工作区另跑了 `pytest` 90 passed / lint / typecheck，以及一次 HTTP 15 与 staging。随后工作区又新增 `tests/test_004a.py`，收集数变为 96。这些后续结果不能替代隔离 00R1 证据，也不能写成 004A 验收。

## TLS 拒绝、信任路径、撤权

- 命令：`python scripts/e2e_tls/run.py`
- BUILD_ID `2ZpzmLRp7rL2rPy_UoJdN`
- issuer `https://auth.portal.test`
- TLS 443 / HTTP 80，HTTP 308 到 HTTPS，响应体不泄漏站点 JSON
- TLS `TLSv1.3` / `TLS_AES_256_GCM_SHA384`
- CA SHA-256 `4cb58054c8f707740a1fb87fe8c7511288d0c4e7cf588b1b0a70edbcda0c5a63`
- leaf SHA-256 `8022dfb5a5c668ab0efd3aaef08ff4806170b93ab51e14de365cf3f5acccc472`
- `ignoreHTTPSErrors=false`，`verifyDisabled=false`，默认信任库拒绝测试证书
- 未带 SPKI 的 Chromium 探测：`ERR_CERT_AUTHORITY_INVALID`
- Windows 正向路径：`browserTrust=spki-pin`，`windowsUserRoot=not-used`，`linuxNss=skipped`
- Linux NSS 正向访问：**NOT RUN**
- 10 个 TLS 场景唯一且全部 PASS；`scan_evidence.py --tls` 通过
- cookie：`portal_workspace_session` / `portal_admin_session` 均为 host-only、HttpOnly、Secure
- 撤权 13 样本：
  - 10 次重复 firstRejectMs：44642, 44323, 44519, 44655, 44388, 44653, 44341, 44526, 44397, 44417
  - oldSid firstRejectMs=44320，lastAcceptMs=43954
  - freeze firstRejectMs=44451，lastAcceptMs=44120
  - entitlement firstRejectMs=44012，lastAcceptMs=43709
  - maxRejectMs=44655，targetMs=60000
  - directory cache TTL 45s
  - 建议 SLA 60s 已作为工程门禁；**owner SLA 未批准**，状态保持 PARTIAL
- 结束后 443/80/8100/8080/3010/8201/8202 释放
- 身份 authority 仍是本仓 Authlib 本地 IdP，仅 development/test fixture。`course.portal.test` / `tutor.portal.test` 是独立 origin 测试 RP，不是 AICourse / DeepTutor。

## CI / artifact

- 新 SHA 的 python / frontend / browser / tls / staging CI：**NOT RUN**
- 无新 run/job ID，无新 artifact digest
- 本地 `evidence/scan-summary.json` 在 HTTP 与 TLS 扫描后均为 `ok: true`。扫描失败只应上传安全 summary；本轮本地扫描未失败。

## Registry / identity / 真实 RP

- canonical registry 仍为 `ai-platform/platform/product-registry/registry.json`，10 项，缺 `ai-portal` 与 `ai-course`。本地 checkout `ai-platform` HEAD `5e63d5392c0d24d262fd6272c80bf485eed53b25`。
- 未生成 portal/course manifest，未发布可信 envelope，未做独立 pin。
- 生产 identity owner ADR 与真实目录撤权契约未批准。现有 `docs/ADR-001-identity-authority.md` 仍是本地 Auth 进程方案，不是已批准生产 IdP。
- AICourse / DeepTutor 真实独立 RP、真实课程 ID、CRM durable receipt：**BLOCKED**
- 已批准 staging 域名、隔离 DB、备份恢复、回滚、压测：**BLOCKED**

## ACCEPTANCE 新状态

| ID | 状态 | 环境 |
|---|---|---|
| R1-01 | PASS_LOCAL | 本地无外网字体构建 + 00R1 视觉核对。新 SHA CI 未跑。 |
| R1-02 | PASS | 对 `5c382cf` 的 apply check。 |
| R1-03 | PASS_SYNTHETIC | 10 个合成门禁测试。 |
| R1-04 | PARTIAL | 本地 pytest 90 + wheel smoke。新 SHA CI 未跑。 |
| R1-05 | PARTIAL | 本地 lint / typecheck / build。新 SHA CI 未跑。 |
| R1-06 | PARTIAL | 本地原 15 HTTP 场景。新 SHA CI 未跑。 |
| R1-07 | NOT_RUN | Linux runner 未跑。Windows 未知 CA 探测不能代替 Linux 负测试。 |
| R1-08 | NOT_RUN | Linux NSS 正向路径未跑。 |
| R1-09 | PARTIAL | 本地 Windows 10 TLS 场景 + 扫描。Linux/CI 未跑。 |
| R1-10 | PARTIAL | 13 样本均不超过 60000ms。owner SLA 未批准。 |
| R1-11 | PARTIAL | 本地 staging profile 通过且端口清理。CI staging job 已写入但未跑。 |
| R1-12 | NOT_RUN | 未提交、未推送，无同一新 SHA 全 CI。 |
| R1-13 至 R1-19 | BLOCKED | 缺平台/身份/产品/staging 授权与真实集成。 |

## 未完成、风险、回滚

- 未完成：提交/推送、新 SHA 全 CI、Linux NSS、owner SLA、P1/P2 真实接入。
- 风险：并发 004A 改动与 00R1 共处同一工作区。提交前必须拆开，避免把未完成官网改版写进 00R1。
- 风险：本地 `data/` 若停留在缺少 `reviewer` 列的旧库，admin revisions 会 500。隔离 E2E 使用临时库，不受影响。迁移应对旧库补列，本包未改 migration head 去吞 004A 的 `005_portal.sql`。
- 回滚：丢弃 00R1 未提交改动，回到 `5c382cf`。不要 reset 他人提交，也不要顺手清掉并发 004A 文件。
- 生产 `portal.mizhike.com` 既有部署不属于本包，本回执不把它写成 00R1 production GO。

## 门禁

| Gate | 结果 | 说明 |
|---|---|---|
| G0 | PARTIAL | 本地 pytest / lint / typecheck / build / wheel / HTTP 15 / TLS / staging profile 已跑。无新 SHA CI。 |
| G1 | PARTIAL | 本地隔离 HTTPS、未知 CA 拒绝、cookie、origin、撤权计时已跑。Linux NSS 与 owner SLA 未完成。 |
| G2 | PARTIAL | HTTP 15 仍覆盖 CMS/SEO。新 SHA CI 未覆盖本工作区。 |
| G3a | BLOCKED | 无平台 registry pin / 真实发布快照。 |
| G3b | BLOCKED | 无 AICourse / DeepTutor 真实接入。 |
| G4 | BLOCKED | 无已批准 staging TLS、备份恢复、扫描与压测。 |
| G5 | BLOCKED | 无 MindOS 外部合同与授权。 |

结论：**LOCAL PARTIAL / STAGING NO_GO / PRODUCTION NO_GO**。
