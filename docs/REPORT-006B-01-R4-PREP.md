# REPORT-006B-01-R4-PREP — 八站点内容运营准备与真实源审核清单（非生产）

- 日期：2026-12-30
- 任务包：`AP-PORTAL-006B-01-R4-PREP_Content_Review_and_Site_Readiness_V1.0.zip`
- 复核基线：`1cdadabc3a66aba821e95f1ce7d6159a5edc156f`（`origin/main`，R3 报告提交；CI run `52575344745` #38 五 job 全绿，但 browser steps 仍仅 003/005R3/005R5A，无 R3 专项浏览器，R3A 仍需继续原任务包）。
- 性质：**独立并行准备包，不是 R4 正式切换任务**；未连接真实源/生产 DB/DNS/凭证，未 import/publish/新增 CMS/实体/招生服务，未修改审核结论或审批字段。
- 生产状态：**NO_GO**；门禁 G0 `BLOCKED_R3A`、G1 `REVIEW_REQUIRED`、G2 `BLOCKED_REAL_SOURCE`、G3 `BLOCKED`、G4/G5 `NO_GO`。

## 包导入与完整性

- 已将 R4-PREP 包原样纳入 `content/006b01-r4-prep/`：
  - `docs/AUDIT.md`、`docs/OPERATING_MODEL.md`、`docs/LAUNCH_GATES.md`
  - `review/content_review_queue.csv`（115 条共享审核对象）
  - `review/site_launch_queue.csv`（8 站点）
  - `review/source_approval_queue.csv`（5 类权威源）
  - `review/gate_queue.csv`（G0–G5）
  - `review/catalog_summary.json`
  - `README.md`、`SHA256SUMS`、`tests/verify_pack.py`
- `python content/006b01-r4-prep/tests/verify_pack.py` → `PASS: 115 review objects; 8 sites; 5 source approvals; 6 gates; no approval or imported data; SHA256`。
- `SHA256SUMS` 全部文件逐项校验通过；未修改包内审核数据/证据字段；未新增任何审批、source_id、source_revision、approved_origin 或真实 PII。

## 盘点结果（来自既有 AP-PORTAL-005/005R5 规划草案，不是运行数据库）

- 共享审核对象 115 条：course 57、program 23、product 12、faculty_role 8、work_sample 7、site 8。
- course 共 634 课时、236 个大纲模块；课程模块课时不一致/项目引用课时不一致/悬空引用：0；57 课程与 23 项目均为 draft，source-bound courses/programs=0。
- 12 产品草案、8 师资角色草案、7 作品样例均为 demo_only，publicAllowed=0，不能作为真实宣传或学员成果/就业证明。
- 8 个首发建议项目（每站一个 pilot program）共涉及 24 门唯一课程（按原 ID 去重）；首发顺序由负责人确认，不能据此设置新班期或售卖权益。
- 5 类来源（AICourse、DeepTutor、Career Platform、ai-platform、MindOS）全部 `BLOCKED_REAL_SOURCE`，无 owner/approved_origin/deployed_sha/合同证据；不能宣称招生/授权/跨产品集成已通过。

## 新增只读准备度审计工具

- `scripts/r4_prep_readiness.py`（只读 stdlib）：
  - 校验队列唯一 `(kind, existing_id)`、kind 计数与 `catalog_summary.json` 一致、站点 required_course_refs/pilot_program 与课程/项目引用存在、content.site_refs 引用有效站点、gate 状态合法、已批准 source 必须有 owner/approved_origin/evidence_ref。
  - 输出去标识 JSON（仅 counts/IDs/statuses/hashes/errors），不输出标题/PII/secret；不写包内文件、不触达 DB/网络、不审批/不导入/不发布。
  - 当前输出：`status=REVIEW_REQUIRED_AND_BLOCKED`，`ownersConfirmed=0`，`contentRowsWithAnyApprovalField=0`，`sourceBoundObjects=0`，`approvedSites=0`，`approvedSources=0`，`pendingReviewRows=115`，`pilotCourseCount=24`，`errors=[]`，`danglingRefs=[]`，`noImport=true`，`noPublish=true`，`productionStatus=NO_GO`，`realSourceStatus=BLOCKED_REAL_SOURCE`。
- 运营使用方式（待人工负责人执行，不能由自动化伪造）：
  1. 教研/产品/师资/作品/站点/来源 owner 分别在 `content_review_queue.csv` 填写 `owner_confirmed/source_id/source_revision/approval_ref/evidence_ref/reviewed_at/review_result`；
  2. `source_approval_queue.csv` 由来源 owner 补充批准 origin、部署 SHA、路由/认证合同引用（只存引用名，不存 secret/PII）；
  3. `site_launch_queue.csv` 按 pilot 顺序确认站点 owner/gate/evidence；
  4. `gate_queue.csv` 按 G0–G5 证据逐级解除；任何真实源授权后仍需另行走 R4 授权只读核验。

## 验证命令与结果

- `python content/006b01-r4-prep/tests/verify_pack.py` → PASS。
- `python scripts/r4_prep_readiness.py` → JSON 状态 `REVIEW_REQUIRED_AND_BLOCKED`，`errors=[]`（见上）。
- `pytest tests/test_006b01r4prep.py -q` → 3 passed（包 SHA、verify_pack、只读去标识 readiness、无审批/无生产声明、报告合同）。
- 未运行：任何真实浏览器/真实源/真实课程版本审核/生产部署；R3A 同 SHA 真实隔离浏览器 768 观测与 R3 专项 CI 仍需按 R3 原任务包继续，不因本准备包解除。

## 阻断与后续

1. **G0 / R3A**：继续原 R3A 任务包（真实 128×2 viewport 浏览器 768 观测、R3 专项 CI、移动端/多进程/Studio trace），未完成前保持 `BLOCKED_R3A`。
2. **G1 内容审核**：115 条对象全部 `REVIEW_REQUIRED`/`BLOCKED_SOURCE`/`DEMO_ONLY`，待真实负责人逐条签核；本仓库不代填、不造证据。
3. **G2 真实源**：5 类来源全部 `BLOCKED_REAL_SOURCE`；真实 owner/批准 origin/合同/SLA 未取得。
4. **G3–G5**：隔离预发布、有限试点、旧写收敛均保持 `BLOCKED`/`NO_GO`；正式 mizhike.com/DNS/生产 DB/真实凭证/PII/删表全部 **NO_GO**；R4/R5 未批准。
