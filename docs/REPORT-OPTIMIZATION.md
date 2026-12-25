# AP-PORTAL 优化与重构记录（2026-12-25）

基线：`01fd7a4`（Auth/Portal 统一 FastAPI + Uvicorn，004A 已部署生产）。

## 本轮已完成

### 1. SQLite 并发模型
- `db.py` 新增 `ThreadLocalConnection` / `thread_connection`：每个线程懒加载独立 WAL 连接，保留既有 `conn.execute` / `with conn:` API。
- Portal 移除全局 `asyncio.Lock` 请求串行锁；Auth/Portal 均改用线程本地连接，修复共享单连接在 FastAPI 线程池并发下的 `sqlite3.InterfaceError` 风险。
- `connect()` 先设置 `busy_timeout` 再切 WAL，降低新连接并发初始化时的锁冲突。

### 2. Auth 登录限流持久化
- 登录限流从进程内存 `login_hits` 迁移到 `identity.sqlite` 的 `login_attempts` 表。
- 多 worker / 重启后仍保持一致，避免内存限流失效。
- 中间件 `TrustedIngressSchemeMiddleware` 不再依赖被 Uvicorn 重写后的 `scope["client"]` 判断 loopback；在 `AI_PORTAL_TRUST_INGRESS=1` 的可信入口模式下按 `X-Forwarded-Proto` 设置 scheme。

### 3. 公共内容缓存与条件请求
- Portal 新增按 `(site_id, locale, published_revision)` 的已发布内容内存缓存；发布/回滚 pointer 变化自然切换缓存键，不缓存草稿。
- `/api/public/site`、`/api/public/pages` 支持 `ETag` + `If-None-Match` 返回 `304`。
- `sitemap.xml` 复用缓存并减少循环内重复查询。

### 4. 前端按页读取
- 首页和 `[...route]` 页面改为调用 `/api/public/pages?route=&locale=`，不再为每个页面读取整站全部页面 JSON。
- metadata/canonical/语言 alternate/OG 使用按页 payload。

### 5. 媒体服务优化
- 带指纹的 `/media/{assetId}?v=<sha12>` 在生产返回 `Cache-Control: public, max-age=31536000, immutable`。
- `/media` 增加 `ETag` 与 `If-None-Match` 返回 `304`。
- Next `/media/[assetId]` 改为流式转发上游响应体，不再把多 MB 图片完整读入 `arrayBuffer`。
- 媒体写入增加保护：已批准素材的 SHA-256 不同时禁止通过同 `assetId` 覆盖。

### 6. Next / 代理整理
- `frontend/middleware.ts` 迁移为 Next 16 `frontend/proxy.ts`，消除构建弃用警告。
- 代理导入接口 `/imports/validate|draft` 请求体上限提升到 2MB（与后端一致）；普通接口保持 256KB，媒体上传保持 6MB。

### 7. 生产备份
- 新增 `deploy/backup_production.sh`：SQLite 在线 backup API 备份 Portal/Identity、复制媒体与必要密钥文件、保留 14 天。
- 配套 systemd timer 每日执行（部署时安装到应用服务器）。

### 8. 测试
- 新增 `tests/test_optimization.py`：
  - 线程本地连接隔离
  - 登录限流持久化（第 9 次 429）
  - Auth session Cookie 篡改拒绝
  - 公共 API ETag/304
  - 指纹媒体长缓存 + ETag/304

## 仍待后续处理

- 迁移 PostgreSQL/Redis/对象存储（公共服务器已具备 PostgreSQL 18/Redis，但当前代码仍是单机 SQLite + 本地媒体）
- 配置签名/固定摘要的 `registry-snapshot.json`，消除 `/ready` 的 `unverified-fail-closed`
- 图片转 WebP/AVIF 多尺寸 + srcset/对象存储/CDN；当前仍是 2MB 级 PNG
- 账号生命周期/改密/禁用流程；轮换并清理服务器上的初始账号明文文件
- 媒体 EXIF 清除、病毒扫描、完整解码验证、版本化
- CMS 组件拆分、导入 UI/diff、发布后 slug 301 重定向
- 前后端 schema 统一生成/契约测试
- Web/App nginx 冗余 listen 清理、HSTS/安全头、证书续期检查
- CI 跑最新 SHA、增加监控与异地备份
