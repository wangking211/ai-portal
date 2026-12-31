# REPORT — Auth 账号能力生产部署（2026-12-31）

- 执行依据：用户确认重置 `portaladmin` 密码后回复“好的，继续”，同意继续实现并部署修改密码、邀请创建账号和注册流程。
- 应用服务器：`182.44.14.229`，目录 `/opt/ai-portal`
- Web/TLS edge：`182.44.18.254`，本次未改 nginx/DNS/TLS
- 部署 SHA：`dab1031ef4e3233a7a34fb95a35977bf63b410f0`
- 部署时间：2026-12-31 20:20 CST

## 代码变更

- `src/ai_portal/auth_app.py`
  - 登录后修改密码 `/account/password`（GET/POST）：CSRF、当前密码校验、密码策略、成功后撤销全部 `auth_sessions` / `oauth_tokens` / 待使用 `oauth_codes` 并审计
  - 平台管理员邀请管理 `/admin/invites`（GET/POST）与撤销 `/admin/invites/{id}/revoke`
  - 邀请注册 `/register?invite=<token>`（GET/POST）：一次性 token、哈希存储、事务内创建账号并标记邀请已使用
  - 登录页增加修改密码入口、注册/修改成功提示
- `src/ai_portal/account_pages.py`：无外部依赖的账号页面（修改密码、邀请注册、管理员邀请列表），所有输出转义
- `src/ai_portal/migrations/003_identity.sql`：新增 `account_invitations` 表与索引；既有迁移未改动
- `docs/AUTH-ACCOUNT-MANAGEMENT.md`：功能、边界与未启用项说明
- 测试：新增 `tests/test_auth_accounts.py`，更新迁移计数断言

## 部署前状态

- 三个服务 `active`；前端 `BUILD_ID=Nc2CHkSD59KghefBn_lfK`
- Identity DB：2 条迁移（`001_identity.sql`、`002_identity.sql`）
- Portal DB：23 条迁移
- 生产 Auth 只有 `portaladmin` / `portaleditor` / `portalreviewer` 三个账号，`DEMO_SEED=false`；无修改密码/注册/找回密码入口
- 本次会话早前已按用户选择重置 `portaladmin` 临时密码（重置前备份 `/opt/ai-portal-backups/identity-pre-password-reset-20261231-114807.sqlite`，撤销 4 个旧会话和 4 个旧 token，临时密码未写入仓库或报告）

## 实际执行

1. 全量本地回归：Portal `python -m pytest -q` → **414 passed, 5 skipped, 61 subtests passed**（运行于包含本地未提交 R4-06 草稿的工作区；本次提交只包含 Auth 账号相关文件）。
2. 提交 `dab1031` 并推送 `origin/main`；从该提交生成 release `ai-portal-release-dab1031.tar.gz`。
3. 上传 release；停止 `ai-portal-web`、`ai-portal-api`、`ai-portal-auth`；备份 `/opt/ai-portal/var` 与 `/opt/ai-portal/etc` 到 `/opt/ai-portal-backups/predeploy-dab1031/`。
4. `rsync` release，保留 `etc/`、`var/`、`venv/`、`frontend/node_modules/`、`frontend/.next/`、`frontend/cache/`；前端未变更，未重建。
5. 启动三个服务；Auth 启动时自动应用 `003_identity.sql`。

## 部署后验证

- 三个服务 `active/running`，`ExecMainStatus=0`，启动时间 2026-12-31 20:20:14 CST
- `BUILD_ID` 保持 `Nc2CHkSD59KghefBn_lfK`
- HTTP：Portal `/health=200`、`/ready=200`、Auth `/health=200`
- Identity DB：**3 条迁移**（末尾 `003_identity.sql`）、`account_invitations` 表存在、`integrity_check=ok`
- Portal DB：**23 条迁移**、`integrity_check=ok`
- 公网 `https://auth.mizhike.com/login`：200，包含「修改密码」入口
- 公网 `https://auth.mizhike.com/account/password`（未登录）：302 → `/login?next=%2Faccount%2Fpassword`
- 公网 `https://auth.mizhike.com/admin/invites`（未登录）：302 → `/login?next=%2Fadmin%2Finvites`
- 公网 `https://auth.mizhike.com/register?invite=invalid`：404
- 使用 `portaladmin` 当前临时密码通过公网完成登录：302 进入 `/admin/invites`；已登录访问 `/admin/invites` 200（含创建表单），访问 `/account/password` 200（含修改表单）
- 回归：`https://youth.mizhike.com/programs/ai-literacy` 200、`https://portal.mizhike.com/` 200、`https://edu.mizhike.com/` 200；`admin.mizhike.com/admin` 与 `app.mizhike.com/workspace` 正常跳转登录

## 使用方式

- 修改临时密码：访问 `https://auth.mizhike.com/login?next=/account/password`，用 `portaladmin` 登录后设置新密码；保存后旧会话全部失效，需重新登录。
- 创建账号：`portaladmin` 登录后打开 `https://auth.mizhike.com/admin/invites`，填写账号/租户/角色/组织/权益和有效期，生成一次性注册链接；将链接发给用户，用户打开后设置密码。
- 已注册用户直接从 `https://admin.mizhike.com/admin` 或 `https://app.mizhike.com/workspace` 进入统一登录。

## 边界与未完成

- 未启用公开自助注册：没有已批准的邮箱/手机验证服务商、反垃圾策略和未成年人监护人同意流程。当前为邀请制注册。
- 未启用忘记密码/邮件重置：未配置邮件或短信通道；忘记密码需管理员重建邀请或运维重置。
- 角色/权益变更尚无 UI；账号邀请页不编辑既有账号。
- `portaladmin` 临时密码仍应在首次登录后立即修改；报告和仓库不记录该密码。
- CI：`dab1031` 的 GitHub Actions run **#74**（id `52963389701`）已完成，5 个 job 全部 success（frontend / python / tls / staging / browser）。
