import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { fetchMeResult, fetchMyServicesResult } from "@/lib/api";
import type { MyService, MyServiceComponent, MyServiceNextAction, WorkspaceMe } from "@/lib/api";
import { WorkspaceActions } from "@/components/WorkspaceActions";

const STATUS_LABELS: Record<string, string> = {
  pending: "待开通",
  provisioning: "开通中",
  active: "已开通",
  partially_active: "部分开通",
  failed: "开通失败",
  revocation_pending: "撤权中",
  revoked: "已撤销",
  expired: "已过期",
  completed: "已完成",
  refund_pending: "退款中",
  refunded: "已退款",
  unavailable: "暂不可用",
};

function statusLabel(status: string): string {
  return STATUS_LABELS[status] || "暂不可用";
}

function statusClass(status: string): string {
  if (status === "active") return "is-ready";
  if (status === "pending" || status === "provisioning") return "is-pending";
  if (status === "refund_pending" || status === "revocation_pending") return "is-not-connected";
  if (status === "partially_active" || status === "failed" || status === "unavailable") return "is-unavailable";
  return "is-not-entitled";
}

function formatTime(value: string | null): string {
  if (!value) return "—";
  return value.slice(0, 16).replace("T", " ");
}

function serviceLabel(service: MyService): string {
  return service.expiringSoon && service.status === "active" ? "即将到期" : statusLabel(service.status);
}

function ServiceAction({ action, me }: { action: MyServiceNextAction | null; me: WorkspaceMe }) {
  if (!action || action.kind === "none") return <span className="ws-muted">暂无下一步操作</span>;
  if (action.kind === "launch" && action.productId) {
    return (
      <span className="ws-action-group">
        {action.label ? <span className="ws-muted">{action.label}</span> : null}
        <WorkspaceActions me={me} launchId={action.productId} />
      </span>
    );
  }
  return <span className="ms-next-label">{action.label || "请前往官方产品处理"}</span>;
}

function ComponentList({ components }: { components: MyServiceComponent[] }) {
  if (components.length === 0) {
    return <p className="ws-muted">尚未返回组件交付状态。</p>;
  }
  return (
    <ul className="ms-components">
      {components.map((component) => (
        <li className="ms-component" key={component.componentId}>
          <div className="ms-component-head">
            <strong>{component.product}</strong>
            <span className={`ws-status ${statusClass(component.status)}`}>{statusLabel(component.status)}</span>
          </div>
          <p className="ws-muted">
            {component.componentType}
            {component.expiresAt ? ` · 有效至 ${formatTime(component.expiresAt)}` : ""}
          </p>
          {component.remainingUsage != null ? (
            <p className="ms-usage">
              剩余 {component.remainingUsage} {component.usageUnit || "次"}
            </p>
          ) : null}
          {component.reason ? <p className="ws-pending-note">{component.reason}</p> : null}
        </li>
      ))}
    </ul>
  );
}

function ServicesError({ status }: { status: number }) {
  const forbidden = status === 403;
  const unavailable = status === 0 || status === 503 || status >= 500;
  const title = forbidden ? "无权查看我的服务" : unavailable ? "我的服务暂不可用" : "我的服务加载失败";
  const detail = forbidden
    ? "当前账号或组织未通过服务查询校验，请重新登录或联系组织管理员。"
    : unavailable
      ? "服务权益源暂时不可用，未展示任何服务卡或启动入口，请稍后重试。"
      : "暂时无法加载服务数据，请稍后重试。";
  return (
    <section className="ws-empty ws-error-panel" role="alert">
      <h2>{title}</h2>
      <p>{detail}</p>
      <a className="btn" href="/workspace/services">重试</a>
    </section>
  );
}

function ServicesHeader({ me, organizationName }: { me: WorkspaceMe; organizationName: string }) {
  return (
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
  );
}

export const dynamic = "force-dynamic";

export default async function WorkspaceServicesPage() {
  const cookieStore = await cookies();
  const cookie = cookieStore.toString();
  const [meResult, servicesResult] = await Promise.all([fetchMeResult(cookie || null), fetchMyServicesResult(cookie || null)]);
  if (!meResult.ok) {
    if (meResult.status === 401) redirect("/auth/login?return_to=/workspace/services");
    return (
      <div className="ws-shell">
        <header className="ws-header">
          <div className="ws-header-inner">
            <a className="ws-brand" href="/workspace">
              <span className="ws-logo" aria-hidden="true">知</span>
              <span>工作台</span>
            </a>
          </div>
        </header>
        <main className="ws-main">
          <ServicesError status={meResult.status} />
        </main>
      </div>
    );
  }
  const me = meResult.data;
  const organizationName =
    me.organizations?.find((org) => org.organization_id === me.organizationId)?.name || me.organizationId;
  if (!servicesResult.ok) {
    if (servicesResult.status === 401) redirect("/auth/login?return_to=/workspace/services");
    return (
      <div className="ws-shell">
        <ServicesHeader me={me} organizationName={organizationName} />
        <main className="ws-main">
          <ServicesError status={servicesResult.status} />
        </main>
      </div>
    );
  }
  const projection = servicesResult.data;
  const services = projection.services || [];
  return (
    <div className="ws-shell">
      <ServicesHeader me={me} organizationName={organizationName} />
      <main className="ws-main">
        <section className="ws-hero">
          <p className="ws-kicker">我的服务</p>
          <h1 className="ws-title">服务与交付</h1>
          <p className="ws-lead">这里只读展示当前组织已购买服务的权威交付状态；价格、订单、支付、退款与权益授予均以 AICourse 及各产品为准，本页不生成订单或权益。</p>
        </section>

        {services.length === 0 ? (
          <section className="ws-empty">
            <h2>暂无服务记录</h2>
            <p>当前组织暂无可展示的服务。开通或购买请以官方渠道为准。</p>
            <a className="btn" href="/workspace">返回工作台</a>
          </section>
        ) : (
          <section className="ws-section" aria-label="服务列表">
            <div className="ws-section-head">
              <h2>全部服务</h2>
              <span className="ws-muted">{services.length} 项</span>
            </div>
            <div className="ws-grid ms-grid">
              {services.map((service) => (
                <article className="ws-app-card ms-card" key={service.serviceId}>
                  <div className="ws-app-top">
                    <span className="ws-app-icon" aria-hidden="true">{service.displayName.slice(0, 1)}</span>
                    <span className={`ws-status ${statusClass(service.status)}`}>{serviceLabel(service)}</span>
                  </div>
                  <h3>{service.displayName}</h3>
                  <dl className="ms-meta">
                    <div>
                      <dt>来源订单</dt>
                      <dd>{service.orderRef || "—"}</dd>
                    </div>
                    <div>
                      <dt>购买时间</dt>
                      <dd>{formatTime(service.purchasedAt)}</dd>
                    </div>
                    <div>
                      <dt>有效期至</dt>
                      <dd>{formatTime(service.expiresAt)}</dd>
                    </div>
                    <div>
                      <dt>套餐版本</dt>
                      <dd>{service.offerId} / {service.offerVersion}</dd>
                    </div>
                  </dl>
                  <ComponentList components={service.components} />
                  <div className="ws-app-foot">
                    <span className="ws-muted">服务 ID：{service.serviceId}</span>
                    <ServiceAction action={service.nextAction} me={me} />
                  </div>
                </article>
              ))}
            </div>
          </section>
        )}
      </main>
      <nav className="ws-bottom-nav" aria-label="工作台底部导航">
        <a href="/workspace">工作台</a>
        <a href="/workspace/growth">我的成长</a>
        <a href="/workspace/services" aria-current="page">我的服务</a>
        <a href="/workspace/works">我的成果</a>
      </nav>
    </div>
  );
}
