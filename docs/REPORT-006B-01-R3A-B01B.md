# REPORT-006B-01-R3A-B01B — Strict HTTP Contract & Scope Authority Patch

- 日期：2026-12-30
- 基线：`352ecc89bcbb8a5f65ef0114468a380921e4f3ac`（`origin/main`）
- 范围：R3A B01 第二批补丁（严格 activation HTTP 输入与事务内 scope authority）；不替代 R3A 全部 48 项，B02–B08 与 768 浏览器观测仍待继续
- 环境：本地 Windows / Python 3.12 / 隔离 SQLite + FastAPI TestClient；未连接真实源/生产/真实 PII；生产 NO_GO。

## 已应用补丁

- 新增 `src/ai_portal/activation_request.py`：
  - `MAX_BODY_BYTES=64KiB`；严格 UTF-8、JSON object、拒绝重复键/NaN/异常 Unicode/未知字段/显式 null。
  - generation 必填严格 int 0..2^63-2；TTL 1..7200；ID/key 1..160 ASCII 合同；digest `sha256:` 64 hex；locale 仅 zh-CN/en-US；reason ≤500 无控制字符；redirects ≤100 且严格字段。
  - 保留 prepare/rollback 默认 locale 与 review 默认 TTL；拒绝显式 null。
- `src/ai_portal/activation_routes.py`：
  - 有界流式读取 body；Content-Type 必须 application/json（否则 415），Content-Encoding 必须 identity；超 64KiB 413；断连/坏 JSON 422；未知字段/类型 422。
  - 基于 `require_site_permission` 返回的 site 构造服务端可信 `expected_authority=(siteId, tenantId, organizationId)`，不从 body 读取 scope/actor/tenant。
  - SQLite 原始异常统一映射 503 `activation_database_unavailable`，不回显 SQL/路径；成功 no-store。
  - status 端点校验 locale 与权限，传递 authority；review/activate 不再在事务外层先查 candidate 后跨事务操作。
- `src/ai_portal/unified_activation.py`：
  - 新增 `_assert_authority` / `_assert_candidate_authority`；prepare/review/activate/rollback/status 接受可选 `expected_authority`（兼容内部调用；HTTP 全部传入），在 `BEGIN IMMEDIATE` 内复核 site/candidate 的 tenant/org/site scope；跨范围统一 404，不泄露 candidate 是否存在。
  - rollback 先 `BEGIN IMMEDIATE` 再读取 scope；保留已有 B01A 候选 generation/freshness/审批/幂等合同。
- 新增 `tests/test_006b01r3a_b01b.py`：严格输入合同参数化负测、HTTP 请求限制/Content-Type/超大 body/cross-site candidate、事务内 site ownership 变更重验拒绝且无 activation。

## 验证结果

- 包内 `tests/verify_pack.py` → `PASS: 6 valid, 31 invalid contract cases; product regression syntax and SHA256`
- `pytest tests/test_006b01r3a_b01b.py tests/test_006b01r3a_b01a.py tests/test_006b01r3_activation.py -q` → **25 passed**（41.86s）
  - B01B-01：旧 R3/B01A 回归全部通过，既有成功响应/状态码合同未破坏
  - B01B-02：4 个 mutation endpoint 严格输入（空/数组/null/坏 JSON/重复键/NaN/未知字段/布尔/浮点/字符串/缺 generation/坏 TTL/ID/digest/locale/redirect）拒绝 422
  - B01B-03：64KiB 限制 413、非 JSON 415、错误不回显输入/密钥
  - B01B-04：无 CSRF 403、跨 site candidate review/activate 404、无增长；未授权请求不创建候选/审批/activation
  - B01B-05：同权限站点 A 的 candidate 不能经 B URL review/activate；site owner 在路由鉴权后变更时事务内重验 404 且无 activation
  - B01B-06：错误码 403/404/409/422/413/415 与 no-store；DB 异常边界映射已在代码实现
- `pytest tests/test_006b01r3_contracts.py tests/test_006b01r2a_contracts.py tests/test_006b01r4prep.py -q` → **8 passed**
- 推送后已补观察同 SHA CI：GitHub Actions run **#42**（`52670493141`，head `8ef69ca015eba668bfa1c7d9c7fb18a5a58be873`）的 python/frontend/browser/tls/staging 五个 job 全部 `success`（2026-12-30 经 GitHub API 复核）。其中 browser job 仅运行既有 003/005R3/005R5A 套件，**不包含 R3A 768 双视口专项观测**。产品级完整角色矩阵、chunk/lock fault 与真实权限回收仍待后续补测。

## 验收与边界

- B01B-01–B01B-06：本地隔离 fixture 证据通过；B01B-07：`PASS_CI`（现有 CI #42 五 job 同 SHA success；无新迁移/DDL，源码含新模块；R3A 专项浏览器/768 仍未运行）。
- 本补丁不是 B02：scope writer gate/真实业务写事务、生产错误 root 读保护、B03 作品投影、B04 snapshots/SEO/cache、B05 rollback epoch/reason 幂等、B06 UI、B07 768 双视口浏览器、B08 同 SHA 仍待完成。R4-PREP 仍未批准，生产 NO_GO，真实源 BLOCKED_REAL_SOURCE。
