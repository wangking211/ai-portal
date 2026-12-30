# 2026-12-30 实际复核
## 软件工程
GitHub recent commits 未见 R3A 新提交：最新 1cdadabc3a66aba821e95f1ce7d6159a5edc156f (R3 ADR/46矩阵，2026-12-29 17:30 UTC)，前一 d193472104c040225ae89d0262923d1cd3fd9679。分支查询返回 main；最近 open PR 无（仅可见范围，不推断尚未推送的本地代码）。此前 #38 已核验五个 job 全绿，但 browser steps 仅 003/005R3/005R5A，没有 R3 专项。R3A 仍待执行；保留全部 48 条验收。当前 AICourse 可见最新 e39cfcf9，提交说明为 KOC enrollment UI patch + Portal R2 contract sync；未验证真实跨产品接口/来源授权，不能宣称招生闭环已通过。
 
## 现有内容盘点
直接读取本工作区此前 AP-PORTAL-005/config/{courses,programs,products,faculty_roles,work_samples,site_relations}.json，以及 005R5/config/{site_launch,source_manifest,course_launch_matrix}.json；这些是规划包草案，并非当前运行数据库。
- 57 门课程，236 个大纲模块，634 课时（目录总计，非单项目课时）；P0 28、P1 28、P2 1。
- 23 个培养项目，所有项目引用课时合计与项目规划课时一致；PR-22 elective 表示选修目录，不承诺每位学员必须完成全部。
- 12 个产品、8 类师资角色、7 个作品示例、8 个站点，共 115 条共享审核对象。
- 程序核查未发现上述站点/项目/作品课程引用悬空、课程模块课时不一致。不能据此证明教学质量、开课状态或真实源。
- 57 门课程、23 项目均为 draft；有完整 source ID + version 的课程与项目均为 0。12 产品草案、8 师资角色草案、7 个作品均 demo_only，publicAllowed 0；不得作为真实宣传。
- 原来源清单含 AICourse、DeepTutor、Career Platform、ai-platform、MindOS 五类，均需 owner/授权/批准 origin/真实合同。其他产品的对应能力声明与来源还需产品负责人另确认，不能用五条记录代表全产品集成已完成。
- 8 个首发建议项目，合计涉及 24 门唯一课程（按原 ID 去重）；优先 4 站先审核，剩余 4 站再审核。首发选择由本轮提出，需负责人确认，不能凭此设置新班期或售卖权益。

证据：https://github.com/wangking211/ai-portal/commit/1cdadabc3a66aba821e95f1ce7d6159a5edc156f
https://github.com/wangking211/ai-portal/actions/runs/52575344745
