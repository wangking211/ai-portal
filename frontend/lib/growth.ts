export type GrowthSourceState = "ok" | "not_connected" | "temporarily_unavailable" | "unavailable" | "blocked";

export type GrowthSyncStatus = Record<string, GrowthSourceState | string>;

export type GrowthProfile = {
  id: string | null;
  exists: boolean;
  display_name: string | null;
  current_stage: string | null;
  completion: number;
  version: number;
  updated_at: string | null;
  education_experiences: {
    institution: string;
    program?: string;
    start_year?: number | null;
    end_year?: number | null;
    status?: string;
  }[];
  learning_experiences: {
    title: string;
    provider?: string;
    period?: string;
    summary?: string;
  }[];
  interests: string[];
  target_preferences: {
    target_roles?: string[];
    preferred_industries?: string[];
    learning_preferences?: string[];
  };
  skill_self_assessments: {
    skill: string;
    level: string;
    evidence_note?: string;
  }[];
};

export type GrowthGoal = {
  id: string;
  goal_type: string;
  title: string;
  description: string;
  target_date: string | null;
  priority: string;
  status: string;
  version: number;
  created_at: string | null;
  updated_at: string | null;
};

export type TaskSource = {
  system: string;
  type: string;
  ref: string;
  label?: string;
  url?: string | null;
};

export type GrowthTask = {
  id: string;
  title: string;
  details?: string;
  owner_label?: string;
  planned_date?: string | null;
  status: string;
  source?: TaskSource | null;
};

export type GrowthMilestone = {
  id: string;
  phase_id: string | null;
  title: string;
  description: string;
  owner_label: string;
  planned_date: string | null;
  status: string;
  reflection: string;
  evidence_summary: string;
  tasks: GrowthTask[];
};

export type GrowthPhase = {
  id: string;
  title: string;
  description: string;
  position: number;
  target_date: string | null;
  status: string;
  milestones: GrowthMilestone[];
};

export type GrowthPlan = {
  id: string;
  title: string;
  summary: string;
  goal_id: string | null;
  status: string;
  version: number;
  start_date: string | null;
  target_date: string | null;
  reflection_summary: string;
  progress: {
    milestones_total: number;
    milestones_completed: number;
    tasks_total: number;
    tasks_completed: number;
    completion: number;
  };
  phases: GrowthPhase[];
  created_at: string | null;
  updated_at: string | null;
};

export type GrowthTimelineItem = {
  id: string;
  source: string;
  type: string;
  title: string;
  detail: string;
  source_ref: string;
  occurred_at: string | null;
  verification_status: string;
  verified: boolean;
};

export type GrowthEvidenceItem = {
  id: string;
  source: string;
  type: string;
  title: string;
  detail: string;
  source_ref: string;
  verification_status: string;
  verified: boolean;
  observed_at: string | null;
  expires_at?: string;
};

export type GrowthOverview = {
  schema: string;
  subject_id: string;
  tenant_id: string;
  generated_at: string;
  organizationId?: string;
  projectionVersion?: string;
  requestId?: string;
  profile_completion: number;
  profile: GrowthProfile;
  active_goals: GrowthGoal[];
  active_plans: GrowthPlan[];
  pending_actions: {
    task_id: string;
    plan_id: string;
    plan_title: string;
    phase_id: string;
    phase_title: string;
    milestone_id: string;
    milestone_title: string;
    title: string;
    status: string;
    planned_date: string | null;
    owner_label: string;
    source: TaskSource | null;
  }[];
  recent_events: GrowthTimelineItem[];
  evidence_summary: {
    total: number;
    self_reported: number;
    assessment_verified: number;
  };
  sync_status: GrowthSyncStatus;
};

export type GrowthConsent = {
  id: string;
  grantee_subject: string;
  grantee_role: string;
  purpose: string;
  scopes: string[];
  granted_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  active: boolean;
};

export const GROWTH_SOURCE_LABELS: Record<string, string> = {
  ok: "正常",
  not_connected: "未接入",
  temporarily_unavailable: "暂不可用",
  unavailable: "不可用",
  blocked: "受阻",
};

export const GROWTH_SOURCE_NAMES: Record<string, string> = {
  career: "Career 成长档案",
  assessment: "Assessment 测评",
  aicourse: "AICourse 课程",
  deeptutor: "DeepTutor 辅导",
  portfolio: "作品/项目",
};

export const GROWTH_ERROR_COPY: Record<string, string> = {
  "growth source unavailable": "成长数据源暂不可用，未展示任何虚假的空进度或零值。",
  "growth source denied": "当前账号无权访问成长数据。",
  "growth version conflict": "数据已在其他页面更新，请刷新后重试。",
  "growth precondition required": "缺少版本信息，请刷新后重试。",
  "growth conflict": "操作冲突，请刷新后重试。",
  "invalid growth request": "请求字段无效，请检查后重试。",
  "growth resource not found": "记录不存在或已被移除。",
  "no valid session": "登录会话已失效，请重新登录。",
};

export const GROWTH_VERIFICATION_LABELS: Record<string, string> = {
  self_reported: "自我申报",
  assessment_verified: "测评来源已验证",
  course_issued: "课程颁发",
  mentor_reviewed: "导师审核",
  project_verified: "项目验证",
};

export function growthErrorDetail(payload: unknown): string {
  if (!payload || typeof payload !== "object") return "";
  const detail = (payload as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  return "";
}

export function growthErrorText(status: number, detail: string, fallback = "操作未完成，请稍后重试。"): string {
  if (status === 401) return GROWTH_ERROR_COPY["no valid session"];
  if (detail && GROWTH_ERROR_COPY[detail]) return GROWTH_ERROR_COPY[detail];
  if (detail) return detail;
  if (status === 412) return GROWTH_ERROR_COPY["growth version conflict"];
  if (status === 428) return GROWTH_ERROR_COPY["growth precondition required"];
  if (status === 409) return GROWTH_ERROR_COPY["growth conflict"];
  if (status === 404) return GROWTH_ERROR_COPY["growth resource not found"];
  if (status === 422 || status === 400) return GROWTH_ERROR_COPY["invalid growth request"];
  if (status === 0 || status >= 500) return GROWTH_ERROR_COPY["growth source unavailable"];
  return fallback;
}

export function splitList(value: string): string[] {
  return Array.from(new Set(value.split(/[,，\n]/).map((item) => item.trim()).filter(Boolean)));
}

export function formatGrowthTime(value: string | null | undefined): string {
  if (!value) return "—";
  const text = value.replace("T", " ").slice(0, 16);
  return text || "—";
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `growth-${crypto.randomUUID()}`;
  }
  return `growth-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

export function taskSourceLabel(source: TaskSource | null | undefined): string {
  if (!source) return "无来源链接";
  return `${source.system} · ${source.type} · ${source.label || source.ref}`;
}

export function statusLabel(value: string): string {
  const labels: Record<string, string> = {
    ACTIVE: "进行中",
    ACHIEVED: "已达成",
    PAUSED: "已暂停",
    ARCHIVED: "已归档",
    DRAFT: "草稿",
    COMPLETED: "已完成",
    IN_PROGRESS: "进行中",
    NOT_STARTED: "未开始",
    PLANNED: "计划中",
    BLOCKED: "受阻",
    CANCELLED: "已取消",
    TODO: "待办",
    DONE: "已完成",
    SKIPPED: "已跳过",
  };
  return labels[value] || value;
}
