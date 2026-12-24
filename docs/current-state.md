# AP-PORTAL-001 · 001-A 基线盘点

- 盘点时间：2026-12-24
- 任务包目标仓库：`wangking211/ai-platform`
- 任务包目标目录：`products/ai-portal`（新增产品工程，不新增 Git 仓库）
- 实施仓库（用户指定）：`wangking211/ai-portal`，工作目录 `E:\workSpace\AIProjectV2\ai-platform\products\ai-portal`
- 平台基线：`main` @ `5e63d5392c0d24d262fd6272c80bf485eed53b25`（与任务包声明一致）

## 命令与结果

```text
cd E:\workSpace\AIProjectV2\ai-platform
git rev-parse --abbrev-ref HEAD
# main
git rev-parse HEAD
# 5e63d5392c0d24d262fd6272c80bf485eed53b25
git remote -v
# origin https://github.com/wangking211/ai-platform.git
```

`products/ai-portal` 在实施前为空目录，无 `.git`。  
GitHub `wangking211/ai-portal` 于 2026-12-24 创建，`size=0`，空仓库。

平台 `.gitignore` 规则：

```text
products/*/
!products/README.md
!products/career-platform/
!products/contracts/
```

独立产品以 nested clone 形式落在 `products/<name>`，源码不进入 `ai-platform` Git 追踪。`career-platform` 是仓库内例外。

## 目录与产品形态

| 路径 | Git | 说明 |
|---|---|---|
| `products/career-platform` | 否（平台内源码） | FastAPI MVP |
| `products/mind-os` 等 | nested `.git` | 独立产品仓 |
| `products/ai-portal` | 实施时新建独立仓 | 本任务 |
| `products/contracts` | 平台内 | 跨产品契约 |
| AICourse | 不在 `products/` | 工作区 `E:\workSpace\AIProjectV2\ai-course`，独立 Next.js 产品 |

`platform/product-registry/registry.json` 当前索引：mind-os、skillseekers、career-platform、aihealth、assessment、deeptutor-platform、jaipay、reading-intelligence、content-intelligence、device-control。  
本机加载注册表失败：缺少 `products/device-control/manifest.yaml`。这是既有缺口，不是 Portal 引入。

`test_workspace_registry_loads_yaml_manifests_and_lifecycle_states` 会按 `registry.json` 读取全部 manifest。把 `ai-portal` 写入平台注册表前，必须同时：产品仓有可检出 commit、平台 CI 固定 SHA、本地 checkout 存在。否则会破坏现有 registry 测试。本轮不改 `registry.json`。

## 身份、组织、注册

| 能力 | 状态 | 证据 |
|---|---|---|
| 密码 / HS256 JWT / 撤销 / 服务 token | 部分 | `platform/packages/foundation-auth/`；README 明确 HS256 only，不是 OIDC IdP |
| 人类组织目录 | 部分 | `platform/packages/foundation-directory/`；文档写明 OIDC sync 属后续 ADR |
| 产品注册表 | 部分 | `platform/product-registry/` 进程内 manifest 库，不是网络服务 |
| 中央 OIDC issuer / JWKS / PKCE | 缺失 | `docs/architecture/ECOSYSTEM_CURRENT_STATE.md`：foundation-auth “is not a central OIDC issuer” |
| 生产身份 | 缺失 | Career / B005 报告多次记录 production identity / JWKS / issuer 未配置 |

结论：现有认证基础不能直接当作完整 OIDC IdP。Portal 不得再造第二套密码权威；本地 G1 需要一个单一 IdP 进程，密码哈希算法与 `foundation-auth` 的 `pbkdf2_sha256` 对齐，组织成员关系按 directory 的 `tenant_id` / `subject_id` 语义映射。生产必须把该 IdP 收口为 `auth.zxixing.com` 的唯一 authority，禁止产品各自发登录态。

## 现有产品登录

| 产品 | 登录方式（静态扫描） | Portal 接入状态 |
|---|---|---|
| AICourse | 自有 JWT；`apps/pc/src/services/sso.service.ts` 已有 OIDC RP 客户端（state/PKCE/安全 redirect） | 未对真实 staging IdP 联调 |
| DeepTutor | 产品自有认证 | 未接入 |
| Career | HS256 / 开发 token；生产身份 fail-closed | 未接入 |
| 其他产品 | 各自本地会话 | 未接入 |

AICourse `.env.example` 未声明 Portal/OIDC issuer。历史入口必须保留。

## 缺口

1. 平台无 OIDC IdP、JWKS、discovery、客户端注册服务。
2. 无 `auth.zxixing.com` / 正式 DNS / 证书。
3. `ai-portal` 尚未进入 `registry.json`、`product-authority.yaml`、平台 CI checkout。
4. `device-control` manifest 缺失，平台 registry 全量加载失败。
5. AICourse / DeepTutor 无 staging 授权与真实账号，G3 不能标 PASS。
6. 无 staging 数据库、反向代理 Host allowlist、备份演练环境。
7. 任务包写“不新增 Git 仓库”，用户指定独立仓 `wangking211/ai-portal`；按平台 nested-clone 惯例执行独立仓，并在 ADR 记录。

## ADR 摘要

见 `docs/ADR-001-identity-authority.md`、`docs/ADR-002-product-boundary.md`。
