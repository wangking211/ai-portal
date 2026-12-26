import { NextRequest, NextResponse } from "next/server";

function stagingDenied() {
  return new NextResponse("staging access required", {
    status: 401,
    headers: { "Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow" },
  });
}

function hostOnly(value: string): string {
  return value.split(":")[0].trim().toLowerCase();
}

function isPublicDocumentPath(path: string): boolean {
  return !(
    path.startsWith("/api/") ||
    path.startsWith("/auth") ||
    path.startsWith("/admin") ||
    path.startsWith("/workspace") ||
    path.startsWith("/preview") ||
    path.startsWith("/media") ||
    path.startsWith("/_next") ||
    path === "/robots.txt" ||
    path === "/sitemap.xml" ||
    path === "/favicon.ico"
  );
}

async function canonicalRedirect(request: NextRequest): Promise<NextResponse | null> {
  if (request.method !== "GET" && request.method !== "HEAD") return null;
  const path = request.nextUrl.pathname;
  if (!isPublicDocumentPath(path)) return null;
  const host = request.headers.get("host") || "";
  const token = process.env.AI_PORTAL_PROXY_TOKEN || "";
  const apiBase = process.env.PORTAL_API_BASE || "http://127.0.0.1:8080";
  try {
    const lookup = new URL("/api/public/canonical", apiBase);
    lookup.searchParams.set("path", path || "/");
    const response = await fetch(lookup, {
      headers: {
        "X-Portal-Site-Host": host,
        ...(token ? { "X-Portal-Internal-Token": token } : {}),
      },
      cache: "no-store",
    });
    if (!response.ok) return null;
    const payload = (await response.json()) as { location?: string | null };
    if (!payload.location) return null;
    const target = new URL(payload.location);
    const allowed = new Set(["utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "gclid"]);
    request.nextUrl.searchParams.forEach((value, key) => {
      if (allowed.has(key) && value) target.searchParams.set(key, value);
    });
    return NextResponse.redirect(target, 308);
  } catch {
    return null;
  }
}

function approvedHosts(envName: string, fallback: string[]): Set<string> {
  const raw = process.env[envName];
  const items = (raw ? raw.split(",") : fallback).map((item) => hostOnly(item)).filter(Boolean);
  return new Set(items);
}

const WORKSPACE_HOSTS = approvedHosts("AI_PORTAL_WORKSPACE_HOSTS", ["app.portal.test", "app.example.test"]);
const ADMIN_HOSTS = approvedHosts("AI_PORTAL_ADMIN_HOSTS", ["admin.portal.test", "admin.example.test"]);

export async function proxy(request: NextRequest) {
  const host = hostOnly(request.headers.get("host") || "");
  const path = request.nextUrl.pathname;
  if (process.env.APP_ENV === "staging") {
    const expected = process.env.AI_PORTAL_STAGING_ACCESS_TOKEN || "";
    const provided =
      request.headers.get("x-portal-staging-token") || request.cookies.get("portal_staging_access")?.value || "";
    if (!expected || provided !== expected) {
      return stagingDenied();
    }
  }
  if (WORKSPACE_HOSTS.has(host) && (path === "/" || path === "")) {
    return NextResponse.redirect(new URL("/workspace", request.url));
  }
  if (ADMIN_HOSTS.has(host) && (path === "/" || path === "")) {
    return NextResponse.redirect(new URL("/admin", request.url));
  }
  const canonical = await canonicalRedirect(request);
  if (canonical) return canonical;
  const response = NextResponse.next();
  if (process.env.APP_ENV === "staging") {
    const expected = process.env.AI_PORTAL_STAGING_ACCESS_TOKEN || "";
    response.cookies.set("portal_staging_access", expected, {
      httpOnly: true,
      secure: true,
      sameSite: "lax",
      path: "/",
    });
    response.headers.set("X-Robots-Tag", "noindex, nofollow");
  }
  if (path.startsWith("/admin/preview")) {
    response.headers.set("Cache-Control", "private, no-store");
    response.headers.set("X-Robots-Tag", "noindex, nofollow");
  }
  return response;
}

export const config = {
  matcher: ["/", "/admin/preview", "/((?!_next/static|_next/image|favicon.ico).*)"],
};
