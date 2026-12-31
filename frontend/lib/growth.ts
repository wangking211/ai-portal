export type GrowthProfile = {
  id: string | null;
  exists: boolean;
  life_stage: string;
  interests: string[];
  self_reported_abilities: string[];
  constraints: string[];
  target_countries: string[];
  target_majors: string[];
  birth_year: number | null;
  is_minor: boolean | null;
  guardian_required: boolean;
  growth_subject_ref: string | null;
  skill_tags: string[];
  target_roles: string[];
  matching_consent: boolean;
  version: number;
  created_at: string | null;
  updated_at: string | null;
};

export type GrowthGoal = {
  id: string;
  title: string;
  kind: string;
  start_date: string | null;
  end_date: string | null;
  alternative: string;
  status: string;
  source: string;
  source_ref: string | null;
  version: number;
  created_at: string | null;
  updated_at: string | null;
};

export type GrowthActionBinding = {
  id: string;
  action_id?: string;
  provider: string;
  resource_ref: string;
  grant_ref?: string | null;
  status: string;
  verification?: string;
  version?: number;
};

export type GrowthAction = {
  id: string;
  revision_id: string | null;
  milestone_id: string | null;
  action_ref: string | null;
  title: string;
  details: string;
  kind: string;
  provider: string;
  due_date: string | null;
  window_start: string | null;
  window_end: string | null;
  resource_ref: string | null;
  resource_grant_ref: string | null;
  state: string;
  check_in: string | null;
  version: number;
  bindings?: GrowthActionBinding[];
  updated_at?: string | null;
};

export type GrowthMilestone = {
  id: string;
  milestone_key: string | null;
  position: number;
  title: string;
  outcome: string;
  level: string;
  parent_milestone_key: string | null;
  estimated_minutes: number | null;
  start_date: string | null;
  end_date: string | null;
};

export type GrowthRevision = {
  id: string;
  plan_id: string;
  goal_id: string | null;
  revision_number: number;
  status: string;
  title: string;
  goal: string;
  target_role_label: string | null;
  horizon_start: string | null;
  horizon_end: string | null;
  version: number;
  submitted_at: string | null;
  approved_at: string | null;
  activated_at: string | null;
  rejected_at: string | null;
  milestones: GrowthMilestone[];
  actions: GrowthAction[];
};

export type GrowthPlan = {
  id: string;
  title: string;
  goal: string;
  kind: string;
  target_role_label: string | null;
  state: string;
  source_refs: string[];
  accepted_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  active_revision_id: string | null;
  latest_revision_id: string | null;
  latest_revision_status: string | null;
  actions: GrowthAction[];
  revisions?: GrowthRevision[];
  progress?: { actions_total: number; actions_completed: number; completion: number };
};

export type GrowthEvidenceItem = {
  id: string;
  source: string;
  source_ref: string;
  source_version?: string | null;
  evidence_kind: string;
  evidence_type: string;
  quality: string;
  status: string;
  official_certification: boolean;
  mastery_claimed: false;
  grant_ref?: string | null;
  purpose?: string | null;
  observed_at: string | null;
  expires_at: string | null;
  plan_revision_ref?: string | null;
  action_ref?: string | null;
  revoked_at?: string | null;
};

export type GrowthGrant = {
  id: string;
  grant_ref: string;
  grantee_type: string;
  grantee_ref: string;
  purpose: string;
  scopes: string[];
  status: string;
  issued_by: string;
  verification_ref: string | null;
  crosswalk_ref: string | null;
  effective_from: string | null;
  expires_at: string | null;
  created_at: string | null;
  revoked_at: string | null;
};

export type GrowthOverview = {
  schema: string;
  organizationId?: string;
  projectionVersion?: string;
  requestId?: string;
  generated_at: string;
  profile_completion: number;
  profile: GrowthProfile;
  active_goals: GrowthGoal[];
  active_plans: GrowthPlan[];
  pending_actions: {
    plan_id: string;
    plan_title: string;
    action_id: string;
    title: string;
    details: string;
    kind: string;
    provider: string;
    state: string;
    due_date: string | null;
    check_in: string | null;
    version: number;
  }[];
  recent_events: GrowthTimelineItem[];
  evidence_summary: {
    total: number;
    self_reported: number;
    official: number;
    available: number;
  };
  sync_status: Record<string, string>;
  capabilities?: Record<string, unknown>;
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

export const LIFE_STAGES: [string, string][] = [
  ["UNSPECIFIED", "未设置"],
  ["YOUTH", "青少年"],
  ["HIGH_SCHOOL", "高中阶段"],
  ["UNIVERSITY", "大学阶段"],
  ["VOCATIONAL", "职业教育"],
  ["EARLY_CAREER", "职场初期"],
  ["CAREER_PROFESSIONAL", "职业发展"],
  ["CAREER_TRANSITION", "职业转型"],
  ["ENTREPRENEURSHIP", "创业"],
  ["OTHER", "其他"],
];

export const GOAL_KINDS: [string, string][] = [
  ["SKILL_GROWTH", "技能成长"],
  ["CAREER", "职业发展"],
  ["CAREER_TRANSITION", "职业转型"],
  ["UNIVERSITY_DEGREE", "大学学历"],
  ["OVERSEAS_UNDERGRAD", "海外本科"],
  ["ENTREPRENEURSHIP", "创业"],
  ["OTHER", "其他"],
];

export const GOAL_STATUSES: [string, string][] = [
  ["DRAFT", "草稿"],
  ["ACTIVE", "进行中"],
  ["PAUSED", "暂停"],
  ["COMPLETED", "已完成"],
  ["ARCHIVED", "已归档"],
];

export const MILESTONE_LEVELS: [string, string][] = [
  ["YEAR", "年度"],
  ["SEMESTER", "学期"],
  ["MONTH", "月份"],
  ["WEEK", "每周"],
];

export const ACTION_KINDS: [string, string][] = [
  ["TASK", "任务"],
  ["COURSE", "课程学习"],
  ["PRACTICE", "练习"],
  ["PROJECT", "项目实践"],
  ["ASSESSMENT", "测评"],
  ["ADVISOR", "顾问沟通"],
  ["OTHER", "其他"],
];

export const ACTION_PROVIDERS: [string, string][] = [
  ["MANUAL", "手动记录"],
  ["AICOURSE", "AICourse"],
  ["DEEPTUTOR", "DeepTutor"],
  ["ASSESSMENT", "Assessment"],
  ["CAREER", "Career"],
  ["MINDOS", "MindOS"],
  ["OTHER", "其他"],
];

export const ACTION_TRANSITIONS: Record<string, string[]> = {
  PROPOSED: ["READY", "IN_PROGRESS", "CANCELLED"],
  READY: ["IN_PROGRESS", "COMPLETED", "SKIPPED", "CANCELLED"],
  IN_PROGRESS: ["COMPLETED", "SKIPPED"],
  COMPLETED: [],
  SKIPPED: [],
  CANCELLED: [],
};

export const ACTION_STATE_LABELS: Record<string, string> = {
  PROPOSED: "待确认",
  READY: "可开始",
  IN_PROGRESS: "进行中",
  COMPLETED: "已完成",
  SKIPPED: "已跳过",
  CANCELLED: "已取消",
};

export const REVISION_STATUS_LABELS: Record<string, string> = {
  DRAFT: "草稿",
  REVIEW: "待确认",
  ACTIVE: "已生效",
  REJECTED: "已拒绝",
  SUPERSEDED: "已被替换",
};

export const GRANT_TYPES: [string, string][] = [
  ["ADVISOR", "成长顾问"],
  ["TEACHER", "教师"],
  ["MENTOR", "项目导师"],
];

export const GRANT_POLICIES: Record<string, { purpose: string; scopes: [string, string][]; needsVerification?: boolean }> = {
  ADVISOR: {
    purpose: "advisor_coaching",
    scopes: [
      ["context:read", "查看顾问上下文"],
      ["goals:read", "查看成长目标"],
      ["plan:read", "查看成长计划"],
      ["plan:draft", "起草计划修订"],
      ["review:draft", "起草阶段复盘"],
    ],
  },
  TEACHER: {
    purpose: "training_delivery",
    scopes: [["assigned:training", "查看被分配的教学任务"]],
    needsVerification: true,
  },
  MENTOR: {
    purpose: "mentor_feedback",
    scopes: [
      ["evidence:project", "查看项目证据"],
      ["assigned:project_feedback", "提供项目反馈"],
    ],
    needsVerification: true,
  },
};

export const GRANT_SCOPE_LABELS: Record<string, string> = {
  "context:read": "查看顾问上下文",
  "goals:read": "查看成长目标",
  "plan:read": "查看成长计划",
  "plan:draft": "起草计划修订",
  "review:draft": "起草阶段复盘",
  "assigned:training": "查看被分配的教学任务",
  "evidence:project": "查看项目证据",
  "assigned:project_feedback": "提供项目反馈",
};

export const EVIDENCE_TYPE_LABELS: Record<string, string> = {
  SELF_REPORTED: "自我申报",
  ACTIVITY_COMPLETED: "活动完成",
  LEARNING_COMPLETION: "学习完成",
  OFFICIAL_ASSESSMENT: "正式测评",
  ASSESSMENT_VERIFIED: "测评来源已验证",
  MENTOR_REVIEWED: "导师审核",
  MENTOR_FEEDBACK: "导师反馈",
  UNVERIFIED: "未验证",
};

export const EVIDENCE_STATUS_LABELS: Record<string, string> = {
  AVAILABLE: "可用",
  UNVERIFIED: "未验证",
  STALE: "已过期",
  REVOKED: "已撤销",
  UNAVAILABLE: "不可用",
};

export const SYNC_STATUS_LABELS: Record<string, string> = {
  ok: "正常",
  not_connected: "未接入",
  unverified: "已配置但未验证",
  temporarily_unavailable: "暂不可用",
  unavailable: "不可用",
  blocked: "受阻",
  available: "可用",
  manual_only: "仅手动",
};

export const SYNC_SOURCE_NAMES: Record<string, string> = {
  career: "Career 成长档案",
  assessment: "Assessment 测评",
  aicourse: "AICourse 课程",
  deeptutor: "DeepTutor 辅导",
  advisory: "AI 顾问建议",
  works: "作品中心",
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

export function optionLabel(options: [string, string][], value: string): string {
  return options.find(([key]) => key === value)?.[1] || value;
}

export function stateLabel(value: string): string {
  return optionLabel(GOAL_STATUSES, value);
}

export function actionStateLabel(value: string): string {
  return ACTION_STATE_LABELS[value] || value;
}

export function planStateLabel(value: string): string {
  const labels: Record<string, string> = {
    PROPOSED: "待确认",
    ACTIVE: "进行中",
    PAUSED: "暂停",
    COMPLETED: "已完成",
    ARCHIVED: "已归档",
  };
  return labels[value] || value;
}

export function revisionStatusLabel(value: string): string {
  return REVISION_STATUS_LABELS[value] || value;
}

export function evidenceTypeLabel(value: string): string {
  return EVIDENCE_TYPE_LABELS[value] || value;
}

export function evidenceStatusLabel(value: string): string {
  return EVIDENCE_STATUS_LABELS[value] || value;
}

export function syncStatusLabel(value: string): string {
  return SYNC_STATUS_LABELS[value] || value;
}
