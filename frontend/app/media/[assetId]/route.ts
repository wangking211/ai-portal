import { NextRequest } from "next/server";

const API_BASE = process.env.PORTAL_API_BASE || "http://127.0.0.1:8080";
const ASSET_RE = /^[a-z0-9][a-z0-9-]{0,63}$/;

export const dynamic = "force-dynamic";

export async function GET(request: NextRequest, context: { params: Promise<{ assetId: string }> }) {
  const { assetId } = await context.params;
  if (!ASSET_RE.test(assetId)) {
    return new Response("not found", { status: 404 });
  }
  const host = request.headers.get("host") || "";
  if (!host) return new Response("host required", { status: 400 });
  const headers = new Headers();
  headers.set("X-Portal-Site-Host", host);
  const token = process.env.AI_PORTAL_PROXY_TOKEN || "";
  if (token) headers.set("X-Portal-Internal-Token", token);
  const stagingToken = process.env.AI_PORTAL_STAGING_ACCESS_TOKEN || "";
  if (stagingToken) headers.set("X-Portal-Staging-Token", stagingToken);
  const cookie = request.headers.get("cookie");
  if (cookie) headers.set("Cookie", cookie);
  const ifNoneMatch = request.headers.get("if-none-match");
  if (ifNoneMatch) headers.set("If-None-Match", ifNoneMatch);
  let upstream: Response;
  try {
    upstream = await fetch(`${API_BASE}/media/${assetId}${request.nextUrl.search}`, {
      headers,
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(10000),
    });
  } catch {
    return new Response("media unavailable", { status: 502 });
  }
  if (!upstream.ok && upstream.status !== 304) {
    return new Response(upstream.status === 404 ? "not found" : "media unavailable", {
      status: upstream.status,
      headers: { "Cache-Control": "no-store" },
    });
  }
  const responseHeaders = new Headers();
  responseHeaders.set("Content-Type", upstream.headers.get("content-type") || "application/octet-stream");
  responseHeaders.set("Cache-Control", upstream.headers.get("cache-control") || "no-store");
  responseHeaders.set("X-Content-Type-Options", "nosniff");
  responseHeaders.set("Content-Disposition", upstream.headers.get("content-disposition") || `inline; filename="${assetId}"`);
  for (const key of ["content-length", "etag", "last-modified"]) {
    const value = upstream.headers.get(key);
    if (value) responseHeaders.set(key, value);
  }
  const robots = upstream.headers.get("x-robots-tag");
  if (robots) responseHeaders.set("X-Robots-Tag", robots);
  if (upstream.status === 304 || request.method === "HEAD") {
    return new Response(null, { status: upstream.status, headers: responseHeaders });
  }
  // Stream the binary response instead of buffering multi-megabyte images in the Next server.
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}

export const HEAD = GET;
