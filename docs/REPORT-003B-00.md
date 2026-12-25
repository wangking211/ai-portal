# AP-PORTAL-003B-00 实施与放行报告

- 执行日期：2026-12-25
- 环境：local / test 隔离 HTTPS。无已批准 staging / production。
- 工作区基线 HEAD：`38bfb182ed6d90ad06ada1238ca6bf703f961ea5`（`main`，与 pack 一致）。本轮改动尚未提交。
- 提交前本地结果不能写成该工作区的 GitHub CI PASS。
- 已提交 SHA 的最新 CI（只证明 `38bfb18`，不含本轮代码）：[Actions 51739509048](https://github.com/wangking211/ai-portal/actions/runs/51739509048) success。python `159946884655`，frontend `159946885085`，browser `159947412937`。artifact `17829878150` digest `sha256:0b89308da5d64d6422842e67a006a8ecce1f9a95e63486ae7da4cbfebc9e7a8c`。该 CI 仍是 R3 的 72 项 / 15 场景，没有 TLS job。
- 本地 Python：`python -m pytest -q` → **80 passed**，100 warnings，312.27s。原 72 项保留；新增 8 项见 `tests/test_003b00.py`。
- 前端：`npm run lint`、`npm run typecheck` 通过。生产构建 BUILD_ID `EBxL_Qb-uQpZPkGh2s8yZ`。
- 锁文件 hash：
  - `requirements.lock` sha256 `dd44c58467bea601d86b905e79d57dc319af803d4be58611bdef949aad7862a8`
  - `frontend/package-lock.json` sha256 `32d4cd072466dcff11f2721bfeb591264a014f3a308e080bc1779833559f3389`
- 本地 wheel：`python -m build` 成功。独立 venv `--force-reinstall` 后 `004_portal.sql` 可读。这是本地证据，不是本工作区 CI wheel smoke。
- HTTP Browser：`python scripts/run_e2e.py`。故意失败退出码 1；15 场景全部 PASS；`scan_evidence.py` 通过。`relogin-old-sid revokeMs=44669`。
- 隔离 HTTPS：`python scripts/e2e_tls/run.py`。issuer `https://auth.portal.test`，TLS 443 / HTTP 80，HTTP 308 到 HTTPS，默认信任库拒绝测试证书，`ignoreHTTPSErrors=false`。10 场景 PASS，`scan_evidence.py --tls` 通过。结束后 443/80/8100/8080/3010/8201/8202 均释放。
- 本地 staging profile：`python scripts/run_e2e_staging.py`。无 token 401；有 token 后 robots `Disallow: /` 且 `X-Robots-Tag: noindex, nofollow`。这不是已批准 staging 部署。
- 身份 authority：仍是本仓 Authlib 本地 IdP，仅 development/test fixture。`course.portal.test` / `tutor.portal.test` 是独立 origin 测试 RP，不是 AICourse / DeepTutor。
- 历史报告保留：R3 全文见 `docs/REPORT-003A-R3.md`。`tests/acceptance-003a-r3.csv` 未改写成 003B-00 结果。本轮矩阵见 `tests/acceptance-003b-00.csv`。

## 四仓 SHA

| Repo | 本轮核对 | 说明 |
|---|---|---|
| ai-portal | `38bfb182ed6d90ad06ada1238ca6bf703f961ea5` | 提交前基线。本轮工作区未提交、未推送。 |
| ai-platform | `5e63d5392c0d24d262fd6272c80bf485eed53b25` | 本地 checkout HEAD，与 pack 一致。平台 registry/authority 未接入。 |
| ai-course | pack 审查 `b433cc378844e518f72f99b4d4a571c47db025ae` | 本地 `_github_ai_course` HEAD 现为 `eba5c3c7df3e75f824d58bfe304ff180c168518d`。GitHub Actions 本轮未重新打开。不能当作集成 SHA。 |
| deeptutor-platform | `c8861d3a2b26d95d25456e6a04487d5f66511a48` | 本地 checkout HEAD，与 pack 一致。真实 RP 接入未开始。 |

## 门禁

| Gate | 结果 | 说明 |
|---|---|---|
| G0 | PARTIAL | 本地 pytest / lint / typecheck / build / wheel / HTTP 15 场景 / TLS / 扫描已跑。本工作区没有对应 GitHub CI。 |
| G1 | PARTIAL | 本地隔离 HTTPS、cookie、origin、撤权计时已跑。owner SLA 未批准。本工作区 CI 未跑。 |
| G2 | PARTIAL | HTTP 15 场景仍覆盖 CMS/SEO。最新 SHA CI 尚未覆盖本工作区。 |
| G3a | BLOCKED | 无平台 registry pin / 真实发布快照。 |
| G3b | BLOCKED | 无 AICourse / DeepTutor 真实接入。AC 失败 CI 仍待该仓 owner。 |
| G4 | BLOCKED | 无已批准 staging TLS、备份恢复、扫描与压测。本地 staging profile 不等于 G4。 |
| G5 | BLOCKED | 无 MindOS 外部合同与授权。 |

结论：**LOCAL PARTIAL / STAGING NO_GO / PRODUCTION NO_GO**。

## R3 26 项校准（历史矩阵保留）

`tests/acceptance-003a-r3.csv` 仍保留 R3 落笔时的状态。下表只校准与本包相关的项，不改写历史 CSV。

| ID | R3 原值 | 本轮校准 | 说明 |
|---|---|---|---|
| R3-01 | PARTIAL | PARTIAL | `38bfb18` CI 已核对。本工作区无新 CI。 |
| R3-02 | PARTIAL | PARTIAL | `38bfb18` browser CI 覆盖 R3 15 场景。本轮新增 TLS / staging 未进 CI。 |
| R3-16 | PARTIAL | PARTIAL | 本地隔离 HTTPS 已跑，canonical 无 `:3010`。本工作区 CI TLS job 未跑。 |
| R3-21 | PARTIAL | PARTIAL | 本地 80 项 + 15 HTTP 场景 + TLS。最新工作区 CI 未跑。 |
| R3-22 至 R3-26 | BLOCKED | BLOCKED | 外部授权未变。 |

## 00A TLS / cookie / origin / 撤权

隔离入口：本地测试 CA，短期证书，ingress 清除外部 forwarded/internal headers 后重建 host/proto/port。Windows 浏览器信任使用同一测试 CA 的 SPKI pin；Python/Node 使用 CA 文件。未安装用户根证书，未改真实 DNS，未关闭证书校验。

证书非敏感信息（本轮 TLS run）：

- CA SHA-256 `8b6ed9a4ea1d2f4a973bc2915bcfeb63212aa106e2967111c3885428918d0ebc`
- leaf SHA-256 `efa4c9bec73bf36e11630e2d1450c7e98445ed59f334a7a838c3dde37d5675a7`
- TLS `TLSv1.3` / `TLS_AES_256_GCM_SHA384`
- issuer `https://auth.portal.test`
- HTTP `/api/public/site` → 308 `https://www.portal.test/api/public/site`，响应体不泄漏站点 JSON

| 场景 | 结果 |
|---|---|
| tls-untrusted-browser-rejected | PASS。无 SPKI pin 的 Chromium 打开失败 |
| tls-public-https | PASS。`https://www.portal.test/`，canonical HTTPS，无开发端口 |
| tls-login-surfaces | PASS。workspace/admin cookie HttpOnly Secure host-only；学员 admin 拒绝；course/tutor `user-alice` |
| tls-negative-origin-host | PASS。伪造 Host 404；未知 host 404；跨端口 Origin 403；非法 redirect 未跳到 `evil.example` |
| tls-edu-canonical | PASS。`https://edu.portal.test/` |
| tls-preview-private | PASS。`private, no-store` / `noindex, nofollow`；匿名到登录页 |
| tls-old-sid-relogin | PASS。logout 302；firstRejectMs=44395；旧 cookie 不能恢复 alice |
| tls-freeze-revoke | PASS。lastAcceptMs=44056；firstRejectMs=44363 |
| tls-entitlement-revoke | PASS。lastAcceptMs=43787；firstRejectMs=44096 |
| tls-revoke-timing | PASS。10 次不同缓存相位全部拒绝；maxRejectMs=44682；samples `44449,44682,44431,44670,44555,44600,44561,44417,44443,44561` |

目录 GET cache TTL 现为 45s。上述最大值低于任务包建议的 60s，但 **owner SLA 未批准**，B00-05 保持 **PARTIAL**。不能把 JWT 验签成功当成 session 仍有效；会话是否有效仍看 sid / activeSids。

Windows 本轮 TLS 浏览器用 Chromium SPKI pin，不是用户根证书库。Linux CI 路径改为 NSS 信任同一测试 CA；该路径要等本工作区 CI 才能写成 CI 证据。

## 扫描失败上传门禁

- CI 仅在 `steps.scan.outcome == 'success'` 时上传原始证据。
- 扫描失败只上传 `evidence/scan-summary.json`。
- `tests/test_003b00.py` 注入演示密码后扫描失败，摘要不含密码或 code。
- TLS 扫描同时检查私钥材料。测试 CA 私钥只存在 runner 临时目录，不入库、不进证据。

## staging 禁止索引与受限访问

- staging 启动必须提供 `AI_PORTAL_STAGING_ACCESS_TOKEN`。
- Portal / Next 无 token 返回 401，并带 `noindex, nofollow`。
- 有 token 后 robots 为 `Disallow: /`。
- 本地 staging profile 因 `DEMO_SEED=false` 没有发布首页，浏览器带 token 访问 `/` 得到 404，这只证明门禁放行，不证明 staging 内容已发布。
- 非 production 的 robots 继续 `Disallow: /`。production 才 `Allow: /`。

## 00B authority / 目录 / registry

- 生产 IdP 选型与目录归属 ADR：**BLOCKED**，待 identity owner。未预设供应商，未新建认证仓。
- 本地已拆分 `AI_PORTAL_DIRECTORY_BASE` 与 canonical issuer。adapter 校验 issuer+sub，缺少 `activeSids` 或错误 issuer 时 fail-closed，不编造 sid。
- 这是 fixture 目录契约测试，不是真实 provider 集成。B00-09 保持 BLOCKED。
- 平台登记、pin、真实 envelope：**BLOCKED**。无 platform owner token/pin，不跳过全量 CI，不把本地 test digest 写成平台发布。

## 00C / 003B-R1

- AC-AUTEL-R2-00B：pack 记录 AICourse CI failure。本轮未恢复该仓门禁，Portal 不代修。
- 真实课程目录、CRM durable receipt、统一 IdP 登录、学习深链、外部业务 ID：**均未跑**。
- 本地 course/tutor RP 与 queued lead **不是** AICourse / DeepTutor / CRM 真回执。
- 003B-R1 原 25 项真实验收：**NOT RUN / BLOCKED**。
- 未部署 production，未改 DNS，未发真实消息，未接入真实学生数据。

## 最新 CI 与日志脱敏

- `38bfb18` 三组 CI success，见上文 run/job/artifact。
- 本工作区 python / frontend / browser / tls CI：**NOT RUN**。
- 证据目录 gitignore。扫描通过后的摘要不含 OAuth query、token、演示密码。
- backup/restore：**NOT RUN**。属 G4。

## 003B-00 任务状态

见 `tests/acceptance-003b-00.csv`。

| ID | 状态 | 证据摘要 |
|---|---|---|
| B00-01 | PARTIAL | `38bfb18` CI / artifact hash 已核对。本工作区无新 CI。 |
| B00-02 | PASS | 扫描失败不上传原文；失败摘要无敏感字段。 |
| B00-03 | PASS | 本地隔离 TLS、统一 issuer、默认证件校验拒绝测试证书。CI TLS job 未跑，总回归见 B00-07。 |
| B00-04 | PASS | HTTPS Secure host-only cookie、完整 origin、伪造头/未知 host/跨端口 Origin。 |
| B00-05 | PARTIAL | 10 次撤权 max 44682ms，低于建议 60s；owner SLA 未批准。 |
| B00-06 | PASS | 本地 staging profile HTTP 与浏览器：401 / Disallow / noindex。不是已批准 staging。 |
| B00-07 | PARTIAL | 本地 80 项、15 HTTP 场景、TLS 全回归已跑。本工作区 CI 未跑。 |
| B00-08 至 B00-16 | BLOCKED | owner / 平台 / AC / DT / 部署授权缺失。 |

## 未完成项 / 回滚

未完成：

1. 用户确认后提交/推送，观察该 SHA 的 python / frontend / browser / tls CI。
2. 安全/业务 owner 批准撤权 SLA。
3. 00B / 00C 外部授权与真实集成。
4. 已批准 staging 的 TLS、备份恢复、回滚演练。

回滚：丢弃本工作区未提交改动，回到 `38bfb18`。`frontend/AGENTS.md` 是 Next 生成文件，不属于本包交付。

**LOCAL PARTIAL / STAGING NO_GO / PRODUCTION NO_GO。**
