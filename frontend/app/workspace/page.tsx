import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { fetchApps, fetchMe } from "@/lib/api";
import { WorkspaceActions } from "@/components/WorkspaceActions";

type WorkspaceApp = {
  productId: string;
  displayName: string;
  summary: string;
  status: string;
  launchable?: boolean;
  entitled?: boolean;
};

const CATEGORY_BY_PRODUCT: Record<string, string> = {
  aicourse: "教育学习",
  deeptutor: "教育学习",
  "reading-intelligence": "知识智能",
};

function statusLabel(app: WorkspaceApp): string {
  if (app.launchable) return "可用";
  if (app.status === "local-rp") return "待授权或不可启动";
  return "待接入";
}

export default async function WorkspacePage() {
  const cookieStore = await cookies();
  const cookie = cookieStore.toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/workspace");
  const catalog = await fetchApps(cookie);
  const apps: WorkspaceApp[] = catalog?.apps || [];
  const groups = new Map<string, WorkspaceApp[]>();
  for (const app of apps) {
    const category = CATEGORY_BY_PRODUCT[app.productId] || "其他应用";
    const list = groups.get(category) || [];
    list.push(app);
    groups.set(category, list);
  }
  const names = new Map(apps.map((app) => [app.productId, app.displayName]));
  const organizationName =
    me.organizations?.find((org: { organization_id: string; name: string }) => org.organization_id === me.organizationId)?.name ||
    me.organizationId;
  return (
    <div className="ws-shell">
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
      <main className="ws-main">
        <section className="ws-hero">
          <p className="ws-kicker">已授权应用</p>
          <h1 className="ws-title">欢迎回来，{me.displayName}</h1>
          <p className="ws-lead">这里只展示可信产品目录中当前组织已授权或待接入的应用，营销内容不会生成启动入口。</p>
        </section>

        {catalog?.recent?.length ? (
          <section className="ws-section" aria-label="最近访问">
            <h2>最近访问</h2>
            <div className="ws-recent">
              {catalog.recent.map((item: { product_id: string; launched_at: string }) => (
                <article className="ws-recent-card" key={item.product_id}>
                  <strong>{names.get(item.product_id) || item.product_id}</strong>
                  <span className="ws-muted">{item.launched_at.slice(0, 16).replace("T", " ")}</span>
                </article>
              ))}
            </div>
          </section>
        ) : null}

        {apps.length === 0 ? (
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
                      <span className={`ws-status ${app.launchable ? "is-ready" : "is-pending"}`}>{statusLabel(app)}</span>
                    </div>
                    <h3>{app.displayName}</h3>
                    <p>{app.summary}</p>
                    <div className="ws-app-foot">
                      <span className="ws-muted">产品 ID：{app.productId}</span>
                      {app.launchable ? <WorkspaceActions me={me} launchId={app.productId} /> : <span className="ws-pending-note">待接入或未授权，不提供启动地址</span>}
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
        {apps.some((app) => app.launchable && (app.productId === "aicourse" || app.productId === "ai-course")) ? (
          <a href="/workspace">我的学习</a>
        ) : null}
        <a href="/workspace/works">我的成果</a>
        <a href="/workspace">我的</a>
      </nav>
    </div>
  );
}
