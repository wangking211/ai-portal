# AI Portal

多站点公开站、工作台入口和运营后台。登录由独立 Auth 进程提供 OIDC authorization code + PKCE。

## 本地启动

```powershell
cd E:\workSpace\AIProjectV2\ai-platform\products\ai-portal
python -m pip install -e ".[test]"
python scripts/run_local.py
```

- Auth: http://127.0.0.1:8100
- Portal: http://127.0.0.1:8080

本机 `*.localhost` 与 `*.example.test` 默认不解析。测试使用 `Host` 头。浏览器用：

- 集团站：http://127.0.0.1:8080/ （Host `127.0.0.1` 映射到 corporate）
- 工作台：http://127.0.0.1:8080/workspace
- 管理端：http://127.0.0.1:8080/admin

教育站请带 Host：

```powershell
curl -H "Host: edu.example.test" http://127.0.0.1:8080/
```

本地演示账号（仅 development，禁止用于生产）：

| 用户 | 密码 | 租户 | 角色 |
|---|---|---|---|
| alice | PortalDemo!23 | demo-tenant-a | learner + aicourse |
| bob | PortalDemo!23 | demo-tenant-b | learner + deeptutor |
| editor | PortalDemo!23 | demo-tenant-a | site_editor |
| reviewer | PortalDemo!23 | demo-tenant-a | site_reviewer |
| operator | PortalDemo!23 | demo-tenant-a | operator |
| tenantadmin | PortalDemo!23 | demo-tenant-a | tenant_admin |

## 测试

```powershell
python -m pytest -q
```

G3 真实 AICourse / DeepTutor 接入、正式域名和 staging IdP 未完成前，不得声称生产 SSO 已交付。
