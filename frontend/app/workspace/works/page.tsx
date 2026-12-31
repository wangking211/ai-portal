import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { WorkspaceActions } from "@/components/WorkspaceActions";
import { WorkspaceWorks } from "@/components/WorkspaceWorks";
import { fetchMe } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function WorkspaceWorksPage() {
  const cookie = (await cookies()).toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/workspace/works");
  const organizationName =
    me.organizations?.find((org) => org.organization_id === me.organizationId)?.name || me.organizationId;
  return (
    <div className="ws-shell">
      <header className="ws-header">
        <div className="ws-header-inner">
          <a className="ws-brand" href="/workspace">
            <span className="ws-logo" aria-hidden="true">知</span>
            <span>工作台</span>
          </a>
          <div className="ws-header-meta">
            <a className="ws-muted" href="/workspace">返回工作台</a>
            <span className="ws-org-chip">{organizationName}</span>
            <span className="ws-user">{me.displayName}</span>
            <WorkspaceActions me={me} />
          </div>
        </div>
      </header>
      <main className="ws-main">
        <section className="ws-hero">
          <p className="ws-kicker">我的成长 · 作品中心</p>
          <h1 className="ws-title">作品中心</h1>
          <p className="ws-lead">
            管理个人作品集、课程成果与公开展示 listing。Portal 只保存展示投影与审核发布状态；原始作品、附件、成绩与导师私密评语仍在来源产品，公开前会回源核验不可变 revision、digest 与用途授权。
          </p>
        </section>
        <WorkspaceWorks csrfToken={me.csrfToken} />
      </main>
      <nav className="ws-bottom-nav" aria-label="工作台底部导航">
        <a href="/workspace">工作台</a>
        <a href="/workspace/growth">我的成长</a>
        <a href="/workspace/services">我的服务</a>
        <a href="/workspace/works" aria-current="page">作品中心</a>
      </nav>
    </div>
  );
}
