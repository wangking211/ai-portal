"use client";

import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import type {
  GrowthConsent,
  GrowthEvidenceItem,
  GrowthGoal,
  GrowthMilestone,
  GrowthOverview,
  GrowthPlan,
  GrowthProfile,
  GrowthTask,
  GrowthTimelineItem,
} from "@/lib/growth";
import {
  GROWTH_SOURCE_LABELS,
  GROWTH_SOURCE_NAMES,
  GROWTH_VERIFICATION_LABELS,
  formatGrowthTime,
  growthErrorDetail,
  growthErrorText,
  newIdempotencyKey,
  splitList,
  statusLabel,
  taskSourceLabel,
} from "@/lib/growth";

type TabId = "overview" | "profile" | "goals" | "plans" | "timeline" | "evidence" | "reports" | "consents";

const TABS: { id: TabId; label: string }[] = [
  { id: "overview", label: "成长总览" },
  { id: "profile", label: "个人档案" },
  { id: "goals", label: "我的目标" },
  { id: "plans", label: "成长计划" },
  { id: "timeline", label: "成长时间线" },
  { id: "evidence", label: "能力证据" },
  { id: "reports", label: "成长报告" },
  { id: "consents", label: "授权与隐私" },
];

const GOAL_TYPES = [
  ["LEARNING", "学习成长"],
  ["CAREER", "职业发展"],
  ["ASSESSMENT", "测评提升"],
  ["PROJECT", "项目实践"],
  ["PERSONAL", "个人成长"],
];
const PRIORITIES = [
  ["HIGH", "高"],
  ["MEDIUM", "中"],
  ["LOW", "低"],
];
const GOAL_STATUSES = ["ACTIVE", "ACHIEVED", "PAUSED", "ARCHIVED"];
const PLAN_STATUSES = ["DRAFT", "ACTIVE", "PAUSED", "COMPLETED", "ARCHIVED"];
const MILESTONE_STATUSES = ["PLANNED", "IN_PROGRESS", "COMPLETED", "BLOCKED", "CANCELLED"];
const TASK_STATUSES = ["TODO", "IN_PROGRESS", "DONE", "BLOCKED", "CANCELLED"];
const SKILL_LEVELS = ["BEGINNER", "DEVELOPING", "PROFICIENT", "ADVANCED"];
const CONSENT_SCOPES = [
  ["profile:read", "查看基本档案摘要"],
  ["goals:read", "查看成长目标"],
  ["plans:read", "查看成长计划"],
  ["timeline:read", "预留：查看时间线"],
  ["evidence:read", "预留：查看能力证据"],
];

type ProfileDraft = {
  display_name: string;
  current_stage: string;
  interests: string;
  target_roles: string;
  preferred_industries: string;
  learning_preferences: string;
  skills: { skill: string; level: string; evidence_note: string }[];
  education: { institution: string; program: string; start_year: string; end_year: string; status: string }[];
  learning: { title: string; provider: string; period: string; summary: string }[];
};

type WriteResult = { ok: true; data: unknown; status: number } | { ok: false; status: number; detail: string };

function profileDraftFrom(profile: GrowthProfile): ProfileDraft {
  return {
    display_name: profile.display_name || "",
    current_stage: profile.current_stage || "",
    interests: (profile.interests || []).join("，"),
    target_roles: (profile.target_preferences?.target_roles || []).join("，"),
    preferred_industries: (profile.target_preferences?.preferred_industries || []).join("，"),
    learning_preferences: (profile.target_preferences?.learning_preferences || []).join("，"),
    skills: (profile.skill_self_assessments || []).map((item) => ({
      skill: item.skill,
      level: item.level,
      evidence_note: item.evidence_note || "",
    })),
    education: (profile.education_experiences || []).map((item) => ({
      institution: item.institution,
      program: item.program || "",
      start_year: item.start_year ? String(item.start_year) : "",
      end_year: item.end_year ? String(item.end_year) : "",
      status: item.status || "",
    })),
    learning: (profile.learning_experiences || []).map((item) => ({
      title: item.title,
      provider: item.provider || "",
      period: item.period || "",
      summary: item.summary || "",
    })),
  };
}

function statusTone(value: string): string {
  if (["ok", "ACTIVE", "COMPLETED", "ACHIEVED", "DONE"].includes(value)) return "is-ok";
  if (["not_connected", "PAUSED", "DRAFT", "PLANNED", "TODO", "NOT_STARTED"].includes(value)) return "is-muted";
  if (["temporarily_unavailable", "BLOCKED", "CANCELLED", "ARCHIVED"].includes(value)) return "is-warn";
  return "is-warn";
}

function sourceStatusLabel(value: string): string {
  return GROWTH_SOURCE_LABELS[value] || value;
}

function verificationLabel(value: string): string {
  return GROWTH_VERIFICATION_LABELS[value] || value;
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
        <span className={`gr-badge ${statusTone(state)}`} key={source}>
          {GROWTH_SOURCE_NAMES[source] || source}：{sourceStatusLabel(state)}
        </span>
      ))}
    </div>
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
      <section className="ws-empty gr-error-panel" role="alert">
        <h2>成长数据暂不可用</h2>
        <p>{fatal || "成长数据源暂不可用，未显示虚假的空进度。"}</p>
        <div className="gr-actions">
          <button className="btn" type="button" onClick={onRetry}>重试</button>
          <a href="/auth/login?return_to=/workspace/growth">重新登录</a>
        </div>
      </section>
    );
  }
  const plan = overview.active_plans[0];
  return (
    <>
      <div className="gr-stat-grid">
        <article className="gr-stat"><span>档案完整度</span><strong>{Math.round(overview.profile_completion * 100)}%</strong><button type="button" onClick={() => onTab("profile")}>完善档案</button></article>
        <article className="gr-stat"><span>进行中目标</span><strong>{overview.active_goals.length}</strong><button type="button" onClick={() => onTab("goals")}>管理目标</button></article>
        <article className="gr-stat"><span>进行中计划</span><strong>{overview.active_plans.length}</strong><button type="button" onClick={() => onTab("plans")}>查看计划</button></article>
        <article className="gr-stat"><span>能力证据</span><strong>{overview.evidence_summary.total}</strong><span className="gr-stat-note">自我申报 {overview.evidence_summary.self_reported} · 测评来源 {overview.evidence_summary.assessment_verified}</span><button type="button" onClick={() => onTab("evidence")}>查看证据</button></article>
      </div>

      <section className="gr-section">
        <div className="gr-section-head"><h2>来源同步状态</h2><span className="gr-muted">未接入来源按真实状态显示，不伪装为 0%</span></div>
        <SyncBadges status={overview.sync_status} />
      </section>

      <div className="gr-two-col">
        <section className="gr-section">
          <div className="gr-section-head"><h2>当前成长计划</h2>{plan ? <button type="button" className="gr-link" onClick={() => onTab("plans")}>全部计划</button> : null}</div>
          {plan ? (
            <article className="gr-card">
              <div className="gr-card-head"><h3>{plan.title}</h3><span className={`gr-badge ${statusTone(plan.status)}`}>{statusLabel(plan.status)}</span></div>
              <p>{plan.summary || "尚未填写计划摘要。"}</p>
              <ProgressBar value={plan.progress.completion} />
              <p className="gr-muted">里程碑 {plan.progress.milestones_completed}/{plan.progress.milestones_total} · 任务 {plan.progress.tasks_completed}/{plan.progress.tasks_total}</p>
            </article>
          ) : (
            <div className="gr-empty"><p>还没有进行中的成长计划。可以从一个清晰的小目标开始。</p><button type="button" className="btn" onClick={() => onTab("plans")}>创建成长计划</button></div>
          )}
        </section>

        <section className="gr-section">
          <div className="gr-section-head"><h2>下一步待办</h2><span className="gr-muted">最多 5 项</span></div>
          {overview.pending_actions.length ? (
            <ul className="gr-list">
              {overview.pending_actions.map((action) => (
                <li key={`${action.plan_id}-${action.task_id}`} className="gr-list-item">
                  <div className="gr-card-head"><strong>{action.title}</strong><span className={`gr-badge ${statusTone(action.status)}`}>{statusLabel(action.status)}</span></div>
                  <p className="gr-muted">{action.plan_title} · {action.milestone_title}{action.planned_date ? ` · 计划 ${action.planned_date}` : ""}</p>
                  {action.source ? <p className="gr-muted">来源：{taskSourceLabel(action.source)}</p> : null}
                </li>
              ))}
            </ul>
          ) : (
            <div className="gr-empty"><p>当前没有待办任务。可以在成长计划里添加里程碑或任务。</p></div>
          )}
        </section>
      </div>

      <section className="gr-section">
        <div className="gr-section-head"><h2>最近进展</h2><button type="button" className="gr-link" onClick={() => onTab("timeline")}>完整时间线</button></div>
        {overview.recent_events.length ? (
          <ul className="gr-timeline">
            {overview.recent_events.map((event) => (
              <li key={event.id}>
                <div className="gr-card-head"><strong>{event.title}</strong><span className={`gr-badge ${event.verified ? "is-ok" : "is-muted"}`}>{verificationLabel(event.verification_status)}</span></div>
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

export function WorkspaceGrowth({ csrfToken }: { csrfToken: string }) {
  const [tab, setTab] = useState<TabId>("overview");
  const [overview, setOverview] = useState<GrowthOverview | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(true);
  const [fatal, setFatal] = useState("");
  const [profile, setProfile] = useState<GrowthProfile | null>(null);
  const [profileDraft, setProfileDraft] = useState<ProfileDraft | null>(null);
  const [goals, setGoals] = useState<GrowthGoal[] | null>(null);
  const [goalHistory, setGoalHistory] = useState<Record<string, { version: number; change_reason: string; created_at: string | null }[]>>({});
  const [plans, setPlans] = useState<GrowthPlan[] | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState("");
  const [timeline, setTimeline] = useState<GrowthTimelineItem[] | null>(null);
  const [timelineSource, setTimelineSource] = useState("all");
  const [evidence, setEvidence] = useState<GrowthEvidenceItem[] | null>(null);
  const [consents, setConsents] = useState<GrowthConsent[] | null>(null);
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
      if (!response.ok || !payload) {
        fail(response.status, growthErrorDetail(payload));
        return;
      }
      setProfile(payload);
      setProfileDraft(profileDraftFrom(payload));
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadGoals = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/goals", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthGoal[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) {
        fail(response.status, growthErrorDetail(payload));
        return;
      }
      setGoals(payload.items);
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadPlans = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/plans", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthPlan[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) {
        fail(response.status, growthErrorDetail(payload));
        return;
      }
      setPlans(payload.items);
      setSelectedPlanId((current) => (payload.items?.some((plan) => plan.id === current) ? current : payload.items?.[0]?.id || ""));
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadTimeline = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/timeline", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthTimelineItem[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) {
        fail(response.status, growthErrorDetail(payload));
        return;
      }
      setTimeline(payload.items);
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadEvidence = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/evidence", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthEvidenceItem[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) {
        fail(response.status, growthErrorDetail(payload));
        return;
      }
      setEvidence(payload.items);
    } catch {
      fail(0, "");
    }
  }, [fail]);

  const loadConsents = useCallback(async () => {
    try {
      const response = await fetch("/api/me/growth/consents", { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: GrowthConsent[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) {
        fail(response.status, growthErrorDetail(payload));
        return;
      }
      setConsents(payload.items);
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
    if (tab === "plans") void loadPlans();
    if (tab === "timeline") void loadTimeline();
    if (tab === "evidence") void loadEvidence();
    if (tab === "consents") void loadConsents();
  }, [tab, loadProfile, loadGoals, loadPlans, loadTimeline, loadEvidence, loadConsents]);

  async function write(method: string, path: string, body?: unknown, options?: { ifMatch?: string; idempotencyKey?: string }): Promise<WriteResult> {
    const headers: Record<string, string> = { "X-CSRF-Token": csrfToken };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (options?.ifMatch) headers["If-Match"] = options.ifMatch;
    if (options?.idempotencyKey) headers["Idempotency-Key"] = options.idempotencyKey;
    try {
      const response = await fetch(path, {
        method,
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
        cache: "no-store",
        credentials: "same-origin",
      });
      const payload = (await response.json().catch(() => null)) as unknown;
      if (!response.ok) {
        return { ok: false, status: response.status, detail: growthErrorDetail(payload) };
      }
      return { ok: true, data: payload, status: response.status };
    } catch {
      return { ok: false, status: 0, detail: "" };
    }
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!profile || !profileDraft) return;
    setBusy("profile");
    const parseYear = (value: string): number | null => {
      const numeric = Number(value);
      return Number.isInteger(numeric) && numeric >= 1900 && numeric <= 2100 ? numeric : null;
    };
    const payload = {
      display_name: profileDraft.display_name.trim() || null,
      current_stage: profileDraft.current_stage.trim() || null,
      interests: splitList(profileDraft.interests),
      target_preferences: {
        target_roles: splitList(profileDraft.target_roles),
        preferred_industries: splitList(profileDraft.preferred_industries),
        learning_preferences: splitList(profileDraft.learning_preferences),
      },
      education_experiences: profileDraft.education
        .filter((item) => item.institution.trim())
        .map((item) => ({
          institution: item.institution.trim(),
          program: item.program.trim(),
          start_year: parseYear(item.start_year),
          end_year: parseYear(item.end_year),
          status: item.status.trim(),
        })),
      learning_experiences: profileDraft.learning
        .filter((item) => item.title.trim())
        .map((item) => ({
          title: item.title.trim(),
          provider: item.provider.trim(),
          period: item.period.trim(),
          summary: item.summary.trim(),
        })),
      skill_self_assessments: profileDraft.skills
        .filter((item) => item.skill.trim())
        .map((item) => ({ skill: item.skill.trim(), level: item.level, evidence_note: item.evidence_note.trim() })),
    };
    const result = await write("PATCH", "/api/me/growth/profile", payload, { ifMatch: `"${profile.version}"` });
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
    const result = await write(
      "POST",
      "/api/me/growth/goals",
      {
        goal_type: String(data.get("goal_type") || "LEARNING"),
        title: String(data.get("title") || "").trim(),
        description: String(data.get("description") || "").trim(),
        target_date: String(data.get("target_date") || "") || null,
        priority: String(data.get("priority") || "MEDIUM"),
      },
      { idempotencyKey: newIdempotencyKey() },
    );
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    form.reset();
    succeed("成长目标已创建，由你确认后生效。");
    await Promise.all([loadGoals(), loadOverview(false)]);
  }

  async function changeGoalStatus(goal: GrowthGoal, status: string) {
    setBusy(`goal-${goal.id}`);
    const result = await write("PATCH", `/api/me/growth/goals/${goal.id}`, { status, change_reason: "我在成长工作台更新目标状态" }, { ifMatch: `"${goal.version}"` });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed("目标状态已更新并记录版本。");
    await Promise.all([loadGoals(), loadOverview(false)]);
  }

  async function loadGoalHistory(goalId: string) {
    setBusy(`history-${goalId}`);
    try {
      const response = await fetch(`/api/me/growth/goals/${goalId}/history`, { cache: "no-store", credentials: "same-origin" });
      const payload = (await response.json().catch(() => null)) as { items?: { version: number; change_reason: string; created_at: string | null }[] } | null;
      if (!response.ok || !payload || !Array.isArray(payload.items)) {
        fail(response.status, growthErrorDetail(payload));
        return;
      }
      setGoalHistory((current) => ({ ...current, [goalId]: payload.items || [] }));
    } catch {
      fail(0, "");
    } finally {
      setBusy("");
    }
  }

  async function createPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const phaseTitle = String(data.get("phase_title") || "").trim();
    const milestoneTitle = String(data.get("milestone_title") || "").trim();
    const taskTitle = String(data.get("task_title") || "").trim();
    const goalId = String(data.get("goal_id") || "");
    const phase = phaseTitle
      ? {
          title: phaseTitle,
          description: "",
          status: "NOT_STARTED",
          milestones: milestoneTitle
            ? [
                {
                  title: milestoneTitle,
                  owner_label: String(data.get("owner_label") || "").trim(),
                  planned_date: String(data.get("milestone_date") || "") || null,
                  status: "PLANNED",
                  tasks: taskTitle ? [{ title: taskTitle, status: "TODO" }] : [],
                },
              ]
            : [],
        }
      : null;
    setBusy("plan-create");
    const result = await write(
      "POST",
      "/api/me/growth/plans",
      {
        title: String(data.get("title") || "").trim(),
        summary: String(data.get("summary") || "").trim(),
        goal_id: goalId || null,
        start_date: String(data.get("start_date") || "") || null,
        target_date: String(data.get("target_date") || "") || null,
        phases: phase ? [phase] : [],
      },
      { idempotencyKey: newIdempotencyKey() },
    );
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    form.reset();
    succeed("成长计划已创建。");
    await Promise.all([loadPlans(), loadGoals(), loadOverview(false)]);
  }

  async function changePlanStatus(plan: GrowthPlan, status: string) {
    setBusy(`plan-${plan.id}`);
    const result = await write("PATCH", `/api/me/growth/plans/${plan.id}`, { status, change_reason: "我在成长工作台更新计划状态" }, { ifMatch: `"${plan.version}"` });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed("成长计划状态已更新。");
    await Promise.all([loadPlans(), loadOverview(false)]);
  }

  async function addMilestone(plan: GrowthPlan, event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const selectedPhase = String(data.get("phase_id") || "");
    const newPhaseTitle = String(data.get("new_phase_title") || "").trim();
    const title = String(data.get("title") || "").trim();
    const taskTitle = String(data.get("task_title") || "").trim();
    if (selectedPhase === "__new__" && !newPhaseTitle) {
      return fail(422, "", "请填写新阶段名称。");
    }
    const body: Record<string, unknown> = {
      phase_id: selectedPhase === "__new__" ? null : selectedPhase,
      milestone: {
        title,
        owner_label: String(data.get("owner_label") || "").trim(),
        planned_date: String(data.get("planned_date") || "") || null,
        status: "PLANNED",
        tasks: taskTitle ? [{ title: taskTitle, status: "TODO" }] : [],
      },
    };
    if (selectedPhase === "__new__") {
      body.new_phase = { title: newPhaseTitle, description: "", target_date: null };
    }
    setBusy(`milestone-add-${plan.id}`);
    const result = await write("POST", `/api/me/growth/plans/${plan.id}/milestones`, body, { ifMatch: `"${plan.version}"` });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    form.reset();
    succeed("里程碑已添加。");
    await Promise.all([loadPlans(), loadOverview(false)]);
  }

  async function patchMilestone(plan: GrowthPlan, milestone: GrowthMilestone, payload: Record<string, unknown>) {
    setBusy(`milestone-${milestone.id}`);
    const result = await write("PATCH", `/api/me/growth/plans/${plan.id}/milestones/${milestone.id}`, payload, { ifMatch: `"${plan.version}"` });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed("里程碑或任务已更新并记录版本。");
    await Promise.all([loadPlans(), loadOverview(false)]);
  }

  async function createConsent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const scopes = data.getAll("scopes").map((item) => String(item));
    if (scopes.length === 0) return fail(422, "", "请至少选择一项授权范围。");
    const days = Number(String(data.get("expiry_days") || "30"));
    const expiresAt = new Date(Date.now() + days * 86400000).toISOString();
    setBusy("consent-create");
    const result = await write("POST", "/api/me/growth/consents", {
      grantee_subject: String(data.get("grantee_subject") || "").trim(),
      grantee_role: String(data.get("grantee_role") || "advisor"),
      purpose: String(data.get("purpose") || "").trim(),
      scopes,
      expires_at: expiresAt,
    });
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    form.reset();
    succeed("授权已创建，可随时撤回。");
    await loadConsents();
  }

  async function revokeConsent(consent: GrowthConsent) {
    setBusy(`consent-${consent.id}`);
    const result = await write("DELETE", `/api/me/growth/consents/${consent.id}`);
    setBusy("");
    if (!result.ok) return fail(result.status, result.detail);
    succeed("授权已撤回，后续访问将立即被拒绝。");
    await loadConsents();
  }

  const selectedPlan = (plans || []).find((plan) => plan.id === selectedPlanId) || null;
  const filteredTimeline = (timeline || []).filter((item) => timelineSource === "all" || item.source === timelineSource);

  return (
    <div className="gr-shell">
      <nav className="gr-tabs" aria-label="我的成长导航">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={tab === item.id ? "is-active" : ""}
            aria-current={tab === item.id ? "page" : undefined}
            onClick={() => {
              setError("");
              setNotice("");
              setTab(item.id);
            }}
          >
            {item.label}
          </button>
        ))}
      </nav>

      {error ? <p className="gr-alert" role="alert">{error}</p> : null}
      {notice ? <p className="gr-notice" role="status">{notice}</p> : null}

      {tab === "overview" ? (
        <OverviewPanel overview={overview} loading={overviewLoading} fatal={fatal} onRetry={() => void loadOverview()} onTab={setTab} />
      ) : null}

      {tab === "profile" ? (
        <section>
          <div className="gr-section-head"><h2>个人成长档案</h2><span className="gr-muted">仅本人可见；默认不公开给雇主，也不用于匹配</span></div>
          {!profileDraft || !profile ? (
            <div className="gr-empty"><p>正在读取档案…</p></div>
          ) : (
            <form className="gr-form" onSubmit={(event) => void saveProfile(event)}>
              <div className="gr-form-grid">
                <label>显示名称<input value={profileDraft.display_name} maxLength={80} onChange={(event) => setProfileDraft({ ...profileDraft, display_name: event.target.value })} /></label>
                <label>当前阶段<input value={profileDraft.current_stage} maxLength={160} placeholder="例如：高中阶段 · 项目实践" onChange={(event) => setProfileDraft({ ...profileDraft, current_stage: event.target.value })} /></label>
              </div>
              <label>兴趣方向（逗号分隔）<input value={profileDraft.interests} maxLength={400} onChange={(event) => setProfileDraft({ ...profileDraft, interests: event.target.value })} /></label>
              <fieldset className="gr-fieldset">
                <legend>目标偏好</legend>
                <div className="gr-form-grid">
                  <label>目标角色/方向<input value={profileDraft.target_roles} onChange={(event) => setProfileDraft({ ...profileDraft, target_roles: event.target.value })} /></label>
                  <label>偏好领域<input value={profileDraft.preferred_industries} onChange={(event) => setProfileDraft({ ...profileDraft, preferred_industries: event.target.value })} /></label>
                </div>
                <label>学习偏好<input value={profileDraft.learning_preferences} placeholder="例如：项目实践，教师反馈" onChange={(event) => setProfileDraft({ ...profileDraft, learning_preferences: event.target.value })} /></label>
              </fieldset>

              <fieldset className="gr-fieldset">
                <legend>教育经历</legend>
                {profileDraft.education.map((item, index) => (
                  <div className="gr-row-card" key={`edu-${index}`}>
                    <div className="gr-form-grid gr-form-grid-4">
                      <label>学校<input value={item.institution} maxLength={120} onChange={(event) => setProfileDraft({ ...profileDraft, education: profileDraft.education.map((row, i) => i === index ? { ...row, institution: event.target.value } : row) })} /></label>
                      <label>项目/学段<input value={item.program} maxLength={120} onChange={(event) => setProfileDraft({ ...profileDraft, education: profileDraft.education.map((row, i) => i === index ? { ...row, program: event.target.value } : row) })} /></label>
                      <label>开始年份<input value={item.start_year} inputMode="numeric" onChange={(event) => setProfileDraft({ ...profileDraft, education: profileDraft.education.map((row, i) => i === index ? { ...row, start_year: event.target.value } : row) })} /></label>
                      <label>结束年份<input value={item.end_year} inputMode="numeric" onChange={(event) => setProfileDraft({ ...profileDraft, education: profileDraft.education.map((row, i) => i === index ? { ...row, end_year: event.target.value } : row) })} /></label>
                    </div>
                    <button type="button" className="gr-link danger" onClick={() => setProfileDraft({ ...profileDraft, education: profileDraft.education.filter((_, i) => i !== index) })}>移除</button>
                  </div>
                ))}
                <button type="button" className="gr-link" onClick={() => setProfileDraft({ ...profileDraft, education: [...profileDraft.education, { institution: "", program: "", start_year: "", end_year: "", status: "" }] })}>+ 添加教育经历</button>
              </fieldset>

              <fieldset className="gr-fieldset">
                <legend>学习经历</legend>
                {profileDraft.learning.map((item, index) => (
                  <div className="gr-row-card" key={`learn-${index}`}>
                    <div className="gr-form-grid">
                      <label>学习主题<input value={item.title} maxLength={120} onChange={(event) => setProfileDraft({ ...profileDraft, learning: profileDraft.learning.map((row, i) => i === index ? { ...row, title: event.target.value } : row) })} /></label>
                      <label>提供方<input value={item.provider} maxLength={120} onChange={(event) => setProfileDraft({ ...profileDraft, learning: profileDraft.learning.map((row, i) => i === index ? { ...row, provider: event.target.value } : row) })} /></label>
                      <label>时间<input value={item.period} maxLength={80} onChange={(event) => setProfileDraft({ ...profileDraft, learning: profileDraft.learning.map((row, i) => i === index ? { ...row, period: event.target.value } : row) })} /></label>
                    </div>
                    <label>摘要<input value={item.summary} maxLength={500} onChange={(event) => setProfileDraft({ ...profileDraft, learning: profileDraft.learning.map((row, i) => i === index ? { ...row, summary: event.target.value } : row) })} /></label>
                    <button type="button" className="gr-link danger" onClick={() => setProfileDraft({ ...profileDraft, learning: profileDraft.learning.filter((_, i) => i !== index) })}>移除</button>
                  </div>
                ))}
                <button type="button" className="gr-link" onClick={() => setProfileDraft({ ...profileDraft, learning: [...profileDraft.learning, { title: "", provider: "", period: "", summary: "" }] })}>+ 添加学习经历</button>
              </fieldset>

              <fieldset className="gr-fieldset">
                <legend>技能自评（只标记为自我申报，不显示为已认证）</legend>
                {profileDraft.skills.map((item, index) => (
                  <div className="gr-form-grid gr-form-grid-3" key={`skill-${index}`}>
                    <label>技能<input value={item.skill} maxLength={60} onChange={(event) => setProfileDraft({ ...profileDraft, skills: profileDraft.skills.map((row, i) => i === index ? { ...row, skill: event.target.value } : row) })} /></label>
                    <label>自评水平<select value={item.level} onChange={(event) => setProfileDraft({ ...profileDraft, skills: profileDraft.skills.map((row, i) => i === index ? { ...row, level: event.target.value } : row) })}>{SKILL_LEVELS.map((level) => <option key={level} value={level}>{level}</option>)}</select></label>
                    <label>依据说明<input value={item.evidence_note} maxLength={300} onChange={(event) => setProfileDraft({ ...profileDraft, skills: profileDraft.skills.map((row, i) => i === index ? { ...row, evidence_note: event.target.value } : row) })} /></label>
                  </div>
                ))}
                <button type="button" className="gr-link" onClick={() => setProfileDraft({ ...profileDraft, skills: [...profileDraft.skills, { skill: "", level: "BEGINNER", evidence_note: "" }] })}>+ 添加技能自评</button>
              </fieldset>
              <div className="gr-actions">
                <button className="btn" type="submit" disabled={Boolean(busy)}>{busy === "profile" ? "保存中…" : "保存档案"}</button>
                <span className="gr-muted">当前版本 v{profile.version} · 保存时使用 If-Match 乐观锁</span>
              </div>
            </form>
          )}
        </section>
      ) : null}

      {tab === "goals" ? (
        <section>
          <div className="gr-section-head"><h2>我的成长目标</h2><span className="gr-muted">目标只有在你确认后生效，每次变更保留版本与审计</span></div>
          <form className="gr-form gr-create" onSubmit={(event) => void createGoal(event)}>
            <div className="gr-form-grid">
              <label>目标类型<select name="goal_type" defaultValue="LEARNING">{GOAL_TYPES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
              <label>优先级<select name="priority" defaultValue="MEDIUM">{PRIORITIES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
              <label>期望时间<input name="target_date" type="date" /></label>
            </div>
            <label>目标标题<input name="title" required minLength={2} maxLength={160} /></label>
            <label>目标说明<textarea name="description" maxLength={2000} rows={2} /></label>
            <button className="btn" type="submit" disabled={Boolean(busy)}>{busy === "goal-create" ? "创建中…" : "创建目标"}</button>
          </form>
          {!goals ? <p className="gr-muted">正在读取目标…</p> : goals.length === 0 ? (
            <div className="gr-empty"><p>还没有成长目标。可以先写下一个你愿意持续投入的方向。</p></div>
          ) : (
            <div className="gr-card-grid">
              {goals.map((goal) => (
                <article className="gr-card" key={goal.id}>
                  <div className="gr-card-head"><h3>{goal.title}</h3><span className={`gr-badge ${statusTone(goal.status)}`}>{statusLabel(goal.status)}</span></div>
                  <p>{goal.description || "暂无补充说明。"}</p>
                  <p className="gr-muted">类型 {goal.goal_type} · 优先级 {statusLabel(goal.priority)} · 目标日期 {goal.target_date || "未设置"} · v{goal.version}</p>
                  <div className="gr-inline-form">
                    <label>状态<select value={goal.status} disabled={Boolean(busy)} onChange={(event) => void changeGoalStatus(goal, event.target.value)}>{GOAL_STATUSES.map((status) => <option key={status} value={status}>{statusLabel(status)}</option>)}</select></label>
                    <button type="button" className="gr-link" disabled={Boolean(busy)} onClick={() => void loadGoalHistory(goal.id)}>查看版本历史</button>
                  </div>
                  {goalHistory[goal.id] ? (
                    <ul className="gr-list gr-history">
                      {goalHistory[goal.id].map((item) => <li key={item.version}>v{item.version} · {item.change_reason || "无变更说明"} · {formatGrowthTime(item.created_at)}</li>)}
                    </ul>
                  ) : null}
                </article>
              ))}
            </div>
          )}
        </section>
      ) : null}

      {tab === "plans" ? (
        <section>
          <div className="gr-section-head"><h2>成长计划</h2><span className="gr-muted">阶段 → 里程碑 → 任务 → 来源引用，不复制源系统业务对象</span></div>
          <form className="gr-form gr-create" onSubmit={(event) => void createPlan(event)}>
            <div className="gr-form-grid">
              <label>计划标题<input name="title" required minLength={2} maxLength={200} /></label>
              <label>关联目标<select name="goal_id" defaultValue=""><option value="">不关联目标</option>{(goals || []).filter((goal) => goal.status !== "ARCHIVED").map((goal) => <option key={goal.id} value={goal.id}>{goal.title}</option>)}</select></label>
              <label>开始日期<input name="start_date" type="date" /></label>
              <label>目标日期<input name="target_date" type="date" /></label>
            </div>
            <label>计划摘要<input name="summary" maxLength={2000} /></label>
            <div className="gr-form-grid gr-form-grid-4">
              <label>首个阶段（可选）<input name="phase_title" maxLength={160} placeholder="阶段一 · 探索" /></label>
              <label>首个里程碑（可选）<input name="milestone_title" maxLength={200} placeholder="完成基础学习" /></label>
              <label>负责人<input name="owner_label" maxLength={80} placeholder="学员 / 导师" /></label>
              <label>里程碑日期<input name="milestone_date" type="date" /></label>
            </div>
            <label>首个任务（可选，来源可在创建后补充）<input name="task_title" maxLength={160} /></label>
            <button className="btn" type="submit" disabled={Boolean(busy)}>{busy === "plan-create" ? "创建中…" : "创建成长计划"}</button>
          </form>
          {!plans ? <p className="gr-muted">正在读取计划…</p> : plans.length === 0 ? (
            <div className="gr-empty"><p>还没有成长计划。可以先创建一个阶段和里程碑，再逐步补充任务。</p></div>
          ) : (
            <div className="gr-plan-layout">
              <div className="gr-plan-list">
                {plans.map((plan) => (
                  <button key={plan.id} type="button" className={`gr-plan-pick ${plan.id === selectedPlanId ? "is-active" : ""}`} onClick={() => setSelectedPlanId(plan.id)}>
                    <strong>{plan.title}</strong>
                    <span className="gr-muted">{statusLabel(plan.status)} · {Math.round(plan.progress.completion * 100)}% · v{plan.version}</span>
                    <ProgressBar value={plan.progress.completion} />
                  </button>
                ))}
              </div>
              {selectedPlan ? (
                <div className="gr-plan-detail">
                  <div className="gr-card-head"><h3>{selectedPlan.title}</h3><span className={`gr-badge ${statusTone(selectedPlan.status)}`}>{statusLabel(selectedPlan.status)}</span></div>
                  <p>{selectedPlan.summary || "暂无计划摘要。"}</p>
                  <p className="gr-muted">周期 {selectedPlan.start_date || "未设置"} 至 {selectedPlan.target_date || "未设置"} · 版本 v{selectedPlan.version}</p>
                  <div className="gr-inline-form">
                    <label>计划状态<select value={selectedPlan.status} disabled={Boolean(busy)} onChange={(event) => void changePlanStatus(selectedPlan, event.target.value)}>{PLAN_STATUSES.map((status) => <option key={status} value={status}>{statusLabel(status)}</option>)}</select></label>
                    <span className="gr-muted">里程碑 {selectedPlan.progress.milestones_completed}/{selectedPlan.progress.milestones_total} · 任务 {selectedPlan.progress.tasks_completed}/{selectedPlan.progress.tasks_total}</span>
                  </div>

                  {selectedPlan.phases.length === 0 ? <div className="gr-empty"><p>这个计划还没有阶段或里程碑。</p></div> : selectedPlan.phases.map((phase) => (
                    <div className="gr-phase" key={phase.id}>
                      <div className="gr-phase-head"><h4>{phase.position}. {phase.title}</h4><span className="gr-muted">{phase.target_date || "未设置阶段日期"}</span></div>
                      {phase.description ? <p className="gr-muted">{phase.description}</p> : null}
                      {phase.milestones.length === 0 ? <p className="gr-muted">该阶段暂无里程碑。</p> : phase.milestones.map((milestone) => (
                        <article className="gr-milestone" key={milestone.id}>
                          <div className="gr-card-head"><h5>{milestone.title}</h5><span className={`gr-badge ${statusTone(milestone.status)}`}>{statusLabel(milestone.status)}</span></div>
                          <p className="gr-muted">{milestone.owner_label || "未指定负责人"} · {milestone.planned_date || "未设置日期"}</p>
                          {milestone.description ? <p>{milestone.description}</p> : null}
                          <div className="gr-inline-form">
                            <label>里程碑状态<select value={milestone.status} disabled={Boolean(busy)} onChange={(event) => void patchMilestone(selectedPlan, milestone, { status: event.target.value, change_reason: "更新里程碑状态" })}>{MILESTONE_STATUSES.map((status) => <option key={status} value={status}>{statusLabel(status)}</option>)}</select></label>
                          </div>
                          {milestone.tasks.length ? (
                            <ul className="gr-task-list">
                              {milestone.tasks.map((task: GrowthTask) => (
                                <li key={task.id}>
                                  <div><strong>{task.title}</strong><span className="gr-muted"> {taskSourceLabel(task.source)}</span>{task.source?.url ? <a href={task.source.url} target="_blank" rel="noreferrer"> 打开来源</a> : null}</div>
                                  <select aria-label={`任务状态 ${task.title}`} value={task.status} disabled={Boolean(busy)} onChange={(event) => void patchMilestone(selectedPlan, milestone, { tasks: milestone.tasks.map((item) => item.id === task.id ? { ...item, status: event.target.value } : item), change_reason: "更新任务状态" })}>{TASK_STATUSES.map((status) => <option key={status} value={status}>{statusLabel(status)}</option>)}</select>
                                </li>
                              ))}
                            </ul>
                          ) : <p className="gr-muted">暂无任务。</p>}
                          <form className="gr-reflect" onSubmit={(event) => { event.preventDefault(); const data = new FormData(event.currentTarget); void patchMilestone(selectedPlan, milestone, { reflection: String(data.get("reflection") || ""), evidence_summary: String(data.get("evidence_summary") || ""), change_reason: "记录阶段复盘" }); }}>
                            <div className="gr-form-grid">
                              <label>复盘记录<textarea name="reflection" defaultValue={milestone.reflection} rows={2} maxLength={2000} placeholder="完成了什么、遇到什么困难？" /></label>
                              <label>完成证据摘要<textarea name="evidence_summary" defaultValue={milestone.evidence_summary} rows={2} maxLength={2000} placeholder="只记录摘要与来源，不上传源系统原文。" /></label>
                            </div>
                            <button type="submit" className="gr-link" disabled={Boolean(busy)}>保存复盘</button>
                          </form>
                        </article>
                      ))}
                    </div>
                  ))}

                  <form className="gr-form gr-inline-add" onSubmit={(event) => void addMilestone(selectedPlan, event)}>
                    <h4>添加里程碑</h4>
                    <div className="gr-form-grid gr-form-grid-3">
                      <label>所属阶段
                        <select name="phase_id" defaultValue={selectedPlan.phases[0]?.id || "__new__"}>
                          {selectedPlan.phases.map((phase) => <option key={phase.id} value={phase.id}>{phase.title}</option>)}
                          <option value="__new__">新建阶段</option>
                        </select>
                      </label>
                      <label>新阶段名称（选择新建阶段时）<input name="new_phase_title" maxLength={160} /></label>
                      <label>里程碑标题<input name="title" required minLength={2} maxLength={200} /></label>
                      <label>负责人<input name="owner_label" maxLength={80} /></label>
                      <label>计划日期<input name="planned_date" type="date" /></label>
                      <label>首个任务（可选）<input name="task_title" maxLength={160} /></label>
                    </div>
                    <button className="btn" type="submit" disabled={Boolean(busy)}>添加里程碑</button>
                  </form>
                </div>
              ) : null}
            </div>
          )}
        </section>
      ) : null}

      {tab === "timeline" ? (
        <section>
          <div className="gr-section-head"><h2>成长时间线</h2><span className="gr-muted">仅聚合已授权来源；未接入来源不会显示为空白进度</span></div>
          <div className="gr-filters">
            <label>来源筛选
              <select value={timelineSource} onChange={(event) => setTimelineSource(event.target.value)}>
                <option value="all">全部来源</option>
                <option value="career">Career 目标/计划</option>
                <option value="assessment">Assessment 测评引用</option>
                <option value="portfolio">作品/项目</option>
              </select>
            </label>
          </div>
          {!timeline ? <p className="gr-muted">正在读取时间线…</p> : filteredTimeline.length === 0 ? (
            <div className="gr-empty"><p>该筛选下暂无已授权记录。AICourse / DeepTutor 尚未接入，不会伪造课程或辅导动态。</p></div>
          ) : (
            <ul className="gr-timeline">
              {filteredTimeline.map((item) => (
                <li key={item.id}>
                  <div className="gr-card-head"><strong>{item.title}</strong><span className={`gr-badge ${item.verified ? "is-ok" : "is-muted"}`}>{GROWTH_SOURCE_NAMES[item.source] || item.source} · {verificationLabel(item.verification_status)}</span></div>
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
          <div className="gr-section-head"><h2>能力证据</h2><span className="gr-muted">每项都标注来源与验证状态；自我申报不会显示为已认证</span></div>
          {!evidence ? <p className="gr-muted">正在读取能力证据…</p> : evidence.length === 0 ? (
            <div className="gr-empty"><p>还没有能力证据。可以先在个人档案中记录技能自评，或等待已授权来源接入。</p></div>
          ) : (
            <div className="gr-card-grid">
              {evidence.map((item) => (
                <article className="gr-card" key={item.id}>
                  <div className="gr-card-head"><h3>{item.title}</h3><span className={`gr-badge ${item.verified ? "is-ok" : "is-muted"}`}>{verificationLabel(item.verification_status)}</span></div>
                  <p>{item.detail}</p>
                  <p className="gr-muted">来源 {GROWTH_SOURCE_NAMES[item.source] || item.source} · {formatGrowthTime(item.observed_at)}</p>
                  <p className="gr-muted">来源引用：{item.source_ref}{item.expires_at ? ` · 授权到期 ${formatGrowthTime(item.expires_at)}` : ""}</p>
                </article>
              ))}
            </div>
          )}
        </section>
      ) : null}

      {tab === "reports" ? (
        <section>
          <div className="gr-section-head"><h2>成长报告</h2><span className="gr-muted">当前仅提供基于已加载数据的规则汇总，AI 生成保持关闭</span></div>
          {overview ? (
            <article className="gr-card gr-report">
              <h3>阶段摘要（规则汇总）</h3>
              <p>截至 {formatGrowthTime(overview.generated_at)}，档案完整度 {Math.round(overview.profile_completion * 100)}%，进行中目标 {overview.active_goals.length} 个，进行中计划 {overview.active_plans.length} 个，能力证据 {overview.evidence_summary.total} 项（自我申报 {overview.evidence_summary.self_reported} 项，测评来源 {overview.evidence_summary.assessment_verified} 项）。</p>
              <h4>依据与来源</h4>
              <ul>
                <li>Career Platform：档案、目标、计划与版本历史（当前主要来源）</li>
                <li>Assessment：{sourceStatusLabel(overview.sync_status.assessment || "not_connected")}，仅允许最小化结果引用，不含分数或答案</li>
                <li>AICourse / DeepTutor：{sourceStatusLabel(overview.sync_status.aicourse || "not_connected")}，未接入前不生成课程/辅导结论</li>
              </ul>
              <p className="gr-muted">本页不保存报告副本；AI 辅助生成、发布确认和来源引用式结论需在后续阶段完成审批后再启用。</p>
            </article>
          ) : <div className="gr-empty"><p>成长总览暂不可用，无法生成规则汇总。</p></div>}
        </section>
      ) : null}

      {tab === "consents" ? (
        <section>
          <div className="gr-section-head"><h2>授权与隐私</h2><span className="gr-muted">顾问/教师只有在你明确授权且未过期时可查看指定范围；撤回立即生效</span></div>
          <form className="gr-form gr-create" onSubmit={(event) => void createConsent(event)}>
            <div className="gr-form-grid">
              <label>被授权人标识<input name="grantee_subject" required maxLength={128} placeholder="例如：advisor-001" /></label>
              <label>角色<select name="grantee_role" defaultValue="advisor"><option value="advisor">成长顾问</option><option value="teacher">教师/导师</option></select></label>
              <label>用途<input name="purpose" required maxLength={200} placeholder="例如：阶段辅导与计划复盘" /></label>
              <label>有效期<select name="expiry_days" defaultValue="30"><option value="7">7 天</option><option value="30">30 天</option><option value="90">90 天</option><option value="180">180 天</option><option value="365">365 天</option></select></label>
            </div>
            <fieldset className="gr-fieldset">
              <legend>授权范围</legend>
              <div className="gr-check-grid">
                {CONSENT_SCOPES.map(([value, label]) => (
                  <label key={value} className="gr-check"><input type="checkbox" name="scopes" value={value} defaultChecked={value === "profile:read" || value === "goals:read" || value === "plans:read"} />{label}</label>
                ))}
              </div>
            </fieldset>
            <button className="btn" type="submit" disabled={Boolean(busy)}>{busy === "consent-create" ? "授权中…" : "创建授权"}</button>
          </form>
          {!consents ? <p className="gr-muted">正在读取授权记录…</p> : consents.length === 0 ? (
            <div className="gr-empty"><p>还没有授权记录。你的档案默认只有本人可见。</p></div>
          ) : (
            <div className="gr-card-grid">
              {consents.map((consent) => (
                <article className="gr-card" key={consent.id}>
                  <div className="gr-card-head"><h3>{consent.grantee_subject}</h3><span className={`gr-badge ${consent.active ? "is-ok" : "is-muted"}`}>{consent.active ? "生效中" : "已失效/已撤回"}</span></div>
                  <p className="gr-muted">{consent.grantee_role === "teacher" ? "教师/导师" : "成长顾问"} · 用途：{consent.purpose}</p>
                  <p className="gr-muted">范围：{consent.scopes.map((scope) => CONSENT_SCOPES.find(([value]) => value === scope)?.[1] || scope).join("、")}</p>
                  <p className="gr-muted">到期：{formatGrowthTime(consent.expires_at)}{consent.revoked_at ? ` · 撤回于 ${formatGrowthTime(consent.revoked_at)}` : ""}</p>
                  {consent.active ? <button type="button" className="gr-link danger" disabled={Boolean(busy)} onClick={() => void revokeConsent(consent)}>撤回授权</button> : null}
                </article>
              ))}
            </div>
          )}
        </section>
      ) : null}
    </div>
  );
}
