# AP-PORTAL-005R1 实施回执

- 日期：2026-12-26
- 任务包：`AP-PORTAL-005R1_CMS_Publishing_Safety_Content_Studio_Pilot_TaskPack_V1.0.zip`
- repo / 基线 SHA / 分支：`ai-portal` / `ce72b3c1bb0451bcc88c1cc44e8b876332c2338d` / `main`。最终 SHA 以本次提交为准。
- 环境：Windows 本地 pytest 与 frontend typecheck/lint。未改 DNS，未发布生产，未打开作品 flag，未导入作品样例。
- 验收矩阵：`tests/acceptance-005r1.csv`
- `frontend/AGENTS.md` 仍为未跟踪生成文件，不纳入交付。
- actual AGENTS：Portal 只拥有站点、内容发布、线索、工作台入口投影和 BFF 会话；未知 Host 404；草稿不得匿名读取；发布原子切换；管理权限服务端校验。

## 每项任务

| 任务 | 结果 |
| --- | --- |
| 00 TLS | NOT_RUN。已补导航日志、独立负向 context、证书未覆盖拒绝与 `nosite.portal.test` 404。本地三次 TLS 与同 SHA CI **未跑** |
| 01 独立公开快照 | PASS_LOCAL。migration 010、immutable release、草稿 bind 不影响线上、content_ref 固定已发布 revision、按本站 releaseId 回滚 |
| 02 租户/组织/共享所有权 | PASS_LOCAL（fixture）。内部 ID 按 owner_scope；2 tenant 与同 tenant 两 org 隔离；平台模板只读可绑定 |
| 03 CAS/导入 | PASS_LOCAL。edit_generation CAS、冲突默认阻断、故障注入回滚、receipt 同事务。发布/撤回并发压测与备份还原演练 PARTIAL |
| 04 DTO/许可/缓存 | PASS_LOCAL（fixture）。公开白名单、师资 fail closed、typed/content_ref no-store。真实师资/offer **BLOCKED** |
| 05 CMS 编辑器 | PARTIAL。授权选站、结构化课程大纲、历史 release 回滚。完整工作室、引用选择器、typed 草稿预览未完成；浏览器 NOT_RUN |
| 06 对外详情 | PARTIAL。`/products` `/projects` 与师资分区已接。8 站浏览器验收 NOT_RUN |
| 07 作品运营 | PARTIAL。eligible 选择器、无 total、org hall 需批准映射。flag 默认关闭。真实源 BLOCKED |
| 08 域名与视觉 | DOMAIN PASS_LOCAL（只改配置）。8 站截图与真机 NOT_RUN。未改 DNS |
| 09 真实联合试点 | BLOCKED。无真实 AICourse / DeepTutor / Career 源 |
| 10 AI 与咨询 | NOT_RUN。P1 |

## 已实现

- 公开读只走 `content_release_pointers` → `content_site_releases`。编辑 override/slug/visible/repin 不改线上。
- 内部实体 ID 为 `ce_` + owner/type/locale/slug 摘要；旧 `course-gen-101` 仅作同 owner 别名。
- 本站撤回只清本站 pointer；全局撤回需要 `confirmImpact`，撤权 release 不能回滚复活。
- dry-run hash 绑定 catalog、站点、租户、组织、locale、actor、版本集合、schema 与有效期。冲突默认阻断。
- 真人师资发布与公开读核验 grant；源不可用则关闭。课程无 offer 时 `enrollOpen=false`。
- `AI_PORTAL_TYPED_OVERLAY` 在 test/dev 默认开，production/staging 默认关。
- career-skills 配置域名为 `skills.mizhike.com`。

## 迁移与回滚

- 新迁移：`src/ai_portal/migrations/010_portal.sql`，备份 `*_bak_009`。
- 回滚：停用 typed overlay 后公开回到已审核 CMS 页；撤权内容不得回退到旧泄露页。
- 本轮未做备份还原演练。

## 测试命令与结果

- `python -m pytest -q tests/test_005.py tests/test_005r1.py tests/test_tls_evidence_gate.py`：**31 passed**
- `python -m pytest -q`：**144 passed**
- `cd frontend && npm run typecheck`：通过
- `cd frontend && npm run lint`：通过
- 同 SHA GitHub CI URL：**NOT_RUN**
- 本地 TLS 三次 / HTTP staging E2E：**NOT_RUN**
- 本地浏览器：`127.0.0.1:3010` 企业站首页与 `/products` 仍走已发布 CMS；`/works` 在 flag 关闭时 404；未登录访问 `/admin/content` 跳转独立 Auth。教育站 Host 在本机浏览器未解析，CMS 登录后操作与 typed 详情 **NOT_RUN**
- 8 站桌面/平板/手机截图、iOS/Android/微信：**NOT_RUN**

以上是本地 pytest 证据，不是同 SHA CI，也不是生产 GO。Memory faculty/offer/showcase stub 只用于测试，不能写成真实源接入。

## 源系统与真实内容

- 课程 `sourceCourseId` 仍为空，availability 为 planned，只提供咨询。
- 产品能力保持 planned，CTA 仅咨询。
- 师资公开页在无授权档案时显示角色模板，不展示虚构姓名。
- 作品 flag 默认关闭。
- 未改 issuer、DNS、收费。

## 未完成 / 阻断

- 同 SHA GitHub python/frontend/browser/tls/staging
- 本地 TLS 三次完整成功
- CMS 完整工作室、typed 草稿授权预览、浏览器竞态
- 迁移备份还原演练、发布/撤回并发压测
- 8 站视觉与真机
- 真实 AICourse offer、师资授权、registry、DeepTutor、Career
- P1 AI 运营与咨询编排
- 生产 GO

是否可上线：**NO GO**。作品 flag、DNS、发行和收费仍需单独确认。
