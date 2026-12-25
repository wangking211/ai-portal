import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { CreateSiteForm } from "@/components/CreateSiteForm";
import { fetchAdminSites, fetchMe } from "@/lib/api";

export default async function AdminPage() {
  const cookie = (await cookies()).toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/admin");
  const payload = await fetchAdminSites(cookie);
  if (!payload) {
    return (
      <div className="shell">
        <main>
          <h1>无权进入管理端</h1>
          <p>服务端已拒绝当前账号。</p>
        </main>
      </div>
    );
  }
  return (
    <div className="shell">
      <header className="top">
        <a className="brand" href="/admin">运营后台</a>
        <nav className="nav"><span>{me.displayName}</span><a href="/workspace">工作台</a></nav>
      </header>
      <main>
        <h1 className="page-title">站点</h1>
        <p className="muted">编辑、预览、审核和回滚都走 FastAPI。页面不展示原始 JSON。</p>
        {me.roles.includes("tenant_admin") || me.roles.includes("platform_admin") ? <CreateSiteForm csrfToken={me.csrfToken} /> : null}
        <table className="table">
          <thead><tr><th>站点</th><th>租户</th><th>语言</th><th>操作</th></tr></thead>
          <tbody>
            {payload.sites.map((site: { site_id: string; tenant_id: string; locale: string }) => (
              <tr key={site.site_id}>
                <td>{site.site_id}</td>
                <td>{site.tenant_id}</td>
                <td>{site.locale}</td>
                <td><a href={`/admin/sites/${site.site_id}`}>编辑与发布</a></td>
              </tr>
            ))}
          </tbody>
        </table>
      </main>
    </div>
  );
}
