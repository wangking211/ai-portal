import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { ContentAdmin } from "@/components/ContentAdmin";
import { fetchAdminSites, fetchMe } from "@/lib/api";

export default async function AdminContentPage() {
  const cookie = (await cookies()).toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/admin/content");
  const sites = await fetchAdminSites(cookie);
  if (!sites) {
    return (
      <div className="shell">
        <main>
          <h1>无权进入内容库</h1>
          <p>服务端已拒绝当前账号。跨租户或未授权站点的内容不会展示。</p>
        </main>
      </div>
    );
  }
  return (
    <div className="admin-shell">
      <header className="admin-header">
        <a className="admin-brand" href="/admin">
          运营后台
        </a>
        <a className="admin-link" href="/admin/content">
          内容库
        </a>
        <a className="admin-link" href="/admin/works">
          成果运营
        </a>
      </header>
      <main className="admin-main">
        <ContentAdmin csrfToken={me.csrfToken} roles={me.roles || []} sites={sites.sites || []} />
      </main>
    </div>
  );
}
