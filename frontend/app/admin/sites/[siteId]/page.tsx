import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { CmsEditor } from "@/components/CmsEditor";
import { DomainAdmin } from "@/components/DomainAdmin";
import { fetchMe } from "@/lib/api";

export default async function AdminSitePage({ params }: { params: Promise<{ siteId: string }> }) {
  const { siteId } = await params;
  const cookie = (await cookies()).toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/admin");
  return (
    <div className="shell">
      <header className="top">
        <a className="brand" href="/admin">运营后台</a>
        <nav className="nav"><a href="/admin">站点列表</a></nav>
      </header>
      <main className="cms-admin-main">
        <h1 className="page-title cms-page-title">{siteId} · 内容管理</h1>
        <CmsEditor siteId={siteId} csrfToken={me.csrfToken} roles={me.roles} />
        <DomainAdmin siteId={siteId} csrfToken={me.csrfToken} roles={me.roles} />
      </main>
    </div>
  );
}
