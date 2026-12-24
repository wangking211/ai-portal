import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { fetchApps, fetchMe } from "@/lib/api";
import { WorkspaceActions } from "@/components/WorkspaceActions";

export default async function WorkspacePage() {
  const cookieStore = await cookies();
  const cookie = cookieStore.toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/workspace");
  const catalog = await fetchApps(cookie);
  return (
    <div className="shell">
      <header className="top">
        <a className="brand" href="/workspace">工作台</a>
        <nav className="nav">
          <span>{me.displayName} · {me.tenantId}</span>
          <WorkspaceActions me={me} />
        </nav>
      </header>
      <main>
        <h1 className="page-title">已授权应用</h1>
        {!catalog?.apps?.length ? <p className="muted">当前组织没有可启动的应用。</p> : (
          <div className="row">
            {catalog.apps.map((app: { productId: string; displayName: string; summary: string; status: string; launchable?: boolean }) => (
              <article className="item" key={app.productId}>
                <h2>{app.displayName}</h2>
                <p>{app.summary}</p>
                <p className="muted">状态：{app.status}{app.launchable ? "" : " · 待接入或不可启动"}</p>
                {app.launchable ? <WorkspaceActions me={me} launchId={app.productId} /> : null}
              </article>
            ))}
          </div>
        )}
        {catalog?.recent?.length ? (
          <>
            <h2>最近访问</h2>
            <ul>{catalog.recent.map((item: { product_id: string; launched_at: string }) => <li key={item.product_id}>{item.product_id} · {item.launched_at}</li>)}</ul>
          </>
        ) : null}
      </main>
    </div>
  );
}
