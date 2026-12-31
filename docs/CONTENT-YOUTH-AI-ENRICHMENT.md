# 青少年 AI 学院内容丰富化（youth-ai）

- 日期：2026-12-31
- 源文件：`content/004b/bundles/youth-ai.json`（`publicationState: draft`，仍为待审核内容，不自动发布）
- 目标：在不新增页面/不改变 127 个草稿页面总数、不编造价格/师资/成果承诺的前提下，把培养方向、课程中心、产品页与家长指南补充为可讲解、可审核的详尽内容。

## 已丰富页面

| 路由 | 主要补充 |
|---|---|
| `/programs/ai-literacy` | 培养对象与小学高年级/初中/高中分层说明、四阶段详细目标、学习方式、拟定学习成果、家长学校关注点、课程方向、实施说明 |
| `/programs/creative-project` | 项目阶段说明、项目特点、教师全过程指导、过程证据、安全隐私边界、成果与实施说明 |
| `/programs` | 两条培养方向的详细简介、选择建议（学段/目标/教师参与/家校支持）、培养设计原则 |
| `/courses` | 课程设计原则、学习过程、适龄分层、教师反馈与报名说明 |
| `/courses/k12-literacy` | 六部分拟定课程大纲、学习方式步骤、学段建议、学习成果、教师家长角色与实施说明 |
| `/products` | 四个协同产品在青少年培养中的角色、协作方式、能力核验与使用边界 |
| `/products/ai-course` | 教育主数据角色、能力方向说明、服务流程、常见问题、接入边界 |
| `/products/deeptutor-platform` | 教师审核边界内的 AI 辅导角色、能力说明、服务流程、常见问题、AI 边界 |
| `/products/assessment` | 适龄过程反馈角色、能力方向、服务流程、常见问题、禁止高风险评价/排名边界 |
| `/products/reading-intelligence` | 授权资料与教研知识整理角色、能力方向、服务流程、常见问题、版权与私有资料边界 |
| `/parents`、`/` | 家长关注重点、常见问题、隐私与家校协作说明；首页卡片文案同步 |

## 内容边界

- 全部仍为 `publicationState: draft`，表述使用“待审核 / 规划中 / 拟定”，未承诺开班、价格、名额、升学、就业或获奖结果。
- 不写真实教师姓名/头像/资历，不写真实学生信息；继续由既有青年站点 guardian/lead 流程承接咨询。
- 产品能力按“产品方向”表述，不将未核验能力包装为已上线；不包含价格、订单、支付、权益字段。
- 页面总数与路由集合保持不变，`validate_bundle` 校验通过。

## 上线说明 / 生产发布记录

- 2026-12-31 按用户“提交和推送，然后部署”的明确指示，已部署 Portal 代码并发布 `youth-ai` 内容修订：
  - 代码：`8efa62a`（包含 `7c1fe55` 内容与 8efa62a 的 workspace surface 修正）
  - 生产 `youth-ai` 已发布修订：**version 2**（15 页），旧 version 1 保留；审计记录 `draft_batch/submit/publish`。
  - 验证：`https://youth.mizhike.com/programs/ai-literacy`、`/courses/k12-literacy`、`/products/*` 均 200，展示详细内容。
- 保留青年安全/监护人咨询限制；如需回退内容，可使用既有 CMS 回滚到 version 1（`POST /api/admin/sites/youth-ai/rollback` 需要 `site.publish` 权限）。
- 详细生产部署证据见 `docs/REPORT-PRODUCTION-DEPLOY-2026-12-31-R4-05.md`。
