export type WorkListing = {
  listingId: string;
  siteId: string;
  slug: string;
  title: string;
  summary: string;
  category: string;
  state: string;
  editVersion: number;
  reviewNote?: string | null;
  sourceStatus?: string;
  ownerProduct: string;
  workId: string;
  revisionId: string;
  digest: string;
  grantRef: string;
  grantVersion: number;
  authorSubjectId: string;
  creatorNames?: string[];
  featured?: boolean;
  sortOrder?: number;
  createdAt?: string | null;
  updatedAt?: string | null;
  publishedAt?: string | null;
};

export type EligibleWork = {
  ownerProduct: string;
  workId: string;
  revisionId: string;
  title: string;
  summary: string;
  category: string;
  reviewKind: string;
  permission: string;
  adultVerified: boolean;
  teamConsentsComplete: boolean;
};

export type WorkspaceSite = {
  siteId: string;
  slug: string;
  label: string;
};

export type GrowthWorkItem = {
  listingId: string;
  slug: string;
  title: string;
  summary: string;
  category: string;
  state: string;
  source: string;
  ownerProduct: string;
  revisionId: string;
  editVersion: number;
  createdAt: string | null;
  updatedAt: string | null;
  publishedAt: string | null;
  featured: boolean;
  reviewNote?: string | null;
};

export type GrowthWorksSummary = {
  generated_at: string;
  sourceStatus: string;
  counts: {
    total: number;
    draft: number;
    reviewing: number;
    published: number;
    needs_attention: number;
    source_denied: number;
  };
  featured: GrowthWorkItem[];
  recent: GrowthWorkItem[];
  incomplete: GrowthWorkItem[];
};

export const WORK_STATE_LABELS: Record<string, string> = {
  draft: "草稿",
  rejected: "待完善",
  in_review: "审核中",
  approved: "待发布",
  published: "已发布",
  withdrawn: "已撤回",
};

export const WORK_CATEGORY_LABELS: Record<string, string> = {
  software: "软件",
  hardware: "硬件",
  design: "设计",
  research: "研究",
  content: "内容",
};

export const WORK_SOURCE_LABELS: Record<string, string> = {
  aicourse: "AICourse",
  deeptutor: "DeepTutor",
  "reading-intelligence": "Reading Intelligence",
  "content-intelligence": "Content Intelligence",
  external: "外部链接",
};

export const WORK_SOURCE_OPTIONS: [string, string][] = [
  ["all", "全部来源"],
  ["aicourse", "AICourse"],
  ["deeptutor", "DeepTutor"],
  ["reading-intelligence", "Reading Intelligence"],
  ["content-intelligence", "Content Intelligence"],
  ["external", "外部链接"],
];

export const WORK_SOURCE_FILTER_NOTES: Record<string, string> = {
  deeptutor: "DeepTutor 辅导成果来源尚未接入，未展示替代数据。",
  "reading-intelligence": "Reading Intelligence 成果来源尚未接入，未展示替代数据。",
  "content-intelligence": "Content Intelligence 成果来源尚未接入，未展示替代数据。",
  external: "外部链接来源尚未接入；当前仅允许源授权作品进入作品中心。",
};

export const WORK_PERMISSION_LABELS: Record<string, string> = {
  public_showcase: "公开作品展示（public_showcase）",
  org_showcase: "机构展厅（org_showcase）",
  private_portfolio: "个人作品集（private_portfolio）",
  commercial: "商业授权（commercial）",
  recruitment_share: "招聘分享（recruitment_share）",
};

export const WORK_SOURCE_STATUS_LABELS: Record<string, string> = {
  AVAILABLE: "可回源核验",
  UNAVAILABLE: "来源不可用",
  DENIED: "授权已失效",
  WITHDRAWN: "已撤回",
  UNKNOWN: "待核验",
};

export function workStateLabel(state: string): string {
  return WORK_STATE_LABELS[state] || state;
}

export function workCategoryLabel(category: string): string {
  return WORK_CATEGORY_LABELS[category] || category || "其他";
}

export function workSourceFromProduct(ownerProduct: string): string {
  return ownerProduct === "ai-course" ? "aicourse" : ownerProduct || "external";
}

export function workSourceLabel(source: string): string {
  return WORK_SOURCE_LABELS[source] || source || "未知来源";
}

export function workPermissionLabel(permission: string): string {
  return WORK_PERMISSION_LABELS[permission] || permission;
}

export function workSourceStatusLabel(status: string | undefined | null): string {
  return WORK_SOURCE_STATUS_LABELS[status || "UNKNOWN"] || status || "待核验";
}

export function formatWorkTime(value: string | null | undefined): string {
  if (!value) return "—";
  return value.slice(0, 16).replace("T", " ");
}

export function workStateTone(state: string): string {
  if (state === "published") return "is-ready";
  if (state === "in_review" || state === "approved") return "is-pending";
  if (state === "rejected") return "is-unavailable";
  if (state === "withdrawn") return "is-not-connected";
  return "is-draft";
}

export function workSourceTone(status: string | undefined | null): string {
  if (status === "AVAILABLE") return "is-ready";
  if (status === "DENIED" || status === "UNAVAILABLE") return "is-unavailable";
  return "is-not-connected";
}
