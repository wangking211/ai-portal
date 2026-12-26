# ADR-003 · 作品公开展示投影

- 状态：**待批准**（AP-INNOVATION-001 / 00 + AP-01 起草）
- 日期：2026-12-26
- 关联：ADR-001、ADR-002、`docs/PREFLIGHT-INNOVATION-001.md`

## 背景

ADR-002 将 Portal 限制为站点、营销内容、线索、应用入口投影和 BFF 会话。人才培养成果的公开作品广场、个人主页和机构展厅属于公开发布与引用投影，不是作品源数据。若 Portal 保存原始附件、成绩或作品正文，就会越过产品边界。

00 预检确认：AICourse 尚无不可变 revision / purpose grant；Career 本轮权威是平台内树 `products/career-platform`；跨产品 SSO 未证明。因此本 ADR 只批准 **边界与失败关闭**，不批准生产打开展示，也不批准把 fixture 当真实联调。

## 决策

1. Portal 可以拥有 **展示 listing**：slug、公开文案、审核/发布状态、源引用（owner、work、revision、digest、grant）和站点/组织范围。
2. Portal **不拥有** 原始成果、导师评价正文、正式测评、个人成长档案或商品订单。发布与公开读取必须回源核验 `public_showcase` 授权、固定 revision 和 digest。
3. 源不可用、授权撤销、未成年/年龄未知、团队同意不齐、digest 不匹配时，公开入口 fail closed。短 TTL 或旧缓存不能继续公开。
4. 登录 authority 仍只在 Auth 进程。跨产品调用使用 audience-bound 服务身份，不转发浏览器 Cookie，不用 email 归并主体。
5. 功能开关 `AI_PORTAL_SHOWCASE_ENABLED` 默认关闭。关闭时 `/works`、listing API 对匿名与后台均不可用。
6. CMS v2 block 白名单不新增作品源类型。公开页复用现有 SiteChrome / 主题 token。`works`、`u`、`org`、`market` 不得被 CMS 页面占用。
7. P1 `/market` 只消费 Robot 目录；本 ADR 不授权 Portal 计价、收款或保存订单主记录。JOINT-01 未真实通过前不进入 AP-02。

## 新表理由

`showcase_listings` 的消费者是公开列表/详情、工作台申请、管理端审核发布。现有 `page_revisions` 只能保存 CMS 页面块，不能表达源 revision、grant 回源和撤回。表内不存作品文件。删除策略：关 flag 后表可保留审计，公开读取停止。

## 回滚

设置 `AI_PORTAL_SHOWCASE_ENABLED=false`。公开与后台 listing 入口 404。不回滚 CMS 已发布站点。源产品数据不受 Portal 回滚影响。

## 消费者

匿名访客、作者工作台、站点编辑/审核、sitemap。Career 公开主页仅在源合同可用时投影。

## 未批准事项

- 生产打开 flag
- 将本地 Memory/HTTP stub 写成真实 AICourse/Career 集成
- 未成年人公开展示或交易
- DNS / 生产发布 / 支付
