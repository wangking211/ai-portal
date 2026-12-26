import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { WorksAdmin } from "@/components/WorksAdmin";
import { fetchMe } from "@/lib/api";

export default async function AdminWorksPage() {
  const cookie = (await cookies()).toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/admin/works");
  return (
    <div className="admin-shell">
      <header className="admin-header">
        <a className="admin-brand" href="/admin">
          运营后台
        </a>
        <a className="admin-link" href="/admin/works">
          成果运营
        </a>
      </header>
      <main className="admin-main">
        <WorksAdmin csrfToken={me.csrfToken} roles={me.roles || []} />
      </main>
    </div>
  );
}
