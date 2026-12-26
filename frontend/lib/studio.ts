import type { PagePayload } from "@/lib/api";

export type StudioResult<T> = { ok: true; status: number; data: T } | { ok: false; status: number; detail: string; aborted?: boolean };

/** Raw content_site_bindings row as returned inside the admin detail. */
export type Binding = {
  site_id: string;
  entity_id?: string;
  locale: string;
  slug: string;
  edit_version: number;
  published_pointer: number | null;
  pinned_revision: number;
  visible: number;
  ordering: number;
  draft_override?: string | null;
  approved_override?: string | null;
  media_refs?: string | null;
  currentReleaseId?: string | null;
};

export function parseJson<T>(raw: string | null | undefined, fallback: T): T {
  if (!raw) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export type ContentItem = {
  entityId: string;
  alias?: string;
  type: string;
  slug: string;
  locale?: string;
  state: string;
  revision: number;
  editVersion: number;
  availability: string;
  archived?: boolean;
  ownerScope?: string;
  title?: string;
  siteIds?: string[];
  bindings?: Binding[];
  readOnlySource?: boolean;
};

export type ContentDetail = ContentItem & {
  payload?: Record<string, unknown>;
  digest?: string | null;
  previewPath?: string;
  sourceLocked?: string[];
  related?: { entityId: string; type: string; title: string }[];
  diff?: { currentDigest?: string | null; previousDigest?: string | null; changed?: boolean };
};

export type ReleaseItem = { releaseId: string; revision: number; slug: string; visible?: boolean; revoked: boolean; reviewedAt: string };

export type CandidateChange = {
  field: string;
  before: unknown;
  after: unknown;
  truncated?: boolean;
  beforeFull?: unknown;
  afterFull?: unknown;
};

export type Candidate = {
  siteId: string;
  entityId: string;
  entityType: string;
  locale: string;
  revision: number;
  revisionState: string;
  revisionDigest: string;
  entityGeneration: number;
  bindingVersion: number;
  pointerGeneration: number;
  currentReleaseId: string | null;
  snapshot: {
    revision: number;
    override: Record<string, unknown>;
    slug: string;
    visible: number;
    ordering: number;
    mediaRefs: string[];
    locale: string;
  };
  candidateDigest: string;
  currentRelease: { releaseId: string; revision: number; slug: string; reviewedAt?: string; reviewer?: string } | null;
  diff: CandidateChange[];
};

export type PreviewPage = {
  draft: true;
  siteId: string;
  locale: string;
  route: string;
  revision: number;
  bindingVersion: number;
  role: "reviewer" | "editor";
  facultyGrantPending: boolean;
  page: PagePayload & { typed?: PagePayload["typed"] & { draft?: boolean } };
};

export type OptionItem = {
  entityId: string;
  type: string;
  slug: string;
  code: string;
  title: string;
  hours?: number | null;
  state: string;
  revision: number;
  publishedOnSite: boolean;
  readOnlySource: boolean;
};

export type ConflictItem = {
  conflictId: string;
  entityId: string;
  siteId: string | null;
  kind: string;
  detail: string;
  state: "open" | "acknowledged" | "resolved";
  resolution?: string | null;
  resolvedBy?: string | null;
  resolvedAt?: string | null;
  createdAt?: string;
};

export type SiteMedia = { assetId: string; alt?: string; approvalState: string; license?: string; previewUrl?: string };

export type Scope = { tenantId?: string; organizationId?: string | null; siteId: string; locale: string; type?: string; entityId?: string };

/** Stable identity of what the operator is looking at. Every await re-checks it before touching state. */
export function scopeKey(scope: Scope): string {
  return [scope.tenantId || "", scope.organizationId || "", scope.siteId, scope.locale, scope.type || "", scope.entityId || ""].join("|");
}

const SEGMENT = /^[a-z0-9_-]{1,120}$/;
const CONFLICT_ID = /^[A-Za-z0-9_:-]{1,200}$/;

function seg(value: string): string {
  if (!SEGMENT.test(value)) throw new Error("invalid path segment");
  return value;
}

async function call<T>(path: string, init: RequestInit & { csrf?: string; json?: unknown } = {}): Promise<StudioResult<T>> {
  const headers: Record<string, string> = {};
  if (init.json !== undefined) headers["Content-Type"] = "application/json";
  if (init.csrf) headers["X-CSRF-Token"] = init.csrf;
  let response: Response;
  try {
    response = await fetch(path, {
      method: init.method || "GET",
      headers,
      body: init.json !== undefined ? JSON.stringify(init.json) : undefined,
      cache: "no-store",
      credentials: "same-origin",
      referrerPolicy: "no-referrer",
      signal: init.signal,
    });
  } catch (error) {
    const aborted = error instanceof DOMException && error.name === "AbortError";
    return { ok: false, status: 0, detail: aborted ? "aborted" : "network error", aborted };
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : `HTTP ${response.status}`;
    return { ok: false, status: response.status, detail };
  }
  return { ok: true, status: response.status, data: body as T };
}

function query(params: Record<string, string | number | boolean | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const studio = {
  list(params: { siteId: string; locale: string; type?: string; state?: string; q?: string; cursor?: string | null; limit?: number }, signal?: AbortSignal) {
    return call<{ items: ContentItem[]; nextCursor: string | null }>(`/api/admin/content${query(params)}`, { signal });
  },
  options(params: { siteId: string; type: string; locale: string; q?: string; cursor?: string | null; limit?: number }, signal?: AbortSignal) {
    return call<{ items: OptionItem[]; nextCursor: string | null }>(`/api/admin/content/options${query(params)}`, { signal });
  },
  detail(entityId: string, siteId: string, signal?: AbortSignal) {
    return call<ContentDetail>(`/api/admin/content/${seg(entityId)}${query({ siteId })}`, { signal });
  },
  releases(siteId: string, entityId: string, locale: string, signal?: AbortSignal) {
    return call<{ items: ReleaseItem[] }>(`/api/admin/sites/${seg(siteId)}/content/${seg(entityId)}/releases${query({ locale })}`, { signal });
  },
  candidate(siteId: string, entityId: string, locale: string, signal?: AbortSignal) {
    return call<Candidate>(`/api/admin/sites/${seg(siteId)}/content/${seg(entityId)}/candidate${query({ locale })}`, { signal });
  },
  createPreview(csrf: string, siteId: string, entityId: string, body: { locale: string; revision: number; bindingVersion: number }, signal?: AbortSignal) {
    return call<{ handle: string; expiresIn: number }>(`/api/admin/sites/${seg(siteId)}/content/${seg(entityId)}/preview`, {
      method: "POST",
      csrf,
      json: body,
      signal,
    });
  },
  readPreview(handle: string, signal?: AbortSignal) {
    if (!/^[A-Za-z0-9_-]{16,1900}\.[0-9a-f]{64}$/.test(handle)) {
      return Promise.resolve<StudioResult<PreviewPage>>({ ok: false, status: 400, detail: "invalid preview handle" });
    }
    return call<PreviewPage>(`/api/admin/content-preview/${handle}`, { signal });
  },
  publish(csrf: string, siteId: string, candidate: Pick<Candidate, "entityId" | "locale" | "bindingVersion" | "candidateDigest">) {
    return call<Binding>(`/api/admin/sites/${seg(siteId)}/content/publish`, {
      method: "POST",
      csrf,
      json: {
        entityId: candidate.entityId,
        locale: candidate.locale,
        expectedVersion: candidate.bindingVersion,
        candidateDigest: candidate.candidateDigest,
      },
    });
  },
  rollback(csrf: string, siteId: string, body: { entityId: string; locale: string; expectedVersion: number; releaseId: string }) {
    return call<Binding>(`/api/admin/sites/${seg(siteId)}/content/rollback`, { method: "POST", csrf, json: body });
  },
  unpublish(csrf: string, siteId: string, body: { entityId: string; locale: string; expectedVersion: number }) {
    return call<Binding>(`/api/admin/sites/${seg(siteId)}/content/unpublish`, { method: "POST", csrf, json: body });
  },
  bind(
    csrf: string,
    siteId: string,
    body: {
      entityId: string;
      locale: string;
      pinnedRevision: number;
      slug: string;
      expectedVersion: number | null;
      override: Record<string, unknown> | null;
      visible: boolean;
      ordering: number;
      mediaRefs: string[];
    },
  ) {
    return call<Binding>(`/api/admin/sites/${seg(siteId)}/content/bind`, { method: "POST", csrf, json: body });
  },
  revise(csrf: string, entityId: string, body: { expectedEditVersion: number; payload: Record<string, unknown> }) {
    return call<ContentDetail & { unchanged?: boolean }>(`/api/admin/content/${seg(entityId)}/revisions`, { method: "POST", csrf, json: body });
  },
  transition(
    csrf: string,
    entityId: string,
    action: "submit" | "approve" | "reject" | "withdraw" | "archive",
    body: { expectedEditVersion: number; reason?: string; confirmImpact?: boolean },
  ) {
    return call<ContentDetail>(`/api/admin/content/${seg(entityId)}/${action}`, { method: "POST", csrf, json: body });
  },
  siteMedia(siteId: string, signal?: AbortSignal) {
    return call<{ media: SiteMedia[] }>(`/api/admin/sites/${seg(siteId)}/media`, { signal });
  },
  conflicts(includeResolved: boolean, signal?: AbortSignal) {
    return call<{ items: ConflictItem[] }>(`/api/admin/content/conflicts${query({ includeResolved: includeResolved ? "true" : undefined })}`, { signal });
  },
  resolveConflict(csrf: string, conflictId: string, resolution: "acknowledge" | "unbind" | "clone_to_site_owner" | "archive_entity") {
    if (!CONFLICT_ID.test(conflictId)) {
      return Promise.resolve<StudioResult<ConflictItem>>({ ok: false, status: 400, detail: "invalid conflict id" });
    }
    return call<ConflictItem>(`/api/admin/content/conflicts/${conflictId}/resolve`, { method: "POST", csrf, json: { resolution } });
  },
};

/** Messages that never echo details the server refused to disclose. */
export function describeFailure(result: { status: number; detail: string }): string {
  if (result.status === 403 || result.status === 404) return "无权访问或对象不存在";
  if (result.status === 409) return `版本已变化：${result.detail}`;
  if (result.status === 422) return `字段校验失败：${result.detail}`;
  if (result.status === 503) return "依赖服务暂不可用，请稍后再试或改为咨询";
  if (result.status === 0) return "网络错误";
  return result.detail || `请求失败（${result.status}）`;
}

export function randomModuleId(existing: Set<string>): string {
  for (;;) {
    const bytes = new Uint8Array(6);
    crypto.getRandomValues(bytes);
    const id = `m-${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
    if (!existing.has(id)) return id;
  }
}
