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

export type SitePayload = {
  siteId: string;
  locale: string;
  theme: string;
  brand: string;
  icp?: string;
  revision: number;
  navigation: { label: string; path: string }[];
  pages: Record<string, { seo: { title: string; description: string }; blocks: Block[] }>;
  availableLocales?: string[];
  canonical?: string;
};

export type Block = {
  type: string;
  kicker?: string;
  title?: string;
  body?: string;
  href?: string;
  label?: string;
  items?: { title?: string; name?: string; body?: string; summary?: string; href?: string; status?: string }[];
};

export async function requestHost(): Promise<string> {
  const incoming = await headers();
  return incoming.get("host") || "127.0.0.1";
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

export async function fetchMe(cookie: string | null) {
  if (!cookie) return null;
  const host = await requestHost();
  const response = await fetch(`${API_BASE}/api/me`, {
    headers: internalHeaders(host, { Cookie: cookie }),
    cache: "no-store",
  });
  if (!response.ok) return null;
  return response.json();
}

export async function fetchApps(cookie: string | null) {
  if (!cookie) return null;
  const host = await requestHost();
  const response = await fetch(`${API_BASE}/api/apps`, {
    headers: internalHeaders(host, { Cookie: cookie }),
    cache: "no-store",
  });
  if (!response.ok) return null;
  return response.json();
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

export { API_BASE };
