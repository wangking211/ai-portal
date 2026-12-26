import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { CreateSiteForm } from "@/components/CreateSiteForm";
import { TemplateFactory } from "@/components/TemplateFactory";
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
          <p>服务端已拒绝当前账号。跨租户或未授权站点的内容不会展示。</p>
        </main>
      </div>
    );
  }
  const roles: string[] = me.roles || [];
  const canManageSite = roles.some((role) => ["site_editor", "site_reviewer", "tenant_admin", "platform_admin"].includes(role));
  const canReadLeads = roles.some((role) => ["operator", "tenant_admin", "platform_admin"].includes(role));
  const canReadAudit = roles.some((role) => ["tenant_admin", "platform_admin"].includes(role));
  const canCreate = roles.includes("tenant_admin") || roles.includes("platform_admin");
  return (
    <div className="admin-shell">
      <header className="admin-header">
        <a className="admin-brand" href="/admin"><span className="admin-logo" aria-hidden="true">知</span><span>运营后台</span></a>
        <div className="admin-header-actions">
          <span className="admin-user">{me.displayName}</span>
          <a className="admin-link" href="/workspace">工作台</a>
        </div>
      </header>
      <div className="admin-layout">
        <aside className="admin-side" aria-label="后台导航">
          <nav>
            {canManageSite ? <a className="active" href="/admin">站点与页面</a> : null}
            {canManageSite ? <a href="/admin/content">内容库</a> : null}
            {canManageSite ? <a href="/admin/works">成果运营</a> : null}
            {canReadLeads ? <span className="admin-menu-note">线索管理（按站点授权）</span> : null}
            {canReadAudit ? <span className="admin-menu-note">审计事件（按站点授权）</span> : null}
            {!canManageSite && !canReadLeads && !canReadAudit ? <span className="admin-menu-note">当前角色无后台模块权限</span> : null}
          </nav>
          <p className="admin-side-note">菜单按服务端返回的角色显隐；没有 API 的模块不提供可操作按钮。</p>
        </aside>
        <main className="admin-main">
          <h1 className="page-title admin-page-title">站点</h1>
          <p className="muted">编辑、预览、审核和回滚都走 FastAPI。页面不展示原始 JSON；跨租户与跨组织访问由服务端拒绝。</p>
          {canCreate ? <CreateSiteForm csrfToken={me.csrfToken} /> : null}
          {canCreate ? <TemplateFactory csrfToken={me.csrfToken} /> : null}
          <div className="admin-table-wrap">
            <table className="table">
              <thead><tr><th>站点</th><th>租户</th><th>语言</th><th>状态</th><th>操作</th></tr></thead>
              <tbody>
                {payload.sites.map((site: { site_id: string; tenant_id: string; locale: string; status?: string }) => (
                  <tr key={site.site_id}>
                    <td>{site.site_id}</td>
                    <td>{site.tenant_id}</td>
                    <td>{site.locale}</td>
                    <td>{site.status || "active"}</td>
                    <td>{canManageSite ? <a href={`/admin/sites/${site["site_id"]}`}>编辑与发布</a> : "只读"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {canReadLeads ? (
            <section className="admin-section">
              <h2>线索模块</h2>
              <p className="muted">线索读取与转交仅通过已授权的服务端 API 进行，不在此页展示未授权租户记录。</p>
            </section>
          ) : null}
          {canReadAudit ? (
            <section className="admin-section">
              <h2>审计模块</h2>
              <p className="muted">审计事件由服务端按站点范围过滤，并记录平台管理员的跨组织访问。</p>
            </section>
          ) : null}
        </main>
      </div>
    </div>
  );
}
