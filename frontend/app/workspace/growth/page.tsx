import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { WorkspaceActions } from "@/components/WorkspaceActions";
import { WorkspaceGrowth } from "@/components/WorkspaceGrowth";
import { fetchMe } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function WorkspaceGrowthPage() {
  const cookie = (await cookies()).toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/workspace/growth");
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
          <p className="ws-kicker">我的成长</p>
          <h1 className="ws-title">个人成长中心</h1>
          <p className="ws-lead">
            这里聚合展示你在 Career 中的成长档案、目标、计划、时间线与能力证据。Portal 只做入口和展示，不保存第二份成长业务数据；未接入的课程、测评或辅导来源会明确显示状态，不伪装为零进度。
          </p>
        </section>
        <WorkspaceGrowth csrfToken={me.csrfToken} />
      </main>
      <nav className="ws-bottom-nav" aria-label="工作台底部导航">
        <a href="/workspace">工作台</a>
        <a href="/workspace/growth" aria-current="page">我的成长</a>
        <a href="/workspace/works">作品中心</a>
        <a href="/workspace/services">我的服务</a>
      </nav>
    </div>
  );
}
