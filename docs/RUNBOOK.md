# AI Portal 运行手册（本地）

## 启动

```powershell
cd E:\workSpace\AIProjectV2\ai-platform\products\ai-portal
python -m pip install -e ".[test]"
python scripts/run_local.py
```

- Auth / OIDC：`http://127.0.0.1:8100`
- Portal：`http://127.0.0.1:8080`

## 站点 Host

本机默认不解析 `www.example.test` / `edu.example.test`。用 Host 头：

```powershell
curl.exe -H "Host: www.example.test" http://127.0.0.1:8080/
curl.exe -H "Host: edu.example.test" http://127.0.0.1:8080/
```

浏览器访问 `http://127.0.0.1:8080/` 映射到集团站。教育站浏览器访问需要本机 hosts 或 DNS，当前未配置。

## 回滚

1. `PORTAL_SSO_ENABLED=false` 关闭门户登录跳转。
2. 产品历史入口保持不变。
3. 内容回滚：审核员 `POST /api/admin/sites/{siteId}/rollback`。
4. 数据：停止进程后恢复 `data/` 备份。`migrations/001_init.sql` 只做 expand。

## 未完成的生产项

正式域名、证书、staging IdP、AICourse/DeepTutor 真实接入、平台 registry/CI pin，均需对应 owner 授权后才能做。
