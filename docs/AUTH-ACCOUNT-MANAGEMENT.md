# 统一身份账号管理（2026-12-31）

统一 Auth 进程新增最小账号能力，保持既有 OIDC authorization code + PKCE 路径不变；Portal 及各产品不保存第二套密码。

## 已实现

### 1. 登录后修改密码

- `GET /account/password`：要求有效 `auth_session`，未登录跳转到 `/login?next=/account/password`
- `POST /account/password`：校验 CSRF、当前密码、新密码确认与长度（至少 10 位、最多 128 位）
- 成功后更新 PBKDF2 哈希，并撤销该账号全部 `auth_sessions`、`oauth_tokens` 和待使用 `oauth_codes`，清除登录 cookie，要求重新登录
- 写入 `audit_events`：`password_changed`
- 登录页增加「修改密码」入口

### 2. 管理员邀请创建账号

- `GET /admin/invites`：仅 `platform_admin` 可访问；其他已登录用户返回 403，未登录跳转登录
- `POST /admin/invites`：平台管理员填写用户名、显示名称、租户、角色、组织、权益和有效期（1/3/7/14/30 天）
- 生成一次性注册链接：`{issuer}/register?invite=<token>`；数据库只存 token 的 SHA-256 哈希，原始 token 只在创建响应中显示一次
- 用户名、租户、组织、权益和角色均有格式/白名单校验；已存在用户名或待使用同名邀请会被拒绝
- `POST /admin/invites/{invite_id}/revoke`：撤销未使用邀请；已使用/已撤销/已过期邀请不可注册
- 审计：`invitation.created`、`invitation.revoked`、`invitation.registered`

### 3. 被邀请人注册

- `GET /register?invite=<token>`：展示受邀账号、租户和角色
- `POST /register?invite=<token>`：校验 CSRF、邀请状态、过期时间、密码确认与策略；在 SQLite 事务中创建 `users` 行并原子标记邀请已使用
- 新账号默认只拥有邀请中指定的角色、权益和组织；不会自动获得任何平台角色或课程权益
- 注册成功后跳转 `/login?registered=1`，由用户用新账号密码登录

### 4. 数据迁移

- 新增 `src/ai_portal/migrations/003_identity.sql`，创建 `account_invitations` 表及索引
- 不修改既有迁移文件，不破坏迁移 checksum；Auth 启动时按既有 `apply_migrations(kind="identity")` 自动应用

## 未包含（保持边界）

- **公开自助注册未启用**：尚无已批准的邮箱/手机验证服务商、反垃圾策略和未成年人监护人同意流程。邀请制注册可先用于机构/学校/管理员创建账号。
- **忘记密码/邮件重置未启用**：没有已配置的邮件或短信发送通道；当前由管理员创建邀请或运维重置处理。
- **Portal 管理员页面未内嵌账号管理**：邀请管理页在统一 Auth 域名 `/admin/invites`，避免在 Portal 复制用户管理 UI。
- 角色与权益变更目前仍通过运营/运维脚本处理，不在本页直接编辑既有账号。

## 本地测试

```powershell
cd E:\workSpace\AIProjectV2\ai-platform\products\ai-portal
python -m pytest tests/test_auth_accounts.py tests/test_oidc_negative.py tests/test_r402_visual_contract.py tests/test_r404_sso_workspace.py tests/test_r405_my_services.py -q
```

测试覆盖：修改密码 CSRF/旧密码/不一致/过短/会话撤销/旧密码失效；管理员权限；邀请创建与哈希存储；重复邀请拒绝；注册成功/一次性使用/已使用和过期/撤销拒绝；新账号登录；迁移计数更新。
