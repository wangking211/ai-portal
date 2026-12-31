import { headers } from "next/headers";

const API_BASE = process.env.PORTAL_API_BASE || "http://127.0.0.1:8080";

function internalHeaders(host: string, extra: Record<string, string> = {}) {
  const token = process.env.AI_PORTAL_PROXY_TOKEN || "";
  const stagingToken = process.env.AI_PORTAL_STAGING_ACCESS_TOKEN || "";
  return {
    "X-Portal-Site-Host": host,
    ...(token ? { "X-Portal-Internal-Token": token } : {}),
    ...(stagingToken ? { "X-Portal-Staging-Token": stagingToken } : {}),
    ...extra,
  };
}

export type MediaAsset = {
  url: string;
  alt: string;
  width: number;
  height: number;
  mime: string;
  srcSet?: string;
  approvalState?: string;
};

export type BlockAction = { label: string; href: string };

export type BlockItem = {
  title?: string;
  name?: string;
  body?: string;
  summary?: string;
  category?: string;
  href?: string;
  status?: string;
  assetId?: string;
  productId?: string;
};

export type Block = {
  id?: string;
  type: string;
  kicker?: string;
  title?: string;
  body?: string;
  href?: string;
  label?: string;
  assetId?: string;
  variant?: string;
  actions?: BlockAction[];
  items?: BlockItem[];
  entityId?: string;
  revision?: number;
  resolved?: TypedCard & { payload?: Record<string, unknown> };
};

export type TypedCard = {
  entityId: string;
  type: string;
  slug: string;
  href: string;
  title: string;
  summary: string;
  hours?: number | null;
  audience?: string | null;
  category?: string | null;
  availability?: string;
  aiLabeled?: boolean;
  courseSelection?: string | null;
};

export type TypedPayload = {
  kind: string;
  items?: TypedCard[];
  item?: TypedCard & {
    payload: Record<string, unknown>;
    revision: number;
    availability: string;
    enrollOpen: boolean;
    consultOnly: boolean;
    courses?: { id: string; slug: string | null; title: string; hours: number | null; unpublished?: boolean }[];
    facultyPending?: boolean;
  };
};

export type PagePayload = { seo: { title: string; description: string }; blocks: Block[]; schemaVersion?: string; typed?: TypedPayload };

export type SitePayload = {
  siteId: string;
  locale: string;
  theme: string;
  brand: string;
  icp?: string;
  copyright?: string;
  defaultSeo?: { title: string; description: string } | null;
  workspaceUrl?: string | null;
  revision: number;
  schemaVersion?: string;
  navigation: { label: string; path: string }[];
  pages: Record<string, PagePayload>;
  media?: Record<string, MediaAsset>;
  availableLocales?: string[];
  canonical?: string;
};

export type PublicPagePayload = {
  siteId: string;
  locale: string;
  revision: number;
  route: string;
  page: PagePayload;
  typed?: TypedPayload;
  site: {
    brand: string;
    theme: string;
    navigation: { label: string; path: string }[];
    icp?: string;
    copyright?: string;
    locale: string;
    workspaceUrl?: string | null;
    mobileNav?: { label: string; path: string }[];
    layout?: string;
    youthGate?: boolean;
  };
  media: Record<string, MediaAsset>;
  canonical: string;
  languages: Record<string, string>;
  robots: string;
};

export async function requestHost(): Promise<string> {
  const incoming = await headers();
  return incoming.get("host") || "127.0.0.1";
}

export async function fetchTalentDirectory(): Promise<{ siteId: string; brand: string; href: string; phase?: string }[]> {
  const host = await requestHost();
  const response = await fetch(`${API_BASE}/api/public/talent-directory`, {
    headers: internalHeaders(host),
    cache: "no-store",
  });
  if (!response.ok) return [];
  const payload = (await response.json()) as { items?: { siteId: string; brand: string; href: string; phase?: string }[] };
  return payload.items || [];
}

export async function fetchPublicSite(locale?: string): Promise<SitePayload | null> {
  const host = await requestHost();
  const query = locale ? `?locale=${encodeURIComponent(locale)}` : "";
  const response = await fetch(`${API_BASE}/api/public/site${query}`, {
    headers: internalHeaders(host),
    cache: "no-store",
  });
  if (!response.ok) {
    return null;
  }
  return response.json();
}

export async function fetchPublicPage(route: string, locale?: string): Promise<PublicPagePayload | null> {
  const host = await requestHost();
  const query = new URLSearchParams({ route });
  if (locale) query.set("locale", locale);
  const response = await fetch(`${API_BASE}/api/public/pages?${query.toString()}`, {
    headers: internalHeaders(host),
    cache: "no-store",
  });
  if (!response.ok) {
    return null;
  }
  return response.json();
}

export async function fetchPortalText(path: string): Promise<{ status: number; body: string; contentType: string }> {
  const host = await requestHost();
  const response = await fetch(`${API_BASE}${path}`, {
    headers: internalHeaders(host),
    cache: "no-store",
  });
  return {
    status: response.status,
    body: await response.text(),
    contentType: response.headers.get("content-type") || "text/plain",
  };
}

export type WorkspaceOrganization = {
  organization_id: string;
  name: string;
  active?: boolean;
  status?: string;
};

export type WorkspaceMe = {
  sub: string;
  displayName: string;
  tenantId: string;
  organizationId: string;
  organizations: WorkspaceOrganization[];
  roles: string[];
  entitlements: string[];
  effectiveEntitlements?: string[];
  entitlementState?: string;
  csrfToken: string;
  requestAccessUrl?: string;
  decisionVersion?: string;
};

export type WorkspaceApp = {
  productId: string;
  displayName: string;
  summary: string;
  status: string;
  category?: string;
  appStatus?: "allowed" | "not_entitled" | "unavailable" | "not_connected";
  reason?: string;
  launchable?: boolean;
  entitled?: boolean;
};

export type WorkspaceCatalog = {
  organizationId: string;
  apps: WorkspaceApp[];
  discovery?: WorkspaceApp[];
  recent?: { product_id: string; launched_at: string }[];
  entitlements?: string[];
  entitlementState?: string;
  requestAccessUrl?: string;
  decisionVersion?: string;
};

export type ApiResult<T> =
  | { ok: true; status: number; data: T }
  | { ok: false; status: number };

async function fetchJsonResult<T>(path: string, cookie: string | null): Promise<ApiResult<T>> {
  if (!cookie) return { ok: false, status: 401 };
  const host = await requestHost();
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      headers: internalHeaders(host, { Cookie: cookie }),
      cache: "no-store",
      signal: AbortSignal.timeout(6000),
    });
    if (!response.ok) return { ok: false, status: response.status };
    return { ok: true, status: response.status, data: (await response.json()) as T };
  } catch {
    return { ok: false, status: 0 };
  }
}

export async function fetchMeResult(cookie: string | null): Promise<ApiResult<WorkspaceMe>> {
  return fetchJsonResult<WorkspaceMe>("/api/me", cookie);
}

export async function fetchAppsResult(cookie: string | null): Promise<ApiResult<WorkspaceCatalog>> {
  return fetchJsonResult<WorkspaceCatalog>("/api/apps", cookie);
}

export async function fetchMe(cookie: string | null) {
  const result = await fetchMeResult(cookie);
  return result.ok ? result.data : null;
}

export async function fetchApps(cookie: string | null) {
  const result = await fetchAppsResult(cookie);
  return result.ok ? result.data : null;
}

export type MyServiceComponent = {
  componentId: string;
  product: string;
  componentType: string;
  sourceRef: string | null;
  grantRef: string | null;
  status: string;
  startsAt: string | null;
  expiresAt: string | null;
  remainingUsage: number | null;
  usageUnit: string | null;
  launchProductId: string | null;
  reason: string | null;
};

export type MyServiceNextAction = {
  kind: "launch" | "renew" | "detail" | "none";
  label: string | null;
  productId: string | null;
};

export type MyService = {
  serviceId: string;
  offerId: string;
  offerVersion: string;
  displayName: string;
  status: string;
  expiringSoon?: boolean;
  orderRef: string | null;
  orderLineRef: string | null;
  purchasedAt: string | null;
  startsAt: string | null;
  expiresAt: string | null;
  components: MyServiceComponent[];
  nextAction: MyServiceNextAction | null;
};

export type MyServicesProjection = {
  projectionVersion: string;
  sourceVersion: string;
  fetchedAt: string;
  organizationId: string;
  requestId?: string | null;
  services: MyService[];
};

export async function fetchMyServicesResult(cookie: string | null): Promise<ApiResult<MyServicesProjection>> {
  return fetchJsonResult<MyServicesProjection>("/api/my-services", cookie);
}

export async function fetchAdminSites(cookie: string | null) {
  if (!cookie) return null;
  const host = await requestHost();
  const response = await fetch(`${API_BASE}/api/admin/sites`, {
    headers: internalHeaders(host, { Cookie: cookie }),
    cache: "no-store",
  });
  if (!response.ok) return null;
  return response.json();
}

export type ShowcasePublic = {
  schema_version: string;
  slug: string;
  title: string;
  summary: string;
  category: string;
  creators: { display_name: string; profile_slug: string; role: string }[];
  preview?: { media_id: string; alt: string } | null;
  review_kind: string;
  institution_display_name?: string | null;
  published_at?: string | null;
  commercial_availability: string;
  profile_slug?: string | null;
  experience_href?: string | null;
};

export async function fetchPublicWorks(params: { category?: string; q?: string } = {}): Promise<{ status: number; items: ShowcasePublic[]; nextCursor: number | null }> {
  const host = await requestHost();
  const query = new URLSearchParams();
  if (params.category) query.set("category", params.category);
  if (params.q) query.set("q", params.q);
  const suffix = query.toString() ? `?${query.toString()}` : "";
  const response = await fetch(`${API_BASE}/api/public/works${suffix}`, {
    headers: internalHeaders(host),
    cache: "no-store",
  });
  if (!response.ok) return { status: response.status, items: [], nextCursor: null };
  const payload = (await response.json()) as { items?: ShowcasePublic[]; nextCursor?: number | null };
  return { status: 200, items: payload.items || [], nextCursor: payload.nextCursor ?? null };
}

export async function fetchPublicWork(slug: string): Promise<{ status: number; item: ShowcasePublic | null }> {
  const host = await requestHost();
  const response = await fetch(`${API_BASE}/api/public/works/${encodeURIComponent(slug)}`, {
    headers: internalHeaders(host),
    cache: "no-store",
  });
  if (!response.ok) return { status: response.status, item: null };
  return { status: 200, item: (await response.json()) as ShowcasePublic };
}

export async function fetchPublicProfile(slug: string): Promise<{ status: number; profile: { slug: string; display_name: string; headline: string; works: ShowcasePublic[]; career_works?: Array<{ title: string; summary: string; category: string; role: string }> } | null }> {
  const host = await requestHost();
  const response = await fetch(`${API_BASE}/api/public/profiles/${encodeURIComponent(slug)}`, {
    headers: internalHeaders(host),
    cache: "no-store",
  });
  if (!response.ok) return { status: response.status, profile: null };
  return { status: 200, profile: await response.json() };
}

export async function fetchOrgWorks(slug: string): Promise<{ status: number; items: ShowcasePublic[] }> {
  const host = await requestHost();
  const response = await fetch(`${API_BASE}/api/public/orgs/${encodeURIComponent(slug)}/works`, {
    headers: internalHeaders(host),
    cache: "no-store",
  });
  if (!response.ok) return { status: response.status, items: [] };
  const payload = (await response.json()) as { items?: ShowcasePublic[] };
  return { status: 200, items: payload.items || [] };
}

export { API_BASE };
