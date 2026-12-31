# REPORT — 生产部署记录（2026-12-31，R4-04/R4-05 与 youth-ai 内容）

- 执行依据：用户在完成 R4-05 可配置能力与 youth-ai 内容丰富化后明确指示“提交和推送，然后部署”。
- 部署目标：`portal.mizhike.com` 及已绑定门户域名（含 `youth.mizhike.com`）
- 应用服务器：`182.44.14.229`（内网 `10.0.0.49`），目录 `/opt/ai-portal`
- Web/TLS edge：`182.44.18.254`（内网 `10.0.0.62`），本次未改 nginx/DNS/TLS
- 最终部署 SHA：`8efa62aa86b18908908fc5bb35250bd1fdddcda2`（`origin/main`，包含 `7c1fe55` youth-ai 内容丰富化与 `8efa62a` workspace `/api/my-services` surface 修正；此前 R4-04/R4-05 代码 `baaefec`/`a7934a5`/`7827691` 已包含在该提交中）
- 执行时间：2026-12-31 18:12–18:16 CST（UTC 2026-12-31 10:12–10:16）

## 部署前状态

- 生产运行 `bcd3584`（R4-02）；三个服务 `active`；旧 `BUILD_ID=LTa_isvMjJoBBuI5hYYmz`
- Portal DB：23 条迁移 / 40 张表 / 14 个 `r3a_%` 触发器；`youth-ai` 已发布修订 version 1（15 页）
- 生产 `youth-ai` 页面内容与 `content/004b/bundles/youth-ai.json` 复习前草案一致，页面介绍较简略

## 实际执行

1. 从 `HEAD` 生成 release archive `ai-portal-release-7c1fe55.tar.gz`（13,957,392 bytes）并部署；生产验证时发现新请求 `/api/my-services` 在 workspace 多域 surface 被 `WORKSPACE_PREFIXES` 拒绝（404，单域测试未覆盖该组合）。
2. 修复 `src/ai_portal/hosts.py` 将 `/api/my-services` 加入 workspace surface 前缀，补充 `test_r405_my_services.py` surface 断言；本地 `test_r405_my_services.py + test_r404_sso_workspace.py` 15 passed；提交 `8efa62a` 并推送。
3. 重新生成 release `ai-portal-release-8efa62a.tar.gz`（13,957,505 bytes），上传到 `/tmp`，停止三个服务，保护性备份 `/opt/ai-portal/var` 与 `/opt/ai-portal/etc` 到 `/opt/ai-portal-backups/predeploy-8efa62a/`（前一次 7c1fe55 部署也有 `/opt/ai-portal-backups/predeploy-7c1fe55/`），保留 `venv/etc/var/frontend/node_modules` 等，rsync release，删除旧 `.next`。
4. 在服务器容器 `node:22-bookworm-slim` 内重建前端（Next.js 16.5.3，`/workspace/services` 路由生成成功），启动 `ai-portal-auth`、`ai-portal-api`、`ai-portal-web`。
5. 发布 `youth-ai` 内容修订：上传 `content/004b/bundles/youth-ai.json`，先用生产 DB 一致性备份在本机副本演练 `apply_draft_changes → submit → publish` 并确认 `publish_issues=[]`，再通过 `/opt/ai-portal/venv/bin/python` 调用生产 `PortalStore`：
   - `apply_draft_changes('youth-ai','zh-CN', ... base=1, mode=merge, schema=portal.cms/v2)` → draft version 2
   - `submit_for_review` → `in_review`
   - `publish(expected_pointer=1, reviewer='content-release-7c1fe55')` → published version 2
   - 审计：`draft_batch`、`submit`、`publish`（resource `youth-ai`，actor `content-release-7c1fe55`）
   - 旧 version 1 保留为已发布历史修订，可回滚。

## 部署后观测

- 三个服务 `active/running`，`ExecMainStatus=0`，启动时间 **2026-12-31 18:15:41 CST**
- 新前端 `BUILD_ID=Nc2CHkSD59KghefBn_lfK`（7c1fe55 首次构建 `_lqLQwV0BygoasSfKIjHa` → 8efa62a 修复后 `Nc2CHkSD59KghefBn_lfK`）
- 本机健康：`127.0.0.1:8080/health` 200、`/ready` 200、`127.0.0.1:8100/health` 200
- Portal DB：**23 条迁移 / 40 张表 / 14 个 `r3a_%` 触发器**，`PRAGMA integrity_check=ok`（无新迁移）
- `youth-ai` 发布指针：**version 2**；`/programs/ai-literacy` 9 blocks、`/courses/k12-literacy` 8 blocks、`/products/ai-course` 7 blocks；15 页均保留
- 生产公开页面检查（全部 200）：`youth.mizhike.com/`、`/programs`、`/programs/ai-literacy`、`/programs/creative-project`、`/courses`、`/courses/k12-literacy`、`/products`、`/products/ai-course`、`/products/deeptutor-platform`、`/products/assessment`、`/products/reading-intelligence`、`/parents`、`/contact`、`/api/public/site`、`auth.mizhike.com/health`
- 其他站点回归：`https://portal.mizhike.com/` 200、`https://edu.mizhike.com/` 200、`admin.mizhike.com/admin` 307 到登录、`app.mizhike.com/workspace/services` 307 到登录；`app.mizhike.com/api/my-services` 401（不是 404），`admin.mizhike.com/api/admin/service-exceptions` 401；`youth.mizhike.com/api/my-services` 404 符合 public surface 隔离
- 公开内容实测：`youth.mizhike.com/programs/ai-literacy` 已展示适龄分层、阶段说明、学习成果、家长学校关注点、课程方向与实施说明；`/courses/k12-literacy` 展示六模块大纲、学习方式、学段建议、成果、教师家长角色；`/products/ai-course` 等展示角色、能力方向、服务流程、常见问题、接入边界

## 边界与未完成

- 本次部署**未修改** nginx/DNS/TLS/systemd/生产密钥；未新增依赖/迁移。
- R4-05 的真实价格、订单、支付、退款、多产品履约/撤销、真实 source 接口与 staging 验收仍保持原 `BLOCKED`/`NOT_RUN` 状态；生产上线的是 Portal CMS/工作台只读能力与内容，不是交易或履约开通。
- 备份目录 `predeploy-7c1fe55`、`predeploy-8efa62a` 为保护性拷贝（未做恢复演练）；内容回滚可走 CMS 回滚到 `youth-ai` version 1。
- 部署前代码 `7c1fe55` 的同 SHA CI run #71 已观察 5 job success；最终部署代码 `8efa62a` 的同 SHA CI run **#72**（id `52946271733`）已观察 **5 个 job 全部 success**（python/frontend/staging/browser/tls）。
- 凭据：本次部署使用先前会话提供的服务器 root 账号（由既有部署任务延续）；仓库与本文档未写入密码/token。该凭据曾明文出现，建议尽快轮换并改用 SSH 密钥与低权限部署账号。
