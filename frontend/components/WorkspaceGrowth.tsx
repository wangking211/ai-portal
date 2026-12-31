"use client";

import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import type {
  GrowthAction,
  GrowthEvidenceItem,
  GrowthGoal,
  GrowthGrant,
  GrowthOverview,
  GrowthPlan,
  GrowthProfile,
  GrowthRevision,
  GrowthTimelineItem,
} from "@/lib/growth";
import {
  formatWorkTime,
  workCategoryLabel,
  workStateLabel,
} from "@/lib/works";
import type { GrowthWorkItem, GrowthWorksSummary, WorkListing } from "@/lib/works";
import {
  ACTION_KINDS,
  ACTION_PROVIDERS,
  ACTION_STATE_LABELS,
  ACTION_TRANSITIONS,
  EVIDENCE_TYPE_LABELS,
  GOAL_KINDS,
  GOAL_STATUSES,
  GRANT_POLICIES,
  GRANT_SCOPE_LABELS,
  GRANT_TYPES,
  LIFE_STAGES,
  MILESTONE_LEVELS,
  SYNC_SOURCE_NAMES,
  actionStateLabel,
  evidenceStatusLabel,
  evidenceTypeLabel,
  formatGrowthTime,
  growthErrorDetail,
  growthErrorText,
  newIdempotencyKey,
  optionLabel,
  planStateLabel,
  revisionStatusLabel,
  splitList,
  stateLabel,
  syncStatusLabel,
} from "@/lib/growth";

type TabId = "overview" | "profile" | "goals" | "plans" | "timeline" | "evidence" | "reports" | "grants";

const TABS: { id: TabId; label: string }[] = [
  { id: "overview", label: "成长总览" },
  { id: "profile", label: "个人档案" },
  { id: "goals", label: "我的目标" },
  { id: "plans", label: "成长计划" },
  { id: "timeline", label: "成长时间线" },
  { id: "evidence", label: "能力证据" },
  { id: "reports", label: "成长报告" },
  { id: "grants", label: "授权与隐私" },
];

const GRANTEE_LABELS: Record<string, string> = {
  ADVISOR: "成长顾问",
  TEACHER: "教师",
  MENTOR: "项目导师",
};

type ProfileDraft = {
  life_stage: string;
  interests: string;
  self_reported_abilities: string;
  constraints: string;
  target_countries: string;
  target_majors: string;
  birth_year: string;
};

type WriteResult = { ok: true; data: unknown; status: number } | { ok: false; status: number; detail: string };

function draftFromProfile(profile: GrowthProfile): ProfileDraft {
  return {
    life_stage: profile.life_stage || "UNSPECIFIED",
    interests: (profile.interests || []).join("，"),
    self_reported_abilities: (profile.self_reported_abilities || []).join("，"),
    constraints: (profile.constraints || []).join("，"),
    target_countries: (profile.target_countries || []).join("，"),
    target_majors: (profile.target_majors || []).join("，"),
    birth_year: profile.birth_year ? String(profile.birth_year) : "",
  };
}

function tone(value: string): string {
  if (["ok", "ACTIVE", "COMPLETED", "AVAILABLE", "PROPOSED"].includes(value)) return "is-ok";
  if (["not_connected", "DRAFT", "PROPOSED", "unverified", "manual_only"].includes(value)) return "is-muted";
  return "is-warn";
}

function ProgressBar({ value }: { value: number }) {
  const safe = Math.max(0, Math.min(100, Math.round((Number.isFinite(value) ? value : 0) * 100)));
  return (
    <div className="gr-progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={safe}>
      <span style={{ width: `${safe}%` }} />
    </div>
  );
}

function SyncBadges({ status }: { status: Record<string, string> }) {
  return (
    <div className="gr-sync">
      {Object.entries(status).map(([source, state]) => (
        <span className={`gr-badge ${tone(state)}`} key={source}>
          {SYNC_SOURCE_NAMES[source] || source}：{syncStatusLabel(state)}
        </span>
      ))}
    </div>
  );
}

function GrowthWorksPanel() {
  const [summary, setSummary] = useState<GrowthWorksSummary | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "disabled" | "unavailable" | "error">("loading");

  const loadWorks = useCallback(async () => {
    setState("loading");
    try {
      const response = await fetch("/api/me/growth/works", { cache: "no-store", credentials: "same-origin" });
      if (response.status === 404) {
        setSummary(null);
        setState("disabled");
        return;
      }
      if (response.status === 503) {
        setSummary(null);
        setState("unavailable");
        return;
      }
      const payload = (await response.json().catch(() => null)) as GrowthWorksSummary | null;
      if (!response.ok || !payload || !payload.counts) {
        setSummary(null);
        setState("error");
        return;
      }
      setSummary(payload);
      setState("ready");
    } catch {
      setSummary(null);
      setState("error");
    }
  }, []);

  useEffect(() => {
    void loadWorks();
  }, [loadWorks]);

  function workList(items: GrowthWorkItem[], empty: string) {
    if (items.length === 0) return <p className="gr-muted">{empty}</p>;
    return (
      <ul className="gr-works-list">
        {items.map((item) => (
          <li key={item.listingId}>
            {item.state === "published" ? (
              <a href={`/works/${encodeURIComponent(item.slug)}`}>{item.title}</a>
            ) : (
              <a href="/workspace/works#works-list">{item.title}</a>
            )}
            <span className="gr-muted">
              {workCategoryLabel(item.category)} · {workStateLabel(item.state)} · 版本 {item.revisionId} · 更新 {formatWorkTime(item.updatedAt)}
            </span>
          </li>
        ))}
      </ul>
    );
  }

  return (
    <section className="gr-section" aria-labelledby="growth-works-title">
      <div className="gr-section-head">
        <h2 id="growth-works-title">作品成果</h2>
        <a className="gr-inline-link" href="/workspace/works">
          查看作品中心
        </a>
      </div>
      {state === "loading" ? <p className="gr-muted">正在读取作品成果…</p> : null}
      {state === "disabled" ? (
        <div className="gr-empty">
          <p>作品中心当前未启用（功能开关默认关闭），未展示任何缓存或示例作品。</p>
          <a className="btn" href="/workspace">返回工作台</a>
        </div>
      ) : null}
      {state === "unavailable" || state === "error" ? (
        <div className="gr-empty" role="alert">
          <p>作品来源暂不可用，未展示缓存作品；成长数据仍来自 Career 独立读取。</p>
          <button className="btn" type="button" onClick={() => void loadWorks()}>
            重试读取作品
          </button>
        </div>
      ) : null}
      {state === "ready" && summary ? (
        <>
          <div className="gr-works-summary">
            <span className="gr-badge is-ok">已发布 {summary.counts.published}</span>
            <span className="gr-badge is-muted">草稿/待完善 {summary.counts.needs_attention}</span>
            <span className="gr-badge is-muted">审核中 {summary.counts.reviewing}</span>
            {summary.counts.source_denied > 0 ? (
              <span className="gr-badge is-warn">授权失效 {summary.counts.source_denied}</span>
            ) : null}
            <a className="gr-inline-link" href="/workspace/works">
              查看全部 ({summary.counts.total})
            </a>
          </div>
          {summary.counts.total === 0 ? (
            <div className="gr-empty">
              {summary.counts.source_denied > 0 ? (
                <>
                  <p>有 {summary.counts.source_denied} 项作品因源授权失效或 revision/digest 不匹配未在此展示，请前往作品中心核验并处理。</p>
                  <a className="btn" href="/workspace/works#works-list">
                    前往作品中心处理
                  </a>
                </>
              ) : (
                <>
                  <p>还没有作品成果。可以从 AICourse 课程作业或实训项目导入已授权成果，创建展示草稿并提交审核。</p>
                  <a className="btn" href="/workspace/works#import-work">
                    前往作品中心导入
                  </a>
                </>
              )}
            </div>
          ) : (
            <div className="gr-works-grid">
              <div>
                <h3>精选作品</h3>
                {workList(summary.featured, "暂无已发布代表作品。")}
              </div>
              <div>
                <h3>最近更新</h3>
                {workList(summary.recent, "暂无最近更新。")}
              </div>
              <div>
                <h3>待完善</h3>
                {workList(summary.incomplete, "暂无待完善的草稿或被退回作品。")}
              </div>
            </div>
          )}
        </>
      ) : null}
    </section>
  );
}

function OverviewPanel({
  overview,
  loading,
  fatal,
  onRetry,
  onTab,
}: {
  overview: GrowthOverview | null;
  loading: boolean;
  fatal: string;
  onRetry: () => void;
  onTab: (tab: TabId) => void;
}) {
  if (loading) return <p className="gr-muted">正在读取成长总览…</p>;
  if (!overview) {
    return (
      <>
        <section className="ws-empty gr-error-panel" role="alert">
          <h2>成长数据暂不可用</h2>
          <p>{fatal || "成长数据源暂不可用，未显示虚假的空进度。"}</p>
          <div className="gr-actions">
            <button className="btn" type="button" onClick={onRetry}>重试</button>
            <a href="/auth/login?return_to=/workspace/growth">重新登录</a>
          </div>
        </section>
        <GrowthWorksPanel />
      </>
    );
  }
  const plan = overview.active_plans[0];
  return (
    <>
      <div className="gr-stat-grid">
        <article className="gr-stat"><span>档案完整度</span><strong>{Math.round(overview.profile_completion * 100)}%</strong><button type="button" onClick={() => onTab("profile")}>完善档案</button></article>
        <article className="gr-stat"><span>进行中目标</span><strong>{overview.active_goals.length}</strong><button type="button" onClick={() => onTab("goals")}>管理目标</button></article>
        <article className="gr-stat"><span>进行中计划</span><strong>{overview.active_plans.length}</strong><button type="button" onClick={() => onTab("plans")}>查看计划</button></article>
        <article className="gr-stat"><span>能力证据</span><strong>{overview.evidence_summary.total}</strong><span className="gr-stat-note">自我申报 {overview.evidence_summary.self_reported} · 官方认证 {overview.evidence_summary.official}</span><button type="button" onClick={() => onTab("evidence")}>查看证据</button></article>
      </div>
      <section className="gr-section">
        <div className="gr-section-head"><h2>来源同步状态</h2><span className="gr-muted">未接入或未验证来源按真实状态显示，不伪装为 0%</span></div>
        <SyncBadges status={overview.sync_status} />
      </section>
      <GrowthWorksPanel />
      <div className="gr-two-col">
        <section className="gr-section">
          <div className="gr-section-head"><h2>当前成长计划</h2>{plan ? <button type="button" className="gr-link" onClick={() => onTab("plans")}>全部计划</button> : null}</div>
          {plan ? (
            <article className="gr-card">
              <div className="gr-card-head"><h3>{plan.title}</h3><span className={`gr-badge ${tone(plan.state)}`}>{planStateLabel(plan.state)}</span></div>
              <p>{plan.goal || "尚未填写计划目标。"}</p>
              <ProgressBar value={plan.progress?.completion || 0} />
              <p className="gr-muted">行动 {plan.progress?.actions_completed || 0}/{plan.progress?.actions_total || 0} · 最新修订 {plan.latest_revision_status ? revisionStatusLabel(plan.latest_revision_status) : "无"}</p>
            </article>
          ) : (
            <div className="gr-empty"><p>还没有进行中的成长计划。CP-GROWTH 的计划由修订产生，确认后生效。</p><button type="button" className="btn" onClick={() => onTab("plans")}>创建成长计划</button></div>
          )}
        </section>
        <section className="gr-section">
          <div className="gr-section-head"><h2>下一步行动</h2><span className="gr-muted">最多 5 项</span></div>
          {overview.pending_actions.length ? (
            <ul className="gr-list">
              {overview.pending_actions.map((action) => (
                <li key={`${action.plan_id}-${action.action_id}`} className="gr-list-item">
                  <div className="gr-card-head"><strong>{action.title}</strong><span className={`gr-badge ${tone(action.state)}`}>{actionStateLabel(action.state)}</span></div>
                  <p className="gr-muted">{action.plan_title} · {action.kind || "TASK"} / {action.provider || "MANUAL"}{action.due_date ? ` · 截止 ${formatGrowthTime(action.due_date)}` : ""}</p>
                </li>
              ))}
            </ul>
          ) : (
            <div className="gr-empty"><p>当前没有待处理行动。可以在已生效计划中推进行动状态。</p></div>
          )}
        </section>
      </div>
      <section className="gr-section">
        <div className="gr-section-head"><h2>最近进展</h2><button type="button" className="gr-link" onClick={() => onTab("timeline")}>完整时间线</button></div>
        {overview.recent_events.length ? (
          <ul className="gr-timeline">
            {overview.recent_events.map((event) => (
              <li key={event.id}>
                <div className="gr-card-head"><strong>{event.title}</strong><span className={`gr-badge ${event.verified ? "is-ok" : "is-muted"}`}>{event.source === "works" ? "Portal 审计记录" : event.verified ? "来源已验证" : "自我申报"}</span></div>
                <p className="gr-muted">{event.detail} · {formatGrowthTime(event.occurred_at)}</p>
              </li>
            ))}
          </ul>
        ) : (
          <div className="gr-empty"><p>还没有成长动态。完善档案、创建目标或计划后会出现在这里。</p></div>
        )}
      </section>
    </>
  );
}

function ActionCard({
  action,
  planActive,
  busy,
  works,
  onProgress,
  onBind,
}: {
  action: GrowthAction;
  planActive: boolean;
  busy: boolean;
  works: WorkListing[];
  onProgress: (action: GrowthAction, payload: Record<string, unknown>) => void;
  onBind: (action: GrowthAction, work: WorkListing) => void;
}) {
  const nextStates = ACTION_TRANSITIONS[action.state] || [];
  return (
    <article className="gr-milestone">
      <div className="gr-card-head">
        <h5>{action.title}</h5>
        <span className={`gr-badge ${tone(action.state)}`}>{actionStateLabel(action.state)}</span>
      </div>
      <p className="gr-muted">{action.kind} · {action.provider}{action.due_date ? ` · 截止 ${formatGrowthTime(action.due_date)}` : ""}{action.check_in ? ` · 记录：${action.check_in}` : ""}</p>
      {action.details ? <p>{action.details}</p> : null}
      {action.resource_ref ? <p className="gr-muted">来源引用：{action.resource_ref}{action.resource_grant_ref ? ` · 授权 ${action.resource_grant_ref}` : ""}</p> : null}
      {action.bindings?.length ? (
        <div className="gr-binding-list">
          {action.bindings.map((binding) => (
            <p key={binding.id} className="gr-muted">
              资源绑定：{binding.provider} · {binding.resource_ref} · {binding.status} · {binding.verification || "未标注验证"}
            </p>
          ))}
        </div>
      ) : null}
      {planActive ? (
        <>
          <div className="gr-inline-form">
            <label>行动状态
              <select
                value={action.state}
                disabled={busy || nextStates.length === 0}
                onChange={(event) => onProgress(action, { state: event.target.value })}
              >
                <option value={action.state}>{ACTION_STATE_LABELS[action.state] || action.state}</option>
                {nextStates.map((state) => <option key={state} value={state}>{ACTION_STATE_LABELS[state] || state}</option>)}
              </select>
            </label>
            <span className="gr-muted">版本 v{action.version}</span>
          </div>
          <details className="gr-reflect">
            <summary>记录进展 / 复盘（check-in）</summary>
            <form onSubmit={(event) => { event.preventDefault(); const data = new FormData(event.currentTarget); onProgress(action, { state: action.state, check_in: String(data.get("check_in") || "") }); }}>
              <label>进展记录<textarea name="check_in" defaultValue={action.check_in || ""} rows={2} maxLength={2000} /></label>
              <button type="submit" className="gr-link" disabled={busy}>保存记录</button>
            </form>
          </details>
          <details className="gr-reflect">
            <summary>引用作品（source_ref）</summary>
            {works.length === 0 ? (
              <p className="gr-muted">暂无可引用的已发布作品；作品发布且来源可核验后才会出现在这里。</p>
            ) : (
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  const data = new FormData(event.currentTarget);
                  const selected = works.find((item) => item.listingId === String(data.get("work") || ""));
                  if (selected) onBind(action, selected);
                }}
              >
                <label>
                  已发布作品
                  <select name="work" required>
                    {works.map((work) => (
                      <option key={work.listingId} value={work.listingId}>
                        {work.title} · revision {work.revisionId}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="gr-check">
                  <input type="checkbox" name="confirm" required />
                  <span>我确认将该作品引用到当前行动（人工确认，仅保存 source_ref，不代表来源验证）</span>
                </label>
                <button type="submit" className="gr-link" disabled={busy}>保存作品引用</button>
              </form>
            )}
          </details>
        </>
      ) : <p className="gr-muted">计划确认生效后才能更新行动状态。</p>}
    </article>
  );
}

export function WorkspaceGrowth({ csrfToken }: { csrfToken: string }) {
  const [tab, setTab] = useState<TabId>("overview");
  const [overview, setOverview] = useState<GrowthOverview | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(true);
  const [fatal, setFatal] = useState("");
  const [profile, setProfile] = useState<GrowthProfile | null>(null);
  const [profileDraft, setProfileDraft] = useState<ProfileDraft | null>(null);
  const [goals, setGoals] = useState<GrowthGoal[] | null>(null);
  const [plans, setPlans] = useState<GrowthPlan[] | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState("");
  const [planDetail, setPlanDetail] = useState<GrowthPlan | null>(null);
  const [timeline, setTimeline] = useState<GrowthTimelineItem[] | null>(null);
  const [timelineSource, setTimelineSource] = useState("all");
  const [evidence, setEvidence] = useState<GrowthEvidenceItem[] | null>(null);
  const [grants, setGrants] = useState<GrowthGrant[] | null>(null);
  const [bindableWorks, setBindableWorks] = useState<WorkListing[]>([]);
  const [bindableNote, setBindableNote] = useState("");
  const [grantType, setGrantType] = useState("ADVISOR");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const fail = useCallback((status: number, detail: string, fallback?: string) => {
    setNotice("");
    setError(growthErrorText(status, detail, fallback));
  }, []);
  const succeed = useCallback((message: string) => {
    setError("");
    setNotice(message);
  }, []);

  const loadOverview = useCallback(async (spinner = true) => {
    if (spinner) setOverviewLoading(true);
    try {
      const response = await fetch("/api/me/growth/overview", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as GrowthOverview | null;
      if (!response.ok || !payload) {
        setOverview(null);
        setFatal(growthErrorText(response.status, growthErrorDetail(payload)));
        return;
      }
      setOverview(payload);
      setFatal("");
    } catch {
      setOverview(null);
      setFatal(growthErrorText(0, ""));
    } finally {
      if (spinner) setOverviewLoading(false);
    }
  }, []);

  const loadProfile = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/profile", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as GrowthProfile | null;
      if (!response.ok || !payload) return fail(response.status, growthErrorDetail(payload));
      setProfile(payload);
      setProfileDraft(draftFromProfile(payload));
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadGoals = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/goals", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthGoal[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) return fail(response.status, growthErrorDetail(payload));
      setGoals(payload.items);
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadPlans = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/plans", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthPlan[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) return fail(response.status, growthErrorDetail(payload));
      setPlans(payload.items);
      setSelectedPlanId((current) => (payload.items?.some((item) => item.id === current) ? current : payload.items?.[0]?.id || ""));
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadBindableWorks = useCallback(async () => {
    try {
      const response = await fetch("/api/workspace/works", { cache: "no-store", credentials: "same-origin" });
      if (!response.ok) {
        setBindableWorks([]);
        setBindableNote(response.status === 404 ? "作品中心当前未启用，无法选择作品引用。" : "作品来源暂不可用，未展示可引用作品。");
        return;
      }
      const payload = (await response.json().catch(() => null)) as { items?: WorkListing[]; sourceStatus?: string } | null;
      if (payload?.sourceStatus !== "AVAILABLE") {
        setBindableWorks([]);
        setBindableNote("作品来源暂不可用，未展示可引用作品。");
        return;
      }
      const published = (payload?.items || []).filter((item) => item.state === "published" && item.sourceStatus === "AVAILABLE");
      setBindableWorks(published);
      setBindableNote(published.length ? "" : "暂无可引用的已发布作品；发布前不会自动引用或验证。");
    } catch {
      setBindableWorks([]);
      setBindableNote("网络不可用，无法读取可引用作品。");
    }
  }, []);

  const loadPlanDetail = useCallback(async (planId: string) => {
    if (!planId) {
      setPlanDetail(null);
      return;
    }
    try {
      const response = await fetch(`/api/me/growth/plans/${planId}`, { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as GrowthPlan | null;
      if (!response.ok || !payload) return fail(response.status, growthErrorDetail(payload));
      setPlanDetail(payload);
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadTimeline = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/timeline", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthTimelineItem[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) return fail(response.status, growthErrorDetail(payload));
      setTimeline(payload.items);
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadEvidence = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/evidence", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthEvidenceItem[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) return fail(response.status, growthErrorDetail(payload));
      setEvidence(payload.items);
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadGrants = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/grants", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthGrant[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) return fail(response.status, growthErrorDetail(payload));
      setGrants(payload.items);
    } catch {
      fail(0, "");
    }
  }, [fail]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    if (tab === "profile") void loadProfile();
    if (tab === "goals") void loadGoals();
    if (tab === "plans") {
      void loadPlans();
      void loadBindableWorks();
    }
    if (tab === "timeline") void loadTimeline();
    if (tab === "evidence") void loadEvidence();
    if (tab === "grants") void loadGrants();
  }, [tab, loadProfile, loadGoals, loadPlans, loadBindableWorks, loadTimeline, loadEvidence, loadGrants]);

  useEffect(() => {
    if (tab === "plans" && selectedPlanId) void loadPlanDetail(selectedPlanId);
  }, [tab, selectedPlanId, loadPlanDetail]);

  async function write(method: string, path: string, body?: unknown, options?: { ifMatch?: string; idempotencyKey?: string }): Promise<WriteResult> {
    const headers: Record<string, string> = { "X-CSRF-Token": csrfToken };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (options?.ifMatch) headers["If-Match"] = options.ifMatch;
    if (options?.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
    try {
      const response = await fetch(path, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined, cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as unknown;
      if (!response.ok) return { ok: false, status: response.status, detail: growthErrorDetail(payload) };
      return { ok: true, data: payload, status: response.status };
    } catch {
      return { ok: false, status: 0, detail: "" };
    }
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile || !profileDraft) return;
    const year = Number(profileDraft.birth_year);
    const birthYear = Number.isInteger(year) && year >= 1900 ? year : null;
    const payload = {
      life_stage: profileDraft.life_stage || "UNSPECIFIED",
      interests: splitList(profileDraft.interests),
      self_reported_abilities: splitList(profileDraft.self_reported_abilities),
      constraints: splitList(profileDraft.constraints),
      target_countries: splitList(profileDraft.target_countries),
      target_majors: splitList(profileDraft.target_majors),
      birth_year: birthYear,
    };
    setBusy("profile");
    const options = profile.version > 0 && profile.exists ? { ifMatch: `"${profile.version}"` } : {};
    const result = await write("PATCH", "/api/me/growth/profile", payload, options);
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed("成长档案已保存。");
    await Promise.all([loadProfile(), loadOverview(false)]);
  }

  async function createGoal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy("goal-create");
    const result = await write("POST", "/api/me/growth/goals", {
      title: String(data.get("title") || "").trim(),
      kind: String(data.get("kind") || "SKILL_GROWTH"),
      status: String(data.get("status") || "ACTIVE"),
      start_date: String(data.get("start_date") || "") || null,
      end_date: String(data.get("end_date") || "") || null,
      alternative: String(data.get("alternative") || "").trim(),
      source: "SELF",
    }, { idempotencyKey: newIdempotencyKey() });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    form.reset();
    succeed("成长目标已创建。");
    await Promise.all([loadGoals(), loadOverview(false)]);
  }

  async function changeGoalStatus(goal: GrowthGoal, status: string) {
    setBusy(`goal-${goal.id}`);
    const result = await write("PATCH", `/api/me/growth/goals/${goal.id}`, { status }, { ifMatch: `"${goal.version}"` });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed("目标状态已更新。");
    await Promise.all([loadGoals(), loadOverview(false)]);
  }

  async function createPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const milestoneTitle = String(data.get("milestone_title") || "").trim();
    const actionTitle = String(data.get("action_title") || "").trim();
    const actionDue = String(data.get("action_due_date") || "");
    const milestoneKey = milestoneTitle ? "m1" : null;
    const body: Record<string, unknown> = {
      title: String(data.get("title") || "").trim(),
      goal: String(data.get("goal") || "").trim(),
      goal_id: String(data.get("goal_id") || "") || null,
      target_role_label: String(data.get("target_role_label") || "").trim() || null,
      horizon_start: String(data.get("horizon_start") || "") || null,
      horizon_end: String(data.get("horizon_end") || "") || null,
      milestones: milestoneTitle ? [{
        milestone_key: "m1",
        title: milestoneTitle,
        outcome: String(data.get("milestone_outcome") || "").trim(),
        level: String(data.get("milestone_level") || "MONTH"),
        start_date: String(data.get("milestone_start") || "") || null,
        end_date: String(data.get("milestone_end") || "") || null,
      }] : [],
      actions: [{
        title: actionTitle,
        details: String(data.get("action_details") || "").trim(),
        kind: String(data.get("action_kind") || "TASK"),
        provider: String(data.get("action_provider") || "MANUAL"),
        due_date: actionDue ? `${actionDue}T00:00:00+00:00` : null,
        milestone_key: milestoneKey,
      }],
    };
    setBusy("plan-create");
    const result = await write("POST", "/api/me/growth/plans", body, { idempotencyKey: newIdempotencyKey() });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    form.reset();
    const created = result.data as GrowthPlan;
    if (created?.id) setSelectedPlanId(created.id);
    succeed("成长计划已创建为草稿修订，请提交并确认生效。");
    await Promise.all([loadPlans(), loadGoals(), loadOverview(false)]);
  }

  async function revisionAction(plan: GrowthPlan, revision: GrowthRevision, action: "submit" | "accept" | "reject") {
    setBusy(`revision-${action}`);
    const options = action === "accept" ? { ifMatch: `"${revision.version}"`, idempotencyKey: newIdempotencyKey() } : undefined;
    const result = await write("POST", `/api/me/growth/revisions/${revision.id}/${action}`, undefined, options);
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed(action === "submit" ? "修订已提交待确认。" : action === "accept" ? "修订已生效，计划已激活。" : "修订已拒绝。");
    await Promise.all([loadPlanDetail(plan.id), loadPlans(), loadOverview(false)]);
  }

  async function progressAction(plan: GrowthPlan, action: GrowthAction, payload: Record<string, unknown>) {
    setBusy(`action-${action.id}`);
    const result = await write("PATCH", `/api/me/growth/actions/${action.id}`, payload, { ifMatch: `"${action.version}"` });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed("行动进展已更新。");
    await Promise.all([loadPlanDetail(plan.id), loadPlans(), loadOverview(false)]);
  }

  async function bindWork(plan: GrowthPlan, action: GrowthAction, work: WorkListing) {
    setBusy(`bind-${action.id}`);
    const result = await write(
      "POST",
      `/api/me/growth/actions/${action.id}/bindings`,
      {
        provider: "MANUAL",
        resource_ref: `portal-work:${work.listingId}:revision:${work.revisionId}`,
        confirmed: true,
      },
      { idempotencyKey: newIdempotencyKey() },
    );
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed("已保存作品引用（人工确认，仅保存 source_ref，不代表来源验证）。");
    await Promise.all([loadPlanDetail(plan.id), loadOverview(false)]);
  }

  async function createGrant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const policy = GRANT_POLICIES[String(data.get("grantee_type") || "ADVISOR")] || GRANT_POLICIES.ADVISOR;
    const scopes = data.getAll("scopes").map((item) => String(item));
    if (scopes.length === 0) return fail(422, "", "请至少选择一项授权范围。");
    const days = Number(String(data.get("expiry_days") || "30"));
    const body = {
      grantee_type: String(data.get("grantee_type") || "ADVISOR"),
      grantee_ref: String(data.get("grantee_ref") || "").trim(),
      purpose: policy.purpose,
      scopes,
      expires_at: new Date(Date.now() + days * 86400000).toISOString(),
      verification_ref: String(data.get("verification_ref") || "").trim() || null,
      crosswalk_ref: null,
    };
    setBusy("grant-create");
    const result = await write("POST", "/api/me/growth/grants", body, { idempotencyKey: newIdempotencyKey() });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    form.reset();
    succeed("授权已创建。");
    await loadGrants();
  }

  async function revokeGrant(grant: GrowthGrant) {
    setBusy(`grant-${grant.id}`);
    const result = await write("POST", `/api/me/growth/grants/${grant.id}/revoke`);
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed("授权已撤销，相关证据与绑定将同步失效。");
    await Promise.all([loadGrants(), loadEvidence(), loadOverview(false)]);
  }

  const selectedPlan = planDetail || (plans || []).find((plan) => plan.id === selectedPlanId) || null;
  const filteredTimeline = (timeline || []).filter((item) => timelineSource === "all" || item.source === timelineSource);
  const grantPolicy = GRANT_POLICIES[grantType] || GRANT_POLICIES.ADVISOR;

  return (
    <div className="gr-shell">
      <nav className="gr-tabs" aria-label="我的成长导航">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={tab === item.id ? "is-active" : ""}
            aria-current={tab === item.id ? "page" : undefined}
            onClick={() => { setError(""); setNotice(""); setTab(item.id); }}
          >
            {item.label}
          </button>
        ))}
        <a className="gr-tab-link" href="/workspace/works">
          作品中心
        </a>
      </nav>
      {error ? <p className="gr-alert" role="alert">{error}</p> : null}
      {notice ? <p className="gr-notice" role="status">{notice}</p> : null}

      {tab === "overview" ? <OverviewPanel overview={overview} loading={overviewLoading} fatal={fatal} onRetry={() => void loadOverview()} onTab={setTab} /> : null}

      {tab === "profile" ? (
        <section>
          <div className="gr-section-head"><h2>个人成长档案</h2><span className="gr-muted">由 Career CP-GROWTH 保存；仅本人可见，不自动公开或用于匹配</span></div>
          {!profileDraft || !profile ? <div className="gr-empty"><p>正在读取档案…</p></div> : (
            <form className="gr-form" onSubmit={(event) => void saveProfile(event)}>
              {profile.is_minor === true || profile.guardian_required ? (
                <p className="gr-alert" role="status">当前档案年龄未知或为未成年人：按 CP-GROWTH 规则默认需要监护人确认。</p>
              ) : null}
              <div className="gr-form-grid">
                <label>成长阶段
                  <select value={profileDraft.life_stage} onChange={(event) => setProfileDraft({ ...profileDraft, life_stage: event.target.value })}>
                    {LIFE_STAGES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </label>
                <label>出生年份（可选，用于适龄资源过滤）<input value={profileDraft.birth_year} inputMode="numeric" maxLength={4} onChange={(event) => setProfileDraft({ ...profileDraft, birth_year: event.target.value })} /></label>
              </div>
              <label>兴趣方向（逗号分隔）<input value={profileDraft.interests} maxLength={600} onChange={(event) => setProfileDraft({ ...profileDraft, interests: event.target.value })} /></label>
              <label>自我申报能力（逗号分隔；不代表已认证）<input value={profileDraft.self_reported_abilities} maxLength={600} onChange={(event) => setProfileDraft({ ...profileDraft, self_reported_abilities: event.target.value })} /></label>
              <div className="gr-form-grid">
                <label>约束条件<input value={profileDraft.constraints} placeholder="例如：每周可投入 4 小时" onChange={(event) => setProfileDraft({ ...profileDraft, constraints: event.target.value })} /></label>
                <label>目标国家/地区<input value={profileDraft.target_countries} onChange={(event) => setProfileDraft({ ...profileDraft, target_countries: event.target.value })} /></label>
              </div>
              <label>目标专业/方向<input value={profileDraft.target_majors} onChange={(event) => setProfileDraft({ ...profileDraft, target_majors: event.target.value })} /></label>
              <div className="gr-actions">
                <button className="btn" type="submit" disabled={Boolean(busy)}>{busy === "profile" ? "保存中…" : "保存档案"}</button>
                <span className="gr-muted">{profile.exists ? `当前版本 v${profile.version}，保存时使用 If-Match` : "尚未建档，首次保存会创建成长档案"}</span>
              </div>
            </form>
          )}
        </section>
      ) : null}

      {tab === "goals" ? (
        <section>
          <div className="gr-section-head"><h2>我的成长目标</h2><span className="gr-muted">目标由用户确认；每次变更由 Career 记录审计与版本</span></div>
          <form className="gr-form gr-create" onSubmit={(event) => void createGoal(event)}>
            <div className="gr-form-grid gr-form-grid-3">
              <label>目标类型<select name="kind" defaultValue="SKILL_GROWTH">{GOAL_KINDS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
              <label>初始状态<select name="status" defaultValue="ACTIVE">{GOAL_STATUSES.slice(0, 4).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
              <label>目标标题<input name="title" required minLength={2} maxLength={160} /></label>
              <label>开始日期<input name="start_date" type="date" /></label>
              <label>结束日期<input name="end_date" type="date" /></label>
              <label>备选方案（可选）<input name="alternative" maxLength={500} /></label>
            </div>
            <button className="btn" type="submit" disabled={Boolean(busy)}>{busy === "goal-create" ? "创建中…" : "创建目标"}</button>
          </form>
          {!goals ? <p className="gr-muted">正在读取目标…</p> : goals.length === 0 ? (
            <div className="gr-empty"><p>还没有成长目标。可以先写下一个你愿意持续投入的方向。</p></div>
          ) : (
            <div className="gr-card-grid">
              {goals.map((goal) => (
                <article className="gr-card" key={goal.id}>
                  <div className="gr-card-head"><h3>{goal.title}</h3><span className={`gr-badge ${tone(goal.status)}`}>{stateLabel(goal.status)}</span></div>
                  <p>{goal.alternative || "暂无备选方案。"}</p>
                  <p className="gr-muted">类型 {optionLabel(GOAL_KINDS, goal.kind)} · 时间 {goal.start_date || "未设置"} 至 {goal.end_date || "未设置"} · 来源 {goal.source} · v{goal.version}</p>
                  <div className="gr-inline-form">
                    <label>状态
                      <select value={goal.status} disabled={Boolean(busy)} onChange={(event) => void changeGoalStatus(goal, event.target.value)}>
                        {GOAL_STATUSES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                      </select>
                    </label>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      ) : null}

      {tab === "plans" ? (
        <section>
          <div className="gr-section-head"><h2>成长计划</h2><span className="gr-muted">CP-GROWTH 多年方案：里程碑 + 行动 + 修订确认；行动来源只保存引用</span></div>
          <form className="gr-form gr-create" onSubmit={(event) => void createPlan(event)}>
            <div className="gr-form-grid">
              <label>计划标题<input name="title" required minLength={2} maxLength={160} /></label>
              <label>关联目标<select name="goal_id" defaultValue=""><option value="">不关联目标</option>{(goals || []).filter((goal) => goal.status !== "ARCHIVED").map((goal) => <option key={goal.id} value={goal.id}>{goal.title}</option>)}</select></label>
              <label>目标角色标签（可选）<input name="target_role_label" maxLength={160} /></label>
              <label>计划目标说明<input name="goal" required minLength={4} maxLength={2000} /></label>
              <label>规划开始日期<input name="horizon_start" type="date" /></label>
              <label>规划结束日期<input name="horizon_end" type="date" /></label>
            </div>
            <fieldset className="gr-fieldset">
              <legend>首个里程碑（可选）</legend>
              <div className="gr-form-grid gr-form-grid-4">
                <label>里程碑标题<input name="milestone_title" maxLength={160} /></label>
                <label>层级<select name="milestone_level" defaultValue="MONTH">{MILESTONE_LEVELS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
                <label>开始日期<input name="milestone_start" type="date" /></label>
                <label>结束日期<input name="milestone_end" type="date" /></label>
              </div>
              <label>预期成果<input name="milestone_outcome" maxLength={1000} /></label>
            </fieldset>
            <fieldset className="gr-fieldset">
              <legend>首个行动（至少 1 项，来源为手动记录）</legend>
              <div className="gr-form-grid gr-form-grid-4">
                <label>行动标题<input name="action_title" required minLength={2} maxLength={160} /></label>
                <label>类型<select name="action_kind" defaultValue="TASK">{ACTION_KINDS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
                <label>提供方<select name="action_provider" defaultValue="MANUAL">{ACTION_PROVIDERS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
                <label>截止日期<input name="action_due_date" type="date" /></label>
              </div>
              <label>行动说明<input name="action_details" maxLength={2000} /></label>
            </fieldset>
            <button className="btn" type="submit" disabled={Boolean(busy)}>{busy === "plan-create" ? "创建中…" : "创建成长计划"}</button>
          </form>
          {!plans ? <p className="gr-muted">正在读取计划…</p> : plans.length === 0 ? (
            <div className="gr-empty"><p>还没有成长计划。创建一个草稿修订后提交并确认生效。</p></div>
          ) : (
            <div className="gr-plan-layout">
              <div className="gr-plan-list">
                {plans.map((plan) => (
                  <button key={plan.id} type="button" className={`gr-plan-pick ${plan.id === selectedPlanId ? "is-active" : ""}`} onClick={() => setSelectedPlanId(plan.id)}>
                    <strong>{plan.title}</strong>
                    <span className="gr-muted">{planStateLabel(plan.state)} · 最新修订 {plan.latest_revision_status ? revisionStatusLabel(plan.latest_revision_status) : "无"}</span>
                  </button>
                ))}
              </div>
              {selectedPlan ? (() => {
                const revisions = selectedPlan.revisions || [];
                const latest = revisions.find((item) => item.id === selectedPlan.latest_revision_id) || revisions[revisions.length - 1] || null;
                const active = revisions.find((item) => item.id === selectedPlan.active_revision_id) || null;
                const displayRevision = active || latest;
                const planActive = selectedPlan.state === "ACTIVE" && Boolean(selectedPlan.active_revision_id);
                return (
                  <div className="gr-plan-detail">
                    <div className="gr-card-head"><h3>{selectedPlan.title}</h3><span className={`gr-badge ${tone(selectedPlan.state)}`}>{planStateLabel(selectedPlan.state)}</span></div>
                    <p>{selectedPlan.goal || "暂无计划目标说明。"}</p>
                    <p className="gr-muted">类型 {selectedPlan.kind} · 最新修订 {selectedPlan.latest_revision_status ? revisionStatusLabel(selectedPlan.latest_revision_status) : "无"} · 已生效修订 {active ? `#${active.revision_number}` : "无"}</p>

                    {latest ? (
                      <div className="gr-milestone">
                        <div className="gr-card-head"><h4>最新修订 #{latest.revision_number}</h4><span className={`gr-badge ${tone(latest.status)}`}>{revisionStatusLabel(latest.status)}</span></div>
                        <p className="gr-muted">规划周期 {latest.horizon_start || "未设置"} 至 {latest.horizon_end || "未设置"} · 修订版本 v{latest.version}</p>
                        {latest.status === "DRAFT" ? <button className="btn" type="button" disabled={Boolean(busy)} onClick={() => void revisionAction(selectedPlan, latest, "submit")}>提交确认</button> : null}
                        {latest.status === "REVIEW" ? (
                          <div className="gr-actions">
                            <button className="btn" type="button" disabled={Boolean(busy)} onClick={() => void revisionAction(selectedPlan, latest, "accept")}>确认生效</button>
                            <button type="button" className="gr-link danger" disabled={Boolean(busy)} onClick={() => void revisionAction(selectedPlan, latest, "reject")}>拒绝修订</button>
                          </div>
                        ) : null}
                        {latest.status === "REJECTED" || latest.status === "SUPERSEDED" || latest.status === "ACTIVE" ? <p className="gr-muted">该修订当前为 {revisionStatusLabel(latest.status)}。</p> : null}
                      </div>
                    ) : <p className="gr-muted">暂无修订记录。</p>}

                    {displayRevision ? (
                      <>
                        <div className="gr-phase">
                          <h4>{planActive ? "已生效计划里程碑" : "最新修订里程碑"}</h4>
                          {displayRevision.milestones.length === 0 ? <p className="gr-muted">暂无里程碑。</p> : displayRevision.milestones.map((milestone) => (
                            <div className="gr-milestone" key={milestone.id}>
                              <div className="gr-card-head"><h5>{milestone.title}</h5><span className="gr-badge is-muted">{optionLabel(MILESTONE_LEVELS, milestone.level)}</span></div>
                              <p>{milestone.outcome || "暂无预期成果说明。"}</p>
                              <p className="gr-muted">{milestone.milestone_key ? `标识 ${milestone.milestone_key} · ` : ""}{milestone.start_date || "未设置"} 至 {milestone.end_date || "未设置"}</p>
                            </div>
                          ))}
                        </div>
                        <div className="gr-phase">
                          <h4>{planActive ? "可更新行动" : "修订中的行动"}</h4>
                          {planActive && bindableNote ? <p className="gr-muted">{bindableNote}</p> : null}
                          {displayRevision.actions.length === 0 ? <p className="gr-muted">暂无行动。</p> : displayRevision.actions.map((action) => (
                            <ActionCard
                              key={action.id}
                              action={action}
                              planActive={planActive}
                              busy={Boolean(busy)}
                              works={bindableWorks}
                              onProgress={(item, payload) => void progressAction(selectedPlan, item, payload)}
                              onBind={(item, work) => void bindWork(selectedPlan, item, work)}
                            />
                          ))}
                        </div>
                      </>
                    ) : null}
                    <p className="gr-muted">计划来源引用：{selectedPlan.source_refs.length ? selectedPlan.source_refs.join("、") : "无"}</p>
                  </div>
                );
              })() : null}
            </div>
          )}
        </section>
      ) : null}

      {tab === "timeline" ? (
        <section>
          <div className="gr-section-head"><h2>成长时间线</h2><span className="gr-muted">由 Portal BFF 聚合 Career 已授权目标、计划、行动与能力证据</span></div>
          <div className="gr-filters">
            <label>来源筛选
              <select value={timelineSource} onChange={(event) => setTimelineSource(event.target.value)}>
                <option value="all">全部来源</option>
                <option value="career">Career 目标/计划/行动</option>
                <option value="assessment">Assessment 测评</option>
                <option value="aicourse">AICourse 学习</option>
                <option value="deeptutor">DeepTutor 辅导</option>
                <option value="works">作品中心</option>
              </select>
            </label>
          </div>
          {!timeline ? <p className="gr-muted">正在读取时间线…</p> : filteredTimeline.length === 0 ? (
            <div className="gr-empty"><p>该筛选下暂无记录。AICourse/DeepTutor 证据只有在 Career 收到经授权事件后才会出现。</p></div>
          ) : (
            <ul className="gr-timeline">
              {filteredTimeline.map((item) => (
                <li key={item.id}>
                  <div className="gr-card-head"><strong>{item.title}</strong><span className={`gr-badge ${item.verified ? "is-ok" : "is-muted"}`}>{SYNC_SOURCE_NAMES[item.source] || item.source} · {item.source === "works" ? "Portal 审计记录" : item.verified ? "来源已验证" : "自我申报"}</span></div>
                  <p>{item.detail}</p>
                  <p className="gr-muted">{formatGrowthTime(item.occurred_at)} · 来源引用 {item.source_ref}</p>
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : null}

      {tab === "evidence" ? (
        <section>
          <div className="gr-section-head"><h2>能力证据</h2><span className="gr-muted">来自 CP-GROWTH；不包含原始回答、分数、聊天全文或附件</span></div>
          {!evidence ? <p className="gr-muted">正在读取能力证据…</p> : evidence.length === 0 ? (
            <div className="gr-empty"><p>还没有能力证据。职业档案自评或经授权来源事件可形成证据投影。</p></div>
          ) : (
            <div className="gr-card-grid">
              {evidence.map((item) => (
                <article className="gr-card" key={item.id}>
                  <div className="gr-card-head"><h3>{EVIDENCE_TYPE_LABELS[item.evidence_type] || evidenceTypeLabel(item.evidence_type)}</h3><span className={`gr-badge ${item.official_certification ? "is-ok" : "is-muted"}`}>{item.official_certification ? "官方认证" : "未认证"}</span></div>
                  <p>来源 {item.source} · 质量 {item.quality} · 状态 {evidenceStatusLabel(item.status)}</p>
                  <p className="gr-muted">来源引用：{item.source_ref}{item.source_version ? ` @ ${item.source_version}` : ""}</p>
                  <p className="gr-muted">观察时间 {formatGrowthTime(item.observed_at)}{item.expires_at ? ` · 到期 ${formatGrowthTime(item.expires_at)}` : ""}</p>
                  {item.grant_ref ? <p className="gr-muted">授权引用 {item.grant_ref}{item.purpose ? ` · 用途 ${item.purpose}` : ""}</p> : null}
                </article>
              ))}
            </div>
          )}
        </section>
      ) : null}

      {tab === "reports" ? (
        <section>
          <div className="gr-section-head"><h2>成长报告</h2><span className="gr-muted">当前仅提供基于已加载数据的规则汇总；AI 生成保持关闭</span></div>
          {overview ? (
            <article className="gr-card gr-report">
              <h3>阶段摘要（规则汇总）</h3>
              <p>截至 {formatGrowthTime(overview.generated_at)}，档案完整度 {Math.round(overview.profile_completion * 100)}%，进行中目标 {overview.active_goals.length} 个，进行中计划 {overview.active_plans.length} 个，能力证据 {overview.evidence_summary.total} 项（自我申报 {overview.evidence_summary.self_reported} 项，官方认证 {overview.evidence_summary.official} 项，可用 {overview.evidence_summary.available} 项）。</p>
              <h4>依据与来源</h4>
              <ul>
                <li>Career CP-GROWTH：档案、目标、计划修订、行动与能力证据投影（当前主要来源）</li>
                <li>Assessment：{syncStatusLabel(overview.sync_status.assessment || "not_connected")}，官方结果发布与 crosswalk 未批准时不展示官方能力</li>
                <li>AICourse / DeepTutor：{syncStatusLabel(overview.sync_status.aicourse || "not_connected")} / {syncStatusLabel(overview.sync_status.deeptutor || "not_connected")}，未接入前不生成课程/辅导结论</li>
                <li>AI 顾问建议：{syncStatusLabel(overview.sync_status.advisory || "manual_only")}，未配置已批准 Runtime/Release 时保持手动模式</li>
              </ul>
              <p className="gr-muted">本页不保存报告副本；AI 辅助生成、发布确认和引用式结论需后续阶段审批后再启用。</p>
            </article>
          ) : <div className="gr-empty"><p>成长总览暂不可用，无法生成规则汇总。</p></div>}
        </section>
      ) : null}

      {tab === "grants" ? (
        <section>
          <div className="gr-section-head"><h2>授权与隐私</h2><span className="gr-muted">按 CP-GROWTH 授权模型授予顾问/教师/导师指定用途与范围；撤销立即生效</span></div>
          <form className="gr-form gr-create" onSubmit={(event) => void createGrant(event)}>
            <div className="gr-form-grid">
              <label>被授权角色
                <select name="grantee_type" value={grantType} onChange={(event) => setGrantType(event.target.value)}>
                  {GRANT_TYPES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </label>
              <label>被授权人标识<input name="grantee_ref" required maxLength={128} placeholder="例如：advisor-001" /></label>
              <label>用途<input value={grantPolicy.purpose} readOnly /></label>
              <label>有效期<select name="expiry_days" defaultValue="30"><option value="7">7 天</option><option value="30">30 天</option><option value="90">90 天</option><option value="180">180 天</option><option value="365">365 天</option></select></label>
              {grantPolicy.needsVerification ? <label>关系验证引用（教师/导师必填）<input name="verification_ref" required maxLength={256} placeholder="owner identity / assignment mapping ref" /></label> : <input type="hidden" name="verification_ref" value="" />}
            </div>
            <fieldset className="gr-fieldset">
              <legend>授权范围</legend>
              <div className="gr-check-grid">
                {grantPolicy.scopes.map(([value, label]) => (
                  <label key={value} className="gr-check"><input type="checkbox" name="scopes" value={value} defaultChecked />{label}</label>
                ))}
              </div>
            </fieldset>
            <button className="btn" type="submit" disabled={Boolean(busy)}>{busy === "grant-create" ? "授权中…" : "创建授权"}</button>
          </form>
          {!grants ? <p className="gr-muted">正在读取授权记录…</p> : grants.length === 0 ? (
            <div className="gr-empty"><p>还没有授权记录。你的成长档案默认只有本人可见。</p></div>
          ) : (
            <div className="gr-card-grid">
              {grants.map((grant) => (
                <article className="gr-card" key={grant.id}>
                  <div className="gr-card-head"><h3>{grant.grantee_ref}</h3><span className={`gr-badge ${grant.status === "ACTIVE" ? "is-ok" : "is-muted"}`}>{grant.status}</span></div>
                  <p className="gr-muted">{GRANTEE_LABELS[grant.grantee_type] || grant.grantee_type} · 用途 {grant.purpose}</p>
                  <p className="gr-muted">范围：{(grant.scopes || []).map((scope) => GRANT_SCOPE_LABELS[scope] || scope).join("、")}</p>
                  <p className="gr-muted">到期：{formatGrowthTime(grant.expires_at)}{grant.revoked_at ? ` · 撤销于 ${formatGrowthTime(grant.revoked_at)}` : ""}</p>
                  {grant.status === "ACTIVE" ? <button type="button" className="gr-link danger" disabled={Boolean(busy)} onClick={() => void revokeGrant(grant)}>撤销授权</button> : null}
                </article>
              ))}
            </div>
          )}
        </section>
      ) : null}
    </div>
  );
}
