# REPORT-005R5A — 八站隔离可浏览 fixture、CMS/typed 浏览器闭环与 005R5 收口（阶段报告）

- 日期：2026-12-28
- 任务包：`AP-PORTAL-005R5A_FourSite_Operational_Browser_Closure_TaskPack_V1.0.zip`
- 005R5 基线：`fcbd7ab05c1acc6848cf0f0523dfce4986aa37fd`；A0 报告修正/配置导入：`36cf807`；R5A 实施提交：`4f02b47`（`4f02b47e6ed8a211c720057f1122ddeb77e6be00`）；最终 R5A 浏览器/扫描 evidence 的 testedSha：`4f02b47e6ed8a211c720057f1122ddeb77e6be00`（`evidence/005r5a-run-meta.json`；runId `8042a0b4490f3dec`，buildId `xrz2gUq_1r5ZMxPkjVZpf`，功能结果 19/19 `PASS_FIXTURE`，128/128 路由行 `PASS_FIXTURE`，`evidence scan passed`）；性能脚本修复提交 `ed0fd4f`（仅 `r5a_perf_breakdown.py` fixture subject id，性能 evidence testedSha `ed0fd4f1558edb0a046a1b5b38fcf24240e9ce65`）；本报告/验收表紧随其后的文档提交不计入受测代码变更。
- 部署：**无生产部署**。未修改生产 DNS、认证、feature flags、内容、真实媒体或师生资料；R5A harness 全部为 `TEST_FIXTURE_ONLY`、`APP_ENV=test`、显式 `AI_PORTAL_R5A_FIXTURE=1`、loopback `127.0.0.1`、`<siteId>.r5.portal.test` 严格 allowlist。生产默认 **NO_GO**。
- 验收矩阵：`tests/acceptance-005r5a.csv`（37 项，逐项回填）。
- 006A-00 基线 CI 事实回填（仅文档/配置，不改历史 evidence）：GitHub Actions run `52320281814`，head `159fbad902a02d72ea33b05a2c1a5cf15b826fb5`，5/5 jobs success；Python `219 passed / 1 skipped / 892 warnings`（skip 为 `tests/test_005r4_catalog.py` 中仅 `AI_PORTAL_BENCH=1` 才运行的 benchmark 测试，属显式门控非失败；warnings 为依赖弃用/测试环境提示，无失败且不改变门禁）；concurrency 独立 3×14 passed；wheel smoke、frontend lint/typecheck/build、browser 003/005R3/005R5A 与三套 evidence scan、isolated HTTPS/TLS、staging gate 成功；artifact `portal-browser-e2e 18061635998`、`portal-tls-e2e 18061766784`。CI 以 job 状态/日志为准，未下载原始 artifact，不将各本地 SHA 混写为同 SHA 全通过；TLS 三次同 SHA、真实设备与 owner SLA 签核仍为 blocker（见 A8-01）。
- 机器/环境（本地证据）：Windows 10（10.0.19045）AMD64，Python 3.12.9，SQLite 3.45.3，Node 24.15.0，本地 Chromium（Playwright；另支持 Edge fallback）；CI 环境为 Linux/Python 3.12/Node 22/Chromium（新提交 CI 未观测，见 A8-01）。

## 状态汇总

| 状态 | 数量 |
| --- | ---: |
| `PASS_FIXTURE` | 27 |
| `NOT_RUN` | 3 |
| `BLOCKED_REAL_SOURCE` | 4 |
| `BLOCKED_DEVICE` | 1 |
| `BLOCKED` | 1 |
| `NO_GO` | 1 |

说明：`PASS_FIXTURE` 仅代表隔离 fixture + 本地 HTTP + 浏览器/真实进程证据，**不表示**真实源、真实 TLS、真机或生产 GO；本报告不产生任何 `PASS_REAL`。`NOT_RUN` 的 3 项为：typed 409/冲突四动作/异步 preview 子项（A3-07、A3-08）与八站逐站双内容运营演练（A6-06）；其已完成部分在矩阵 evidence 中如实说明，不自动算整项通过。

## A0 基线、配置与 draft-only 回归

- 005R5 报告已修正并提交 `36cf807`：区分 TestClient auth/session baseline（p50 757.5 / p95 876.2 ms）与纯 store catalog（p50 5.8 / p95 11.0 ms），改正回滚提交集合为 `2cf2b70`..`fcbd7ab`，标注 stale/部分覆盖，保留 CI24（`fcbd7ab`，run `52287263778`）5/5 jobs success 与 `ownerSlaApproved=false` 事实。
- 原 `scripts/r5_isolated_seed.py` **未改动**：仍为 draft-only（8 sites / 16 draft pages / 0 published pointers / 0 verified domains / 拒绝既有 DB）。本地重跑 `python scripts/r5_isolated_seed.py --workdir <fresh temp> --out evidence/005r5a-r5-isolated-seed.json` 与 `tests/test_005r5.py` 保持通过。
- `content/005r5a/config/` 仅保存规划矩阵副本：`route_matrix.csv`（128 行 = 8 站 × 4 宽度 × 4 路由）、`site_fixture_matrix.json`、`source_manifest.json`（5 个真实源全部 `BLOCKED_REAL_SOURCE`）。`r5_content_mapping.py` 重跑仍为 8 sites / 57 courses / 0 writes。

## A1 隔离可浏览站点 harness（PASS_FIXTURE）

### 新增入口与安全边界

- `scripts/r5a_fixture_bootstrap.py`：仅测试 fixture 构建器，要求 `APP_ENV=test` 且 `AI_PORTAL_R5A_FIXTURE=1` 双重显式 opt-in；拒绝 `DEMO_SEED`/`AI_PORTAL_CATALOG_SEED`、拒绝非空目录/已有 DB、拒绝生产/仓库 data 目录；要求 `data_dir` 为新建空目录并写入随机 `runId` marker；auth/portal 仅 loopback；host 必须严格等于 8 个 allowlisted siteId 的 `<siteId>.r5.portal.test`（额外校验标签/单后缀/拒绝 `evil-education...`、`education.portal.test`、`*.mizhike.com`）。
- `scripts/run_e2e.py` 新增 `e2e_005r5a.mjs -> ("005r5a-", "005r5a")`，保留 003/005R3 分支与 env 行为；R5A 使用 fresh `mkdtemp`、随机 runId/密码/内部 token，先跑 bootstrap（测试 DB 不存在时构建），再起独立 loopback auth(8100)/portal(8080)/showcase fixture source(8201)/Next(3010)，`--self-check-fail` 在启动浏览器/写 fixture 前即非零退出且无副作用；meta 写 `buildId`/`testedSha`/`runId`/`mode=TEST_FIXTURE_ONLY`/`realTlsClaimed=false`/`productionActivation=false`/`expectedRouteRows=128`；finally 仅删除自己创建的 temp dir 并等待端口释放。
- `scripts/scan_evidence.py` 新增 `005r5a` profile：强制 5 个证据文件（e2e results/self-check/route-results/run-meta/fixture-manifest），要求 self-check 含 FAIL、run-meta `exit=0`/`intentionalFailExit!=0`/mode/fixture SHA，要求 route-results **恰好 128 行**、逐行字段齐全、全部 `PASS_FIXTURE`、actualStatus=200、canonical 属于 fixture host、buildId/testedSha 与 meta 一致、与 `route_matrix.csv` 的 `(siteId,width,routePattern,courseCode)` 集合完全一致、截图 128 个不同文件且 PNG 有效/均＞4KB/128 个不同 SHA-256；扫描所有证据文本的敏感模式（preview handle/cookie/state/code/receipt/密码/密钥/手机号/非 test 邮箱等）。缺任一文件即失败。

### 正常流程发布（无绕过）

- bootstrap 用 `PortalStore` 正式事务建立每站：`create_site(activate=False)` → 对 004a/004b 模板 `validate_bundle` 校验 → 逐站 `register_media`（全部标注合成来源与 `R5A-TEST-FIXTURE-ONLY` 许可，仅覆盖 6 张合成示意图）→ `approve_media` fixture reviewer → `apply_draft_changes`（v2 + known products + 禁止外链）→ `publish_issues` 门禁 → `submit_for_review` → `publish(reviewer=r5a-reviewer, expected_pointer=0)` → 域名 `request_domain` → `verify_domain(preauthorized=True)`（仅隔离 fixture 测试环境，未改生产验证代码）→ `mark_tls_ready`（fixture-only 状态，本地 HTTP **不声称真实 TLS**）→ `activate_domain(primary=True, canonical_origin=http://<host>:3010)`；admin/app surface（`admin.r5.portal.test`/`app.r5.portal.test`）作为测试 surface 绑定到 education。
- 每站经 `import_catalog_draft`（真实 dry-run 结果 + 绑定）后，逐实体走 `transition(draft→submitted→approved)`、`release_candidate`、`publish_binding`（真实 candidateDigest/expectedVersion/reviewer，不手改指针），并创建/发布明确标注“合成项目模板/非学员成果”的 `project-<siteId>`；最终每站 ≥2 published courses、≥1 program/product/faculty_role/project_template，全部 `enrollOpen=false`、`consultOnly=true`，`published_pointers=8`，public domain state=verified/ready（fixture）。
- 实测清单（`evidence/005r5a-fixture-manifest.json`）：8 站 courses = education 57 / ai-engineer 12 / college-talent 15 / enterprise-ai 10 / career-skills 17 / educator-ai 5 / global-education 6 / youth-ai 10；programs/products/faculty/project 均满足下限；无真实 offer、真实导师姓名/档案或真实作品。

### 未知/错误 host 与 auth 单一权威

- `e2e_005r5a.mjs` 实测 `unknown.r5.portal.test`、`education.portal.test`、`evil-education.r5.portal.test` 页面与 API 均 404，`education.r5.portal.test` 为 200；admin 登录授权页面实际位于 `http://127.0.0.1:8100/login`（auth 单一权威），OIDC callback 回 `admin.r5.portal.test:3010` 并设置 host/surface 绑定会话。

## A2 内容转换为可编辑模板与 CMS 运营（PASS_FIXTURE）

- 八站模板来自真实 004a `education`（16 页、`education-blue`、16 页含 `/`、`/courses`、`/programs`、`/k12`、`/college`、`/study-abroad`、`/contact` 等）与 004b 七个 talent bundle（15–20 页；`talent-engineer/college/youth/career/global/enterprise/educator` 主题与 `technical/academic/warm/practical/international/executive/editorial` layout）；bootstrap 逐一 `validate_bundle` 通过后再写入，首页 hero 标题按 `site_fixture_matrix.json` 覆盖；主题/导航/CTA/文案全部可编辑，非“待补充”占位。
- 浏览器实际运营（education）：`r5a_editor` 在 `/admin/sites/education` 把首页 hero 标题、导航名称“首页·R5A”、CTA 按钮文字改为运行标记，保存草稿 → 匿名首页仍只显示旧 release（旧 hero，不含标记）→ 提交审核（in_review 横幅）→ `r5a_reviewer` 点击“发布已审核版本”得到 v2 → 匿名首页显示新 hero/导航/CTA → 在历史版本表格点击“回滚到此版本”回 v1 → 匿名恢复旧 hero。证据截图：`005r5a-cms-published.png`。
- `r5a_editor`/`r5a_reviewer` 为合成用户（独立 PBKDF2 盐/hash，不复用 `PortalDemo!23`）；`r5a_foreign_editor`（异租户）与 `r5a_second_org_editor`（同租户异组织）登录后内容库 site options=0、`/api/admin/content?siteId=education` 返回 403；草稿/预览匿名不可读。

## A3 六类 CMS 浏览器验收（大部分 PASS_FIXTURE；A3-06 部分引用保留套件；A3-07/08 未整项通过）

全部关键写入动作经 `ContentAdmin`/`EntityEditor`/`ModuleEditor`/`RefPicker`/`SitePanel`/`ReviewPanel`/`TypedPreview` 真实 UI 完成；fixture bootstrap 仅准备初始数据，后续发布均由浏览器点击产生。每一步都断言草稿发布前匿名不可见、发布后公开可见、候选摘要为 `sha256:<64hex>` 且与 POST `/content/publish` body 的 `candidateDigest` 逐字相同、预览 `Cache-Control` 含 `no-store`、handle 不出现在 URL/localStorage/sessionStorage、匿名 preview 请求 404。

| 验收 | 实际浏览器流程（R5A） | 结果 |
| --- | --- | --- |
| 课程 editor（A3-01） | GEN-101：增加章节、改学时/说明、上移、删除一个章节；保存 r2 → 固定修订改为 r2 保存绑定 → 提交 → reviewer 批准 → 审核面板预览（含 `R5A合成章节-<runId>`）→ 勾选确认发布 → 匿名详情显示新章节 → 手动选 r1 回滚并确认 → 匿名隐藏新章节 → UI“撤回本站发布”确认后 typed API 404 | `PASS_FIXTURE` |
| 培养方案 editor（A3-02） | PR-22：确认口径 `elective`，RefPicker 搜索并添加 GEN-104，改培养成果/学时；保存 r2、绑定 r2、提交/批准/预览/发布；公开 `/programs/pr-22` 显示“可选专题集合”、新成果与 GEN-104 链接 | `PASS_FIXTURE` |
| 产品 editor（A3-03） | ai-platform：新增“规划中”能力、核验徽标 0 个；伪造 `claimState=verified` 的修订 API 被 422 拒绝；UI 保存 r2/绑定/提交/批准/预览/发布；公开页显示新摘要、规划中能力、工作流/场景/FAQ，且无“已核验” | `PASS_FIXTURE` |
| 师资 editor（A3-04） | AI 角色 `ai-course-tutor`（`ai_role_template`）编辑职责、保存/绑定/提交/批准/预览/发布；公开显示“AI 导师/不假扮人类/师资安排待确认”。真人类角色模板 `engineering-mentor` 无真实姓名、无已核验资历；`/faculty` 无未授权档案。后端 fail-closed grant 负测由保留的 `test_005r1.py`/`test_005r2.py` 覆盖（非本轮浏览器） | `PASS_FIXTURE`（范围如左） |
| 项目 editor（A3-05） | `project-education`：增加合成任务步骤/交付物，保存/绑定/提交/批准/预览/发布；公开详情显示任务/量规，明确“项目模板 · 非学员成果”“样例仅供教学说明，不会作为公开作品”与咨询 CTA | `PASS_FIXTURE` |
| locale/回滚（A3-06） | CMS：ai-engineer 从 zh-CN 复制到 en-US，编辑 hero、保存、提交、reviewer 发布 v1；`/?locale=en-US` 显示英文标记，zh-CN 保持原 hero（独立 pointer）。typed 手动回滚由本套件验证；typed stale 409 重审由保留的 `e2e_005r3.mjs` 覆盖，本轮未重复 | `PASS_FIXTURE`（409 引用保留套件） |
| 冲突/越权（A3-07） | 跨租户/跨组织访问拒绝已由浏览器+API 验证；fresh fixture 无 conflict 行，冲突队列四动作（仅确认/解绑/复制/归档）未执行，也未伪造/预置冲突证据 | `NOT_RUN`（部分） |
| preview/媒体/异步隔离（A3-08） | preview no-store、handle 不泄漏、匿名 404、exact digest 已多次验证；预览 TTL 过期、预览期间媒体撤权、异步慢响应/过期响应在本轮未单独重复 | `NOT_RUN`（部分） |

## A4 课程、产品、方案、项目详情与咨询（PASS_FIXTURE；E01 BLOCKED_REAL_SOURCE）

- **128 路由矩阵**覆盖每站 `/`、`/courses`、`/courses/{courseSlug}`（真实矩阵锚点：education GEN-101 / ai-engineer GEN-104 / college-talent VOC-101 / enterprise-ai ENT-101 / career-skills GEN-101 / educator-ai TCH-101 / global-education INT-101 / youth-ai SCH-101，由 published binding 解析）、`/contact`，宽度 320/390/768/1440、locale zh-CN。
- 每条路由断言：HTTP 200、host/path/lang/theme、title 非空、brand、active nav、无登录表单/404 误判、无横向溢出（doc/body scrollWidth ≤ clientWidth+1）、图片全部加载（hero 图真实存在）、无 console/page error、无 failed request、无立即报名/虚假班期/保证录取、canonical 精确等于 `http://<host>:3010<route>/`、页面内容符合 `expectedContent`（hero/nav、≥2 课程卡片且链接 `/courses/...`、课程详情标题/学时/学习成果/先修/验收/评价/大纲 details/咨询 CTA/仅咨询声明、咨询表单含 required contact/purpose/consent 与 privacy 版本；youth-ai 额外 guardianConsent）。
- 8 站视觉独立：实际 computed `--blue` 8 个不同值、8 个不同 theme class 与 8 个不同 layout（institutional/technical/academic/executive/practical/editorial/international/warm）；128 张 full-page 截图 128 个不同哈希。
- 公开详情：课程大纲原生 `<details>` 在 390px 点击可展开；产品场景/能力/流程/FAQ 可见且能力仅“规划中”；方案阶段/选修/课程组成可见；师资 AI/真人角色标签与待授权说明；项目模板任务/证据/量规+非学员成果声明。
- 咨询：education 联系页在 390px 真实提交合成 lead（202）→ 显示撤回按钮 → 点击撤回（200）；无真实 offer/entitlement，`enrollOpen=false`、`consultOnly=true`。
- **E01 源映射（A4-04）**：`BLOCKED_REAL_SOURCE` — 教材/章-课节/revision/hours 映射需教研 owner 与真实源路由/版本确认，本阶段未自动同步或编造。

## A5 作品中心 fixture 全流程（PASS_FIXTURE，fixture-only）

- 独立 loopback 测试源 `scripts/r5a_showcase_source.py` 实现既有 `HttpShowcaseSource` 合同（Bearer service token + X-Portal-Audience），**不进入生产应用代码**，生产 showcase flag 默认仍为 false；仅 R5A runner 显式开启 `AI_PORTAL_SHOWCASE_ENABLED=true` 并指向 `127.0.0.1:8201`。
- 合成数据：仅 1 个成年且已核验年龄、团队许可完整、贡献者含 `r5a-learner` 的合成作品；另有 minor、团队缺许可、年龄未核验、非贡献者 4 个负例。作品、个人主页、机构展厅均标注合成/非真实学生或学校案例。
- 浏览器闭环（`r5a_learner` 在 `app.r5.portal.test:3010/workspace/works`）：源状态“可回源”，eligible 仅 1 条成年合成作品；选 site=education、保存草稿、提交审核；4 个负例直接创建均 403。`r5a_reviewer` 在 `/admin/works` UI 点击批准→发布。匿名 `/works`（标题/链接）、`/works?q=校园节能`（命中）、`/works?q=不存在的合成作品`（空态“没有符合筛选的作品”）、`/works?category=software`（命中）、`/works/r5a-synthetic-work`（标题/导师教学评价类型/交易状态仅展示/作者链接）、`/u/r5a-fixture-learner`（昵称/简介/作品）、`/org/r5a-fixture-org/works`（机构展厅）均通过；分页 >12 条未在单条 fixture 中触发。
- 撤权：测试源永久撤销成年 grant 后，公开 `/works` 空态、详情 404、个人主页 404、机构展厅空态、`/api/public/works` 不含作品、`/api/public/profiles/...` 404；即使再次请求恢复 granted 仍保持 revoked（旧 release 不恢复）。fixture 仅 1 个成年作品，未做多页目录分页；源 `sourceUnavailable` 503 分支未单独浏览器演练。

## A6 八站移动与视觉 QA（PASS_FIXTURE；真机/逐站运营演练除外）

- Wave 1（education/ai-engineer/college-talent/enterprise-ai）64/64 + Wave 2（career-skills/educator-ai/global-education/youth-ai）64/64 全部 `PASS_FIXTURE`；逐行记录字段：`siteId,host,route,width,locale,expectedContent,status,actualStatus,canonical,buildId,testedSha,screenshotPath,errorCode`（并附 `routePattern,courseCode` 便于扫描器核对覆盖）；`evidence/005r5a-route-results.json`。
- 移动交互（390px）：菜单按钮打开 dialog 后焦点进入 drawer，Escape 关闭并把焦点还给菜单按钮，`aria-expanded=false`；重开点击“课程中心”进入 `/courses`；课程详情章节点击展开；联系页无横向溢出、contact 获焦点、空提交被原生 required 阻止且不发 POST、有效合成提交 202 并撤回 200。
- SEO/host：canonical 精确为 `http://<host>:3010<route>/`；robots 在 test 环境 `noindex,nofollow`；未知/错误 host 404；admin 登录经单一 auth authority 并保留 return-to（`/admin/content`）；对应 `tests/acceptance-005r5a.csv` 的 A6-05。
- **真机（A6-04）**：iOS Safari / Android Chrome / 微信 WebView 无设备，`BLOCKED_DEVICE`；Chromium 仿真不等同真机。
- **逐站运营演练（A6-06）**：仅 education 完成完整多类内容运营演练、ai-engineer 完成 en-US locale 演练；未为 8 站逐站记录“两条已审内容+耗时/反馈”，`NOT_RUN`，不把自动化测试时长当运营演练记录。

## A7 性能分项与真源合同（性能 PASS_FIXTURE；真源 BLOCKED_REAL_SOURCE）

命令：`AI_PORTAL_R5A_PERF=1 python scripts/r5a_perf_breakdown.py --out evidence/005r5a-perf-breakdown.json`（隔离 fixture，本地 loopback uvicorn auth/portal + Next production start；`warmSamples` 与各分项样本数见 JSON；非生产 SLA）。

| 分项（隔离 fixture，本地真实进程 HTTP / 进程内） | n | first/cold ms | p50 ms | p95 ms | max ms | 备注 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `directoryAndSession/me/cold` | 1 | 713.4 | — | — | — | HTTP 200 |
| `directoryAndSession/me/warmCached` | 30 | — | 6.2 | 10.3 | 16.6 | HTTP 200 |
| `bffFrontend/me/warmCached` | 30 | — | 16.9 | 56.8 | 86.5 | HTTP 200 |
| `authSessionAdminContentList/warm` | 30 | — | 709.6 | 801.6 | 833.2 | HTTP 200 |
| `portalPublicPageOverlayJson/warm` | 30 | — | 33.1 | 40.0 | 41.6 | HTTP 200 |
| `frontendPublicCoursesSsr/warm` | 30 | — | 70.9 | 100.8 | 149.6 | HTTP 200 |
| `frontendPublicHomeSsr/warm` | 30 | — | 52.8 | 64.7 | 100.6 | HTTP 200 |
| 进程内 `catalog_page`（search=gen, 50 rows, SQL+hydration） | 30 | 8.5 | 5.5 | 6.4 | 6.7 | queries/call=2; rows=24; more=False |
| 进程内 `published_site` JSON serialize | 50 | — | 0.6 | 0.9 | 1.0 | bytes=23045 |
| 前端 SSR `/courses` concurrency1 | 30 | — | 62.8 | 79.2 | 107.4 | workers=1; wall=2642.82ms |
| 前端 SSR `/courses` concurrency5 | 50 | — | 147.0 | 174.7 | 191.5 | workers=5; wall=2311.13ms |
| 前端 SSR `/courses` concurrency20 | 100 | — | 824.2 | 1287.9 | 1339.6 | workers=20; wall=5986.2ms |

- 结论：本机隔离实测：`/api/me` 冷请求 713.4 ms，暖缓存 p50/p95 6.2/10.3 ms；admin 内容列表（每次 fresh 目录核验）p50/p95 709.6/801.6 ms；portal 公共 overlay JSON p95 40.0 ms；前端 SSR `/courses` p95 100.8 ms；进程内 catalog SQL+hydration p95 6.4 ms（2 queries/call），序列化 p95 0.9 ms；并发 1/5/20 前端 SSR p95 分别为 79.2/174.7/1287.9 ms。warm p95 ≤ 500ms 建议目标全部满足=False（仅本机诊断，不是批准 SLA；不因性能放宽目录缓存 TTL/撤权）。
- 500ms 仅为建议目标（非批准 SLA），不因性能测试而延长目录缓存 TTL/撤权窗口：admin API 每次 `fresh=True` 目录核验；`/api/me` 暖缓存仅使用默认目录 TTL（≤撤权 SLA 配置约束）。`inProcess` 同时给出 `catalog_page` SQL+hydration 的 `queriesPerCall` 与序列化字节数；HTTP 给出 portal 直连与 Next BFF/SSR 分项，避免再把 TestClient 数字混同为纯 SQL。
- 真实源（A7-02/A7-03）：`source_manifest.json` 5 个源仍全部 `BLOCKED_REAL_SOURCE`，无 owner/authority/routes/credentials；未发真实请求、未用真实凭据、未写真实成人课程/师资/作品许可。AICourse/DeepTutor/Career/ai-platform/MindOS 需 owner 提供签名服务身份、endpoint、scope/issuer/aud、版本与撤权合同后另开真实源验收。

## A8 报告、签核、回滚与 006A 合同

### 签核与 CI/TLS 状态

- 本提交的本地证据完整（见上）；006A-00 审计事实：`main` 最新 CI run `52320281814`（head `159fbad`）5/5 jobs success（Python 219 passed/1 skipped/892 warnings，并发 3×14 passed，wheel smoke、frontend、browser 003/005R3/005R5A+三套扫描、TLS、staging gate 成功；artifact `portal-browser-e2e 18061635998`、`portal-tls-e2e 18061766784` 未过期）。但本地证据 testedSha `4f02b47`（浏览器/扫描）与 `ed0fd4f`（性能）不同，CI 通过的 `159fbad` 为报告/矩阵文档提交；仍无三次同 SHA 严格 TLS（每次完整 reset、真实证书校验/撤权时延）与 ownerSLA 签核；`ownerSlaApproved=false` 延续。对应 A8-01 `BLOCKED`，生产默认 `NO_GO`。
- 本地全量证据：`runId=8042a0b4490f3dec`、`buildId=xrz2gUq_1r5ZMxPkjVZpf`、`testedSha=4f02b47...`；`005r5a-e2e-results.json` 19/19 `PASS_FIXTURE`（含失败自检单独文件），`005r5a-route-results.json` 128/128 `PASS_FIXTURE`，`scan-summary-005r5a.json` `ok=true`；性能 JSON 的 testedSha 为 `ed0fd4f...`（仅性能脚本修复，前端/浏览器代码未变）。
- 已知边界：Windows 本地 Chromium 在 128 条路由长跑后出现过程序/浏览器内存累积导致的 context 关闭崩溃，因此 e2e 在路由矩阵与功能流之间重启 Chromium（`4f02b47`）；重启后的最终全量本地运行通过。该重启不跳过任何路由或断言；CI Linux Chromium 仍待同 SHA 运行确认。
- 既有 CI24 run `52287263778`（`fcbd7ab`）5/5 success 仅属于 005R5 基线，不作为 005R5A 新提交的同 SHA 证明；本地 `scan_evidence.py --profile 005r5a` 通过见 `evidence/scan-summary-005r5a.json`。
- 未进行任何生产部署、DNS/证书、认证/OIDC client、feature flag 或生产内容/媒体变更；未触碰生产 DB/工作站 DB。

### 逐 feature GO/NO_GO 与回滚

| feature | 判定（仅隔离 fixture） | owner | 说明 / 回滚 |
| --- | --- | --- | --- |
| R5A 八站 fixture harness + 128 路由 | `PASS_FIXTURE` / 内部 GO（仅 fixture） | Portal 前端/测试 owner | 仅 `APP_ENV=test`+显式 opt-in+loopback `.r5.portal.test`；revert R5A 提交集合即移除 harness；不得用于公网 |
| CMS 模板/CMS 编辑发布/权限 | `PASS_FIXTURE`（A3-07 冲突四动作、A3-08 部分子项 `NOT_RUN`） | Portal 前端/后端 owner | 默认生产仍关闭；回滚同左 |
| typed 六类内容/详情/咨询 | `PASS_FIXTURE`（真实源/offer/entitlement 无） | Portal 内容 owner + 教研 owner（E01 未签） | 不写真实招生数据；只咨询；回滚同左 |
| showcase fixture 闭环 | `PASS_FIXTURE`（fixture-only，真实源关闭） | Portal + AICourse/Career owner（真实源未签） | 生产 `AI_PORTAL_SHOWCASE_ENABLED` 默认 false；回滚同左 |
| 真机/运营演练 | `BLOCKED_DEVICE` / `NOT_RUN` | 测试/运营 owner | 需真机与逐站演练记录；不宣称通过 |
| 真实源接入/许可 | `BLOCKED_REAL_SOURCE` | AICourse/DeepTutor/Career/ai-platform/MindOS owner | 无合同/凭据；`enrollOpen`/真实 showcase 保持关闭 |
| TLS/SLA/生产发布 | `BLOCKED` / `NO_GO` | deploy owner + feature owner | 需同 SHA 5 CI、三次严格 TLS、owner SLA 签核；当前禁止生产 GO |

- 回滚计划：本阶段仅仓库内脚本/测试/CI/文档变动与本地 gitignored evidence；整体回滚应 revert R5A 实际提交集合：`36cf807`（A0 报告/配置）+ `4f02b47`（R5A 实施代码/测试/CI）+ `ed0fd4f`（性能脚本 subject id 修复）+ 其后的报告/验收更新提交（仅文档，见 `git log --oneline fcbd7ab..HEAD`；不是只 revert 单个报告提交）。若未来上线前曾创建隔离 fixture 服务/数据，关闭 fixture 进程并删除自建 temp 目录/测试 DB；不触碰生产资源。生产若需回退，先恢复部署前 SQLite/媒体备份并关闭 showcase/typed overlay 等 flags，再按已签核变更流程处理。

### 006A 前置合同（准备，不建独立招生/交易系统；详见 `docs/006A_CONTRACT_PREP.md`）

- FAQ/推荐/recommendation 规则只消费已批准知识条目与产品注册表证据，不复制 AICourse 课程/开班/权益主数据；DeepTutor 负责辅导，MindOS 仅数字员工任务与草稿。
- Lead/咨询：保留现有最小字段（contact/purpose/consent/guardianConsent 适用时）、`noticeVersion=portal-privacy-v1`、幂等键、`Idempotency-Key`、撤回凭证与 ledgers；真实 AICourse handoff 合同、撤回幂等传播、队列重试与人工异常接管仍需真实源 owner 签字（当前 `BLOCKED_REAL_SOURCE`）。
- 明确不做：自动营销、收费/交易/报名、录取/签证/就业承诺、复制招生 CRM/班级/评价系统、未经授权公开真人/AI 师资或未成年人作品。

## 未完成项与下一步负责人

1. **A3-07/A3-08**：Portal 测试 owner 在隔离 fixture 预置受控冲突与 preview 媒体撤权/过期/异步延迟场景，补 UI 四动作与撤权断言。
2. **A6-06**：运营 owner 按八站逐站完成至少两份经审内容的演练记录（耗时、错误、反馈）。
3. **A6-04**：测试 owner 提供真实 iOS Safari/Android Chrome/微信 WebView 设备或维持 `BLOCKED_DEVICE`。
4. **A7-02/A7-03/A4-04/A8-03**：各真实源 owner 提供 owner/authority/routes/credentials/许可/版本合同、E01 教研确认、lead handoff 与人工升级合同；在此之前真实源保持关闭、只咨询。
5. **A8-01**：deploy/owner 在最终同 SHA 上跑 5-job CI 与三次严格 TLS、签核 SLA；未完成前生产 `NO_GO`。

## 关键证据索引（本地 gitignored evidence；CI 仅上传脱敏安全文件）

- `evidence/005r5a-route-results.json`（128 行逐条记录）
- `evidence/005r5a-*.png`（128 张路由 full-page 截图 + CMS/typed/showcase 截图；128 张路由截图 SHA-256 互不相同）
- `evidence/005r5a-e2e-results.json`、`evidence/005r5a-e2e-self-check.json`、`evidence/005r5a-run-meta.json`、`evidence/005r5a-fixture-manifest.json`、`evidence/scan-summary-005r5a.json`
- `evidence/005r5a-perf-breakdown.json`（A7 分项）
- `evidence/005r5a-r5-isolated-seed.json`、`evidence/005r5a-r5-content-mapping.json`（A0 draft-only 回归）
- `docs/006A_CONTRACT_PREP.md`（006A FAQ/推荐/同意/lead handoff/人工升级合同准备）
