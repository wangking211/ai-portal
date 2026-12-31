import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { fetchAppsResult, fetchMeResult } from "@/lib/api";
import type { WorkspaceApp, WorkspaceMe } from "@/lib/api";
import { WorkspaceActions } from "@/components/WorkspaceActions";

const CATEGORY_BY_PRODUCT: Record<string, string> = {
  aicourse: "教育学习",
  deeptutor: "教育学习",
  "reading-intelligence": "知识智能",
  assessment: "人才发展",
  "career-platform": "人才发展",
  aitalent: "人才发展",
  "mind-os": "组织协作",
};

function statusLabel(app: WorkspaceApp): string {
  if (app.appStatus === "allowed" || app.launchable) return "可用";
  if (app.appStatus === "not_entitled") return "待开通";
  if (app.appStatus === "unavailable") return "暂不可用";
  if (app.appStatus === "not_connected") return "即将接入";
  if (app.status === "local-rp") return "待授权或不可启动";
  return "待接入";
}

function statusClass(app: WorkspaceApp): string {
  if (app.appStatus === "allowed" || app.launchable) return "is-ready";
  if (app.appStatus === "not_entitled") return "is-not-entitled";
  if (app.appStatus === "unavailable") return "is-unavailable";
  if (app.appStatus === "not_connected") return "is-not-connected";
  return "is-pending";
}

function safeRequestAccessUrl(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (!trimmed || /[\u0000-\u001f\u007f]/.test(trimmed) || trimmed.startsWith("//")) return null;
  if (trimmed.startsWith("/")) return trimmed;
  try {
    const parsed = new URL(trimmed);
    if (!["http:", "https:"].includes(parsed.protocol) || parsed.username || parsed.password) return null;
    return trimmed;
  } catch {
    return null;
  }
}

function errorCopy(status: number, scope: "me" | "apps"): { title: string; detail: string } {
  if (status === 403) {
    return {
      title: scope === "me" ? "无权限访问工作台" : "应用列表暂不可用",
      detail: "当前账号或组织未通过访问校验，或成员关系已失效。请联系组织管理员，或重新登录后再试。",
    };
  }
  if (status === 0 || status === 503 || status >= 500) {
    return {
      title: "工作台服务暂不可用",
      detail: "权限或目录服务暂时不可用，未展示任何应用入口。请稍后重试。",
    };
  }
  return { title: "工作台加载失败", detail: "暂时无法加载工作台数据，请稍后重试。" };
}

function WorkspaceErrorPanel({ status, scope }: { status: number; scope: "me" | "apps" }) {
  const copy = errorCopy(status, scope);
  return (
    <section className="ws-empty ws-error-panel" role="alert">
      <h2>{copy.title}</h2>
      <p>{copy.detail}</p>
      <a className="btn" href="/workspace">重试</a>
    </section>
  );
}

function WorkspaceHeader({ me, organizationName }: { me: WorkspaceMe; organizationName: string }) {
  return (
    <header className="ws-header">
      <div className="ws-header-inner">
        <a className="ws-brand" href="/workspace">
          <span className="ws-logo" aria-hidden="true">知</span>
          <span>工作台</span>
        </a>
        <div className="ws-header-meta">
          <span className="ws-org-chip">{organizationName}</span>
          <span className="ws-user">{me.displayName}</span>
          <WorkspaceActions me={me} />
        </div>
      </div>
    </header>
  );
}

export const dynamic = "force-dynamic";

export default async function WorkspacePage() {
  const cookieStore = await cookies();
  const cookie = cookieStore.toString();
  const [meResult, appsResult] = await Promise.all([fetchMeResult(cookie || null), fetchAppsResult(cookie || null)]);
  if (!meResult.ok) {
    if (meResult.status === 401) redirect("/auth/login?return_to=/workspace");
    return (
      <div className="ws-shell">
        <header className="ws-header">
          <div className="ws-header-inner">
            <a className="ws-brand" href="/workspace">
              <span className="ws-logo" aria-hidden="true">知</span>
              <span>工作台</span>
            </a>
          </div>
        </header>
        <main className="ws-main">
          <WorkspaceErrorPanel status={meResult.status} scope="me" />
        </main>
      </div>
    );
  }
  const me = meResult.data;
  const organizationName =
    me.organizations?.find((org) => org.organization_id === me.organizationId)?.name || me.organizationId;
  if (!appsResult.ok) {
    if (appsResult.status === 401) redirect("/auth/login?return_to=/workspace");
    return (
      <div className="ws-shell">
        <WorkspaceHeader me={me} organizationName={organizationName} />
        <main className="ws-main">
          <WorkspaceErrorPanel status={appsResult.status} scope="apps" />
        </main>
      </div>
    );
  }
  const catalog = appsResult.data;
  const apps: WorkspaceApp[] = catalog.apps || [];
  const discovery: WorkspaceApp[] =
    Array.isArray(catalog.discovery) && catalog.discovery.length ? catalog.discovery : apps;
  const requestAccessUrl = safeRequestAccessUrl(catalog.requestAccessUrl || me.requestAccessUrl);
  const groups = new Map<string, WorkspaceApp[]>();
  for (const app of discovery) {
    const category = app.category || CATEGORY_BY_PRODUCT[app.productId] || "其他应用";
    const list = groups.get(category) || [];
    list.push(app);
    groups.set(category, list);
  }
  const names = new Map(discovery.map((app) => [app.productId, app.displayName]));
  return (
    <div className="ws-shell">
      <WorkspaceHeader me={me} organizationName={organizationName} />
      <main className="ws-main">
        <section className="ws-hero">
          <p className="ws-kicker">已授权应用</p>
          <h1 className="ws-title">欢迎回来，{me.displayName}</h1>
          <p className="ws-lead">这里只展示可信产品目录中当前组织已授权、待开通或待接入的应用；真实权限由服务端按当前组织实时校验，营销内容不会生成启动入口。</p>
        </section>

        {catalog.recent?.length ? (
          <section className="ws-section" aria-label="最近访问">
            <h2>最近访问</h2>
            <div className="ws-recent">
              {catalog.recent.map((item) => (
                <article className="ws-recent-card" key={item.product_id}>
                  <strong>{names.get(item.product_id) || item.product_id}</strong>
                  <span className="ws-muted">{item.launched_at.slice(0, 16).replace("T", " ")}</span>
                </article>
              ))}
            </div>
          </section>
        ) : null}

        {discovery.length === 0 ? (
          <section className="ws-empty">
            <h2>暂无可展示应用</h2>
            <p>当前组织没有可启动的应用。如需开通，请联系组织管理员或查看公开产品介绍。</p>
          </section>
        ) : (
          Array.from(groups.entries()).map(([category, items]) => (
            <section className="ws-section" key={category}>
              <div className="ws-section-head">
                <h2>{category}</h2>
                <span className="ws-muted">{items.length} 项</span>
              </div>
              <div className="ws-grid">
                {items.map((app) => (
                  <article className="ws-app-card" key={app.productId}>
                    <div className="ws-app-top">
                      <span className="ws-app-icon" aria-hidden="true">{app.displayName.slice(0, 1)}</span>
                      <span className={`ws-status ${statusClass(app)}`}>{statusLabel(app)}</span>
                    </div>
                    <h3>{app.displayName}</h3>
                    <p>{app.summary}</p>
                    {!app.launchable && app.reason ? <p className="ws-pending-note">{app.reason}</p> : null}
                    <div className="ws-app-foot">
                      <span className="ws-muted">产品 ID：{app.productId}</span>
                      {app.launchable ? (
                        <WorkspaceActions me={me} launchId={app.productId} />
                      ) : app.appStatus === "not_entitled" && requestAccessUrl ? (
                        <a className="ws-apply-link" href={requestAccessUrl}>咨询开通</a>
                      ) : (
                        <span className="ws-pending-note">
                          {app.appStatus === "not_connected" ? "即将接入，不提供启动地址" : "暂不可用，不提供启动地址"}
                        </span>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            </section>
          ))
        )}
      </main>
      <nav className="ws-bottom-nav" aria-label="工作台底部导航">
        <a href="/workspace" aria-current="page">工作台</a>
        <a href="/workspace/growth">我的成长</a>
        <a href="/workspace/services">我的服务</a>
        {discovery.some((app) => app.launchable && (app.productId === "aicourse" || app.productId === "ai-course")) ? (
          <a href="/workspace/works">我的学习</a>
        ) : null}
        <a href="/workspace/works">我的成果</a>
        <a href="/workspace">我的</a>
      </nav>
    </div>
  );
}
