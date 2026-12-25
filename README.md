# AI Portal / 知习行

多站点公开站、工作台入口和运营后台。登录由独立 Auth 进程提供 OIDC authorization code + PKCE。Portal 不访问身份库或密码哈希。

## 本地启动

```powershell
cd E:\workSpace\AIProjectV2\ai-platform\products\ai-portal
python -m pip install -e ".[test]"
cd frontend
npm install
cd ..
python scripts/run_local.py
```

- Auth: http://127.0.0.1:8100
- Portal API / Jinja fallback: http://127.0.0.1:8080
- Next 前端: http://127.0.0.1:3010
- 本地课程测试 RP: http://course.portal.test:8201
- 本地学习测试 RP: http://tutor.portal.test:8202

本机 `*.example.test` / `*.portal.test` 默认不解析。HTTP 测试使用 `Host` 头。浏览器用 Chromium `host-resolver-rules` 映射，不改全局 hosts。开发环境下，Next 通过带代理 token 的 `X-Portal-Site-Host` 把原始 Host 转给 FastAPI。未持有该 token 的 `X-Forwarded-Host` 仍被忽略。目录 token 与代理 token 分开存放。

本地演示账号仅 development/test，禁止用于生产：

| 用户 | 密码 | 租户 | 角色 |
|---|---|---|---|
| alice | PortalDemo!23 | demo-tenant-a | learner + aicourse |
| bob | PortalDemo!23 | demo-tenant-b | learner + deeptutor |
| editor | PortalDemo!23 | demo-tenant-a | site_editor |
| reviewer | PortalDemo!23 | demo-tenant-a | site_reviewer |
| operator | PortalDemo!23 | demo-tenant-a | operator |
| tenantadmin | PortalDemo!23 | demo-tenant-a | tenant_admin |

`APP_ENV=staging|production` 缺少真实配置时拒绝启动。

## 测试

```powershell
python -m pytest -q
```

隔离 HTTPS 验收：`python scripts/e2e_tls/run.py`。使用本地测试 CA 与 TLS ingress，不改真实 DNS，不关闭证书校验。

本地 staging 访问控制：`python scripts/run_e2e_staging.py`。这是 staging profile 的 HTTP 与浏览器门禁，不是已批准的 staging 部署。

真实 AICourse / DeepTutor 接入、平台 registry pin、staging TLS 完成前，不得声称生产 SSO 已交付。
