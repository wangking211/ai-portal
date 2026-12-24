# ADR-002 · 产品边界与仓库形态

- 状态：实施中
- 日期：2026-12-24

## 背景

任务包要求在 `ai-platform/products/ai-portal` 新增产品工程，且“不新增 Git 仓库”，目标仓库写为 `wangking211/ai-platform`。  
用户指定工作目录同上，但仓库地址为 `https://github.com/wangking211/ai-portal`。  
平台惯例是独立产品 nested clone，且 `products/*/` 被 gitignore。

## 决策

1. 代码落在 `products/ai-portal`，作为独立产品仓 `wangking211/ai-portal`，符合现有 nested-clone 与用户指定 remote。
2. Portal 只拥有：站点、营销内容、线索、应用入口投影、BFF 会话。不复制课程、测评、职业、支付主记录。
3. 不新建平台 Runtime / Queue / 全局产品注册表。工作台应用列表是既有 registry/manifest 的只读投影；本地开发使用受控 fixture 投影，并标记非平台权威。
4. 本轮不修改 `platform/product-registry/registry.json`：缺少 CI pin 与 `device-control` manifest 时加入新条目会扩大现有加载失败面。产品内提供 `platform-manifest.yaml`，待平台 owner 登记。
5. 认证独立进程；即使同仓，也不与 public/workspace/admin 共用高权限 Cookie。

## 删除 / 回滚

删除 `products/ai-portal` checkout 不影响其他产品启动。平台根 workspace 无需为 Portal 增加 pnpm package（本产品为 Python）。
