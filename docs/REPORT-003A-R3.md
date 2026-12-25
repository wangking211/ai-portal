# AP-PORTAL-003A-R3 执行报告

- 执行日期：2026-12-25
- 环境：local / test。无 staging / prod。
- 工作区基线 HEAD：`a4e3892ac9e9acda1fb0c66157a1c4e368a2b729`（`main`，与 pack 一致）。本报告随 R3 改动一并提交。
- PR / 本轮 GitHub CI URL：以提交后该 SHA 的 Actions 为准。提交前的本地结果不能写成 CI PASS。
- 历史 CI（只证明已提交 SHA `a4e3892`，不覆盖本工作区）：[Actions 51724740333](https://github.com/wangking211/ai-portal/actions/runs/51724740333) success。python job `159899598963`，frontend job `159899599460`，browser job `159900009865`。artifact `portal-browser-e2e` id `17825116257`，424377 bytes，digest `sha256:fe7e29895eed1a4662db6ffebee2922dd4a90f69ccb6fc5c51be71b4064ab720`。该 CI 的 browser job 仍是 R2 的 8 个场景，不含本轮新增场景。
- 本地 Python：`python -m pytest -q` → **72 passed**，100 warnings，452.42s。原 57 项保留，未删未跳过；新增 15 项见 `tests/test_r3_closure.py`。
- 前端：`npm run lint`、`npm run typecheck` 通过。生产构建 BUILD_ID `cfGOV9F5JIor4jOC_f_Ob`。
- 锁文件 hash（本机文件）：
  - `requirements.lock` sha256 `dd44c58467bea601d86b905e79d57dc319af803d4be58611bdef949aad7862a8`
  - `frontend/package-lock.json` sha256 `32d4cd072466dcff11f2721bfeb591264a014f3a308e080bc1779833559f3389`
- 本地 wheel smoke：`python -m build` 成功；独立 venv 安装 `dist/ai_portal-0.1.0-py3-none-any.whl` 后，`ai_portal.__file__` 指向该 venv 的 `site-packages`，`resource_dir('migrations')` / `fixtures` 可读，且包含 `004_portal.sql`。这是本地 wheel 证据，不是 GitHub CI wheel smoke。
- Browser：`python scripts/run_e2e.py`。`--self-check-fail` 退出码 1；随后 production `next start` 的 8 个旧场景 + 7 个新场景全部 PASS，进程退出 0。`scripts/scan_evidence.py` 通过。失败路径也曾实测：上一轮 SEO/代理失败后端口 8100/8080/3010/8201/8202 均释放。
- 身份 authority：仍是本仓 Authlib 本地 IdP，仅 development/test fixture。`course.portal.test:8201` / `tutor.portal.test:8202` 是独立 origin 测试 RP，不是 AICourse / DeepTutor。
- 历史报告与矩阵保留：`docs/REPORT.md`、`docs/REPORT-003.md`、`tests/acceptance.csv`、`tests/acceptance-002.csv`、`tests/acceptance-003.csv`、`tests/acceptance-003a-r2.csv` 未改写成 R3 结果。R3 矩阵见 `tests/acceptance-003a-r3.csv`。

## 四仓 baseline / head

| Repo | Pack / 本轮核对 | 说明 |
|---|---|---|
| ai-portal | `a4e3892ac9e9acda1fb0c66157a1c4e368a2b729` | R3 提交前基线；本报告随 R3 改动一并提交 |
| ai-platform | `5e63d5392c0d24d262fd6272c80bf485eed53b25` | 本地 checkout HEAD，与 pack 一致 |
| ai-course | pack 基线 `1d964f2aeb2bca0ac1df8c29f0e22c9e27ad8997` | 本轮未能打开 `wangking211/ai-course` 的 GitHub 页面/API（404）。本地 `_github_ai_course` HEAD 为 `b433cc3`，不是 pack 基线，不能当作集成 SHA |
| deeptutor-platform | `c8861d3a2b26d95d25456e6a04487d5f66511a48` | 本地 checkout HEAD，与 pack 一致 |

AICourse pack 记录的 Actions `51717395343` failure 本轮未能重新打开。修复归属仍在 AICourse / Autel 仓，Portal 不代修、不把失败 SHA 当发布基线。

## 门禁

| Gate | 结果 | 说明 |
|---|---|---|
| G0 | PARTIAL | 本地 pytest / lint / typecheck / production build / wheel smoke / 浏览器自检 / 脱敏扫描 / 成功与失败进程清理已跑。本工作区没有对应 GitHub CI。历史 CI 只覆盖 `a4e3892`。 |
| G1 | PARTIAL | 本地 ACL、RP TTL、旧 sid 重登、JWKS 跨进程、代理 deadline/空响应、catalog fail-closed 已有本地证据。R3-16 的真实 HTTPS 隔离入口未跑。 |
| G2 | PARTIAL | 本地中英文审核发布回滚、跨站 SEO、第三站品牌断言已跑。最新 GitHub CI 尚未覆盖本工作区。 |
| G3a | BLOCKED | 无平台 registry pin / 003B-R1 真实发布快照。 |
| G3b | BLOCKED | 无 AICourse / DeepTutor staging 授权与真实回执。AC 失败 CI 仍待该仓 owner。 |
| G4 | BLOCKED | 无 staging TLS、备份恢复、扫描与压测。 |
| G5 | BLOCKED | 无 MindOS 外部合同与授权。 |

结论：**LOCAL PARTIAL / STAGING NO_GO / PRODUCTION NO_GO**。本地 fixture、Host 映射浏览器和 TestClient 只属于本地测试层。G0/G1/G2 在本工作区 CI 通过前，不能申请 staging。

## R2 39 项：原值 → 新值

`tests/acceptance-003a-r2.csv` 仍保留 R2 落笔时的 23 PASS / 11 NOT RUN / 5 BLOCKED。下表是本轮本地对照，不把未提交代码写成 CI PASS。

| ID | 原值 | 新值 | 证据 |
|---|---|---|---|
| R2-01 | PASS | PASS | HEAD `a4e3892` 与历史矩阵已核对 |
| R2-02 | NOT RUN | PARTIAL | `a4e3892` CI 与本地 lock hash / wheel smoke 已有；本工作区无新 CI |
| R2-03 | NOT RUN | PARTIAL | `a4e3892` browser CI 与本地 `--self-check-fail` 非零；本轮新增场景未进 CI |
| R2-04 | NOT RUN | PASS | 本地 production BUILD_ID `cfGOV9F5JIor4jOC_f_Ob`；readiness 校验 status+body；成功/失败后端口释放 |
| R2-05 | PASS | PASS | 本地独立 RP 一次登录，course/tutor `user-alice` |
| R2-06 | PASS | PASS | host-only workspace/admin cookie |
| R2-07 | NOT RUN | PASS | 双浏览器 stolen/replay 400；TTL `login?hold=1` 后 callback `state expired`，elapsedMs=12640 |
| R2-08 | PASS | PASS | 本地退出 logoutMs=1143 |
| R2-09 | NOT RUN | PASS | 双 context 退出后 `/api/me` 401，revokeMs=62178；重登后旧 cookie 仍拒绝 |
| R2-10 | PASS | PASS | 既有目录负向测试仍在 72 项中 |
| R2-11 | NOT RUN | PASS | editor 看不到 lab；labeditor 看不到 corporate；跨 site draft/submit/reject/publish/rollback/preview 403 |
| R2-12 | PASS | PASS | 独立 secret 与轮换权限测试仍在 |
| R2-13 | PASS | PASS | live 旧 token 轮换窗口仍在 |
| R2-14 | NOT RUN | PASS | 两子进程并发 rotate；kid 不复用；重启后 public JWKS 可读 |
| R2-15 | PASS | PASS | Host/CSRF 负向仍在 |
| R2-16 | PASS | PASS | cookie 元数据无 token 值 |
| R2-17 | NOT RUN | PASS | 慢入站 504 / 8019–8096ms；stall 上游 504 / 8016–8094ms；413 仍在 |
| R2-18 | NOT RUN | PARTIAL | HEAD/204/304 空 body 已测。完整 HTTPS origin 只有 TestClient scheme 负向与 dev 端口不叠加；无真实 TLS 隔离入口 |
| R2-19 | PASS | PASS | fixture 非 dev 禁止启动仍在 |
| R2-20 | PASS | PASS | 身份与 Portal 目录分离测试仍在 |
| R2-21 | PASS | PASS | 畸形 JSON fail-closed；ready 仍 200 且无 launchUrl |
| R2-22 | PASS | PASS | pending / 未知 origin 禁止 launch 仍在 |
| R2-23 | PASS | PASS | 第三站 h1/brand/title=`知习行人才`，同 BUILD_ID |
| R2-24 | NOT RUN | PASS | en 退回→发布→再发布→回滚到版本 1；zh 标题保持原文；fr-FR 400 |
| R2-25 | PASS | PASS | 预览 no-store/noindex，匿名跳登录 |
| R2-26 | PASS | PASS | 审核退回再发布及回滚 |
| R2-27 | PASS | PASS | 双浏览器 CAS 409 |
| R2-28 | PASS | PASS | 发布回滚 CAS |
| R2-29 | PASS | PASS | 已发布无 draft 后再编辑 |
| R2-30 | PASS | PASS | 双站桌面/移动，教育首页含大中专 |
| R2-31 | NOT RUN | PASS | www/edu sitemap 互斥；canonical `http://www.portal.test/`；未知 host 404；lab 公开页独立 |
| R2-32 | PASS | PASS | 告知版本与撤回 |
| R2-33 | PASS | PASS | 撤回后重试不复活 |
| R2-34 | PASS | PASS | 教育及大中专内容 |
| R2-35 | BLOCKED | BLOCKED | 平台 registry pin |
| R2-36 | BLOCKED | BLOCKED | 真实平台发布快照 |
| R2-37 | BLOCKED | BLOCKED | 真实 AC/DT |
| R2-38 | BLOCKED | BLOCKED | staging |
| R2-39 | BLOCKED | BLOCKED | MindOS |

## R3 26 项

见 `tests/acceptance-003a-r3.csv`。PASS 只写本轮实际跑过的本地项。PARTIAL / BLOCKED 不是通过。

| ID | 状态 | 证据摘要 |
|---|---|---|
| R3-01 | PARTIAL | 本地 72 tests、lock hash、wheel smoke。本工作区无新 CI。warning 为 Starlette/httpx TestClient cookie deprecation 与 python_multipart rename，不是业务失败。 |
| R3-02 | PARTIAL | 本地故意失败退出码 1，随后正常场景 PASS。`a4e3892` CI 存在，但不含本轮代码。 |
| R3-03 | PASS | readiness 要求 `/health` body 含 auth、`/ready` 含 `"status": "ready"`。Auth 先就绪再启 Portal。Windows `taskkill /F /T`。成功与失败路径端口均释放。 |
| R3-04 | PASS | access log 去掉 query。证据扫描禁止 state/nonce/code/token/receipt/演示密码。OAuth 只记 origin/path。CI artifact `if-no-files-found: error` 已改，但本工作区 CI 未跑。 |
| R3-05 | PASS | stolenStatus=400；replayStatus=400 |
| R3-06 | PASS | 测试 TTL=12s；callback body `{"detail":"state expired"}`；未登录 |
| R3-07 | PASS | 旧 API 401；旧页面回登录。目录 GET cache 上限 60s，本轮实测 62178ms |
| R3-08 | PASS | 浏览器 editor 无权访问 lab；labeditor 列表无 corporate |
| R3-09 | PASS | TestClient 跨 site draft/submit/reject/publish/rollback/preview 403 |
| R3-10 | PASS | 跨 site lead handoff/list 403；tenant_admin 默认 org 看不到 lab audit；角色撤销后 403 |
| R3-11 | PASS | 两进程并发 rotate，kid 唯一，epoch 递增 |
| R3-12 | PASS | 重启后 public JWKS 与 active kid 可读；live 旧 token 窗口测试仍在 |
| R3-13 | PASS | 浏览器慢 POST body → 504 |
| R3-14 | PASS | `/api/test/stall` 经代理 → 504。413 超限仍在 |
| R3-15 | PASS | HEAD 200 空 body；204/304 空 body |
| R3-16 | PARTIAL | CSRF 比较完整 scheme+host+port；dev login 不叠加 `:3010:3010`。未做真实 HTTPS 隔离入口 |
| R3-17 | PASS | `{not-json` snapshot → `unverified-fail-closed`，无 launchUrl |
| R3-18 | PASS | 英中独立 pointer；en rollback 不影响 zh |
| R3-19 | PASS | sitemap/robots/canonical/hreflang/未知 host |
| R3-20 | PASS | 第三站准确品牌标题，同 BUILD_ID |
| R3-21 | PARTIAL | 本地 72 项 + 15 个浏览器场景。最新 CI 未跑 |
| R3-22 | BLOCKED | 平台 pin |
| R3-23 | BLOCKED | AC CI 恢复与接口复核属 AC owner；本轮未能重开其 GitHub run |
| R3-24 | BLOCKED | 真实 AC/DT SSO |
| R3-25 | BLOCKED | staging |
| R3-26 | BLOCKED | MindOS |

## 测试与浏览器

原 57 项全部保留。新增：

- `test_same_tenant_other_org_site_denied`
- `test_unknown_site_org_is_denied`
- `test_tenant_admin_does_not_cross_org_by_default`
- `test_platform_admin_cross_org_is_audited`
- `test_cross_site_cms_actions_denied`
- `test_lead_and_audit_follow_site_scope`
- `test_role_revoke_blocks_admin_read`
- `test_malformed_catalog_fails_closed`
- `test_csrf_rejects_scheme_mismatch`
- `test_public_head_and_empty_test_endpoints`
- `test_dev_login_origin_keeps_frontend_port`
- `test_rp_state_ttl_expires`
- `test_jwks_multiprocess_rotate_does_not_lose_keys`
- `test_disabled_locale_rejected`
- `test_editor_can_save_with_cas_after_acl`

本地浏览器 BUILD_ID `cfGOV9F5JIor4jOC_f_Ob`，Chromium `161.0.8219.4`，host-resolver `MAP *.portal.test 127.0.0.1`。证据在本地 `evidence/`，不入库。

| 场景 | 结果 |
|---|---|
| dual-site | PASS。desktop/mobile scrollWidth 1440/390；教育首页含大中专 |
| cross-origin-sso | PASS。一次密码后双方 `user-alice` |
| workspace-admin-cookie | PASS。host-only HttpOnly；学员 admin 无权 |
| account-logout | PASS。logoutMs=1143 |
| cms-review-preview-cas | PASS。预览 no-store/noindex、匿名登录、CAS 冲突、发布与回滚 |
| lead-withdraw | PASS。queued 后撤回；receipt 已脱敏 |
| proxy-body-limit | PASS。413 |
| third-site | PASS。h1/brand/title=`知习行人才` |
| rp-state-cross-browser | PASS。400/400 |
| rp-state-ttl | PASS。12640ms 后 `state expired` |
| relogin-old-sid | PASS。revokeMs=62178 |
| same-tenant-site-acl | PASS |
| cms-locale-publish | PASS。en 独立发布/回滚，zh 不变 |
| seo-cache-isolation | PASS。www/edu sitemap 隔离，未知 host 404 |
| proxy-empty-and-deadline | PASS。HEAD/204/304 空 body；慢流与 stall 均为 504 |

HTTP fixture cookie `Secure=false`，这是本地 HTTP 证据，不是 TLS 证据。

## 同租户组织 / site 矩阵

策略：published 可匿名；编辑/审核/预览/审计/线索按 tenant + site + 当前 session organization + role。`platform_admin` 跨机构访问写 `platform_admin_site_access` 审计。`tenant_admin` 默认不跨机构。历史 site 若 `organization_id` 为空，拒绝访问，不猜默认 org。demo seed 显式映射 corporate=`org-a`、education=`org-b`、lab=`org-a-lab`。

| 角色 | 当前 org | corporate | lab |
|---|---|---|---|
| editor | org-a | 允许已授权路径 | 拒绝 |
| labeditor | org-a-lab | 拒绝 | 允许草稿 |
| reviewer | org-a | 允许审核 | 拒绝 |
| tenantadmin | 默认 org-a | 允许 | 拒绝 |
| platformadmin | org-a | 允许并审计 | 允许并审计 |
| operator | org-a | 本 org 线索 | lab 线索拒绝 |

迁移：`migrations/004_portal.sql` 增加 `sites.organization_id`；`_ensure_portal_columns` 对旧库补列。无 owner 审核的历史归属保持 NULL 并默认拒绝。

## 退出 / 重登 / TTL / JWKS

- 测试 RP TTL：环境变量 `AI_PORTAL_RP_STATE_TTL=12`。生产默认仍由 RP 代码 `_state_ttl()` 决定，不把测试 TTL 写成生产值。
- TTL 路径：`/login?hold=1` 等到 state 过期后再处理 callback，实测 12640ms，body `state expired`。
- 全局退出后 B 的 `/api/me` 在目录 cache 到期后 401。代码上限 60s，本轮 62178ms。该值未经安全/业务 owner 批准，不能写成生产 SLA。
- 重登产生新 session 后，旧 cookie 仍不能恢复 alice。
- JWKS：`filelock.py` 在 Windows 用 `msvcrt`，POSIX 用 `fcntl`。同一把锁覆盖 init / 读写 / prune / rotate，原子写 + fsync。`PortalAuthorizationServer.resolve_signing_key` 返回 active kid。

## 代理 / origin / catalog

- `readLimited` 对每次 `reader.read()` 与剩余 deadline 做 race，超时 cancel。
- 浏览器：慢入站 504，stall 上游 504，HEAD/204/304 无 body。
- CSRF 比较完整 origin。`https://testserver` 对 HTTP session 返回 403。
- 本地 login origin 保留 `admin.portal.test:3010`，不出现 `:3010:3010`。
- 真实 HTTPS / 去 dev 端口的隔离入口：**NOT RUN**。
- catalog `json.loads` 在 try 内；畸形 JSON fail-closed。staging/production 仍要求 `AI_PORTAL_REGISTRY_TRUSTED_DIGEST`。开发 test digest 不是平台真发布。

## CMS 语言与 SEO

- zh-CN / en-US 独立 published pointer。
- 英文：复制 zh → 提交 → 退回 → 再提交发布 → 改标题再发布 → 回滚到版本 1。公开英页回到第一版英文标题，中文首页仍是「把学习、人才和产品入口放在同一处」。
- 未启用 `fr-FR` 返回 400。
- sitemap/robots 为 Next route，`cache-control: no-store`。www 与 edu sitemap 不串站。未知 host 404。

## 日志 / 制品 / 进程清理

- Auth / Portal / RP access log 去掉 query。
- 证据扫描要求 results/cookies/meta，并检查 OAuth query、receipt、演示密码。
- 本轮最终扫描：`evidence scan passed`。
- 成功 E2E 与失败 E2E 之后，8100/8080/3010/8201/8202 均无 Listen。
- 一次 skip-build 重跑曾因 Auth/Portal 同时启动导致 Portal 读到空 directory token，`/ready` 持续 503。已改为先等 Auth `/health` 再启 Portal。该失败路径端口已释放。

## 003B-R1 准备（R3-07，未实施跨仓接入）

- 平台：仍无 canonical product-authority / 可信 envelope / pin。G3a BLOCKED。
- AICourse：pack 基线 `1d964f2` 的 Autel CI failure 仍待该仓修复。本轮不能打开其 GitHub run，也没有新的可发布 SHA。不回滚其数据隔离/考试/存储改造。
- DeepTutor：基线未变。真实 OIDC RP 与受权学习空间仍待 owner。
- Deploy：G0/G1/G2 尚未在本工作区 CI 闭环，不申请 staging TLS/DNS。
- MindOS：保持 BLOCKED。
- 未改生产 DNS，未发外部消息，未接入真实学生数据，未上线。

## 未完成项 / 回滚

未完成：

1. 用户确认后提交/推送，观察该 SHA 的 python / frontend / browser CI。
2. R3-16 真实 HTTPS 隔离入口。
3. G3a/G3b/G4/G5 外部授权。

回滚：将 `main` 回到 `a4e3892`。`frontend/AGENTS.md` 是 Next 生成文件，不属于本包交付。

**LOCAL PARTIAL / STAGING NO_GO / PRODUCTION NO_GO。**
