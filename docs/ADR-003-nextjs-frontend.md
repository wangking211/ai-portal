# ADR-003 · Next.js 统一前端

- 状态：本地实施中
- 日期：2026-12-24

## 决策

1. 同仓新增 `frontend/`，使用 Next.js App Router + TypeScript + React。锁定 `next@16.5.3`（含 16.5.2 安全修复）、`react@19.2.3`。不照搬 AICourse 的 `16.1.1`。
2. FastAPI 继续作为业务 API / BFF 权威。Next 只做 SSR 渲染与交互，不建 Prisma、账号库或第二套会话。
3. 本地开发由 Next route handler 把 `/api`、`/auth` 按原始 Host 转到 FastAPI，模拟 ingress。生产应由反向代理直接分流。
4. Jinja2 保留为 development/test 回滚路径。`AI_PORTAL_JINJA_FALLBACK=false` 时 FastAPI 不再公开渲染页面。
5. Auth 仍是独立进程与独立 host。

## 回滚

停用 Next，恢复 Jinja 公开路由即可回到 001 页面路径。业务数据仍在 Portal SQLite/未来 PostgreSQL。
