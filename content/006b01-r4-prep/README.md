# AP-PORTAL-006B-01-R4-PREP | 八站点内容运营准备与真实源审核清单
2026-12-30 · V1.0 · 独立并行准备包（不是 R4 正式切换任务）
仓库 wangking211/ai-portal；本次复核最新 1cdadabc3a66aba821e95f1ce7d6159a5edc156f，与 R3A 任务包基线一致；未观察到 R3A 提交。main CI #38 曾全绿但缺 R3 专项浏览器。
R3A 必须继续执行原任务包，本包仅完成非生产内容审核、来源映射、运营准备。不得跳过 R3A，不新增 CMS/实体/招生服务，不 import/publish、不接真实 source、不修改生产域名/配置。尚未取得实际内容 owner、授权或真实课程版本；审核表全部未完成，不能用作正式宣传承诺。

## 使用说明
1. 先运行 tests/verify_pack.py 确认交付完整性。
2. 产品及教研负责人以 review/content_review_queue.csv 逐项审核实际已规划目录，按 review/site_launch_queue.csv 排定站点顺序与候选项目；不得新增重复课程或另建库。
3. 用 review/source_approval_queue.csv 补充来源 owner、批准 origin、合同与证据引用；只存引用，不存 secret/学生资料或真实 PII。获得授权后另行按 R4 方案只读核验。
4. 课程主体由 AICourse 管理；AI教师/课程绑定由 DeepTutor；人才成长与作品授权由对应权威源；Portal 负责介绍、导航和公开投影。具体映射见 docs/OPERATING_MODEL.md。
5. R3A 同 SHA 全量验收完成后，才可评估 R4 的隔离预发布。正式生产仍 NO_GO。

文件：docs/AUDIT.md（实际盘点）、docs/OPERATING_MODEL.md（运营与审核规范）、docs/LAUNCH_GATES.md（分阶段门禁）、review/*.csv（115 条对象审核队列、8 站点、来源确认、分阶段审核）、review/catalog_summary.json、tests/verify_pack.py。
