# AGENTS.md — ai-portal

本产品遵守平台根 `AGENTS.md` 的更严约束。

- Portal 只拥有站点、内容发布、线索、工作台入口投影和 BFF 会话。
- 登录 authority 只在 Auth 进程。Portal 与测试 RP 不得自建密码库。
- 不复制 AICourse / DeepTutor / Career 等产品主数据，不直连其他产品数据库。
- 未知 Host 返回 404。除受信代理外不信任 `X-Forwarded-Host`。
- 草稿内容不得匿名读取。发布必须原子切换。
- 管理权限在服务端校验，不能只靠隐藏按钮。
- 证据不得把 mock 写成真实集成。未跑的验收保持 `NOT RUN` / `BLOCKED`。
