# ADR-001 · 单一身份 Authority

- 状态：实施中（G1 本地真实 IdP；生产 IdP 未部署）
- 日期：2026-12-24

## 背景

`foundation-auth` 提供 PBKDF2 密码哈希、HS256 JWT、撤销端口和服务 token。它不是 OIDC Provider，也不签发 JWKS。`foundation-directory` 管组织与 membership，不管登录。各产品目前自有会话。

任务要求：登录一次后，从工作台打开已授权产品无需再输密码；禁止两个同等 identity authority；禁止 implicit/password grant；必须 authorization code + PKCE S256。

## 决策

1. **唯一登录 authority**：独立部署单元 `ai-portal` 的 Auth 进程（本地 `127.0.0.1:8100`，目标域名 `auth.zxixing.com`）。Portal BFF、测试 RP、以及后续产品都是 RP，不是第二 IdP。
2. **协议实现**：使用 Authlib 1.7+ 的 Authorization Server、Authorization Code grant、RFC 7636 PKCE、OIDC `OpenIDCode`。禁止手写完整协议栈。禁用 implicit 与 password grant。
3. **密码**：只存在 Auth 库。哈希格式 `pbkdf2_sha256$iterations$salt$digest`，与 `foundation-auth` 相同算法与字段布局。Portal 业务库不存密码。
4. **主体标识**：稳定 `sub` = directory 风格 `subject_id`。租户声明 `tenant_id`。禁止用邮箱跨租户自动合并。
5. **会话 Cookie**：Auth 与每个 RP 各自 host-only、HttpOnly Cookie。禁止 `.zxixing.com` 共享高权限 Cookie。Access/Refresh token 不进 URL、不进 localStorage。
6. **产品接入**：产品通过注册的 `client_id` + 精确 redirect URI 接入。AICourse 已有 OIDC RP 代码，G3 才做真实联调。
7. **平台 HS256**：继续用于服务间 token / 既有产品内部会话，不作为浏览器 SSO assertion。

## 备选（未选）

- 把 HS256 平台 JWT 直接当跨产品 SSO：无 PKCE/JWKS/audience 隔离，否决。
- Portal 与各产品各建账号库：双 authority，否决。
- 立刻引入外部 Keycloak：可行，但当前无部署授权与运维 owner；保留为生产替换路径，issuer 与 `sub` 契约不变。

## 回滚

Feature flag `PORTAL_SSO_ENABLED=false` 时，产品继续走历史本地登录。Auth 库可独立下线，不影响产品业务库。

## 消费者

Portal BFF、本地 RP alpha/beta、后续 AICourse / DeepTutor adapter。
