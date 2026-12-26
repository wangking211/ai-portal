import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { WorkspaceWorks } from "@/components/WorkspaceWorks";
import { fetchMe } from "@/lib/api";

export default async function WorkspaceWorksPage() {
  const cookie = (await cookies()).toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/workspace/works");
  return (
    <div className="ws-shell">
      <header className="ws-header">
        <div className="ws-header-inner">
          <a className="ws-brand" href="/workspace">
            工作台
          </a>
          <a href="/workspace/works">我的成果</a>
        </div>
      </header>
      <main className="ws-main">
        <WorkspaceWorks csrfToken={me.csrfToken} />
      </main>
    </div>
  );
}
