import { NextRequest } from "next/server";

const API_BASE = process.env.PORTAL_API_BASE || "http://127.0.0.1:8080";
const MAX_BODY_BYTES = 256 * 1024;
const MAX_RESPONSE_BYTES = 1024 * 1024;
const UPSTREAM_TIMEOUT_MS = 8000;
const ALLOWED_PREFIXES = ["/api/", "/auth/"];
const ALLOWED_METHODS = new Set(["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"]);

function allowedPath(path: string): boolean {
  return ALLOWED_PREFIXES.some((prefix) => path.startsWith(prefix));
}

export async function proxyToPortal(request: NextRequest, path: string) {
  if (!ALLOWED_METHODS.has(request.method) || !allowedPath(path)) {
    return new Response(JSON.stringify({ detail: "proxy path rejected" }), { status: 404 });
  }
  const host = request.headers.get("host") || "127.0.0.1";
  const url = `${API_BASE}${path}${request.nextUrl.search}`;
  const headers = new Headers();
  headers.set("X-Portal-Site-Host", host);
  const token = process.env.AI_PORTAL_PROXY_TOKEN || process.env.PORTAL_INTERNAL_TOKEN || "";
  if (token) headers.set("X-Portal-Internal-Token", token);
  const cookie = request.headers.get("cookie");
  if (cookie) headers.set("Cookie", cookie);
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);
  const csrf = request.headers.get("x-csrf-token");
  if (csrf) headers.set("X-CSRF-Token", csrf);
  const idem = request.headers.get("idempotency-key");
  if (idem) headers.set("Idempotency-Key", idem);
  const init: RequestInit = {
    method: request.method,
    headers,
    redirect: "manual",
    signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    const body = await request.arrayBuffer();
    if (body.byteLength > MAX_BODY_BYTES) {
      return new Response(JSON.stringify({ detail: "request body too large" }), { status: 413 });
    }
    init.body = body;
  }
  let upstream: Response;
  try {
    upstream = await fetch(url, init);
  } catch {
    return new Response(JSON.stringify({ detail: "upstream timeout" }), { status: 504 });
  }
  const responseHeaders = new Headers();
  const cookies =
    typeof upstream.headers.getSetCookie === "function" ? upstream.headers.getSetCookie() : [];
  upstream.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (lower === "transfer-encoding" || lower === "set-cookie") return;
    responseHeaders.append(key, value);
  });
  for (const cookieValue of cookies) {
    responseHeaders.append("Set-Cookie", cookieValue);
  }
  const buffer = await upstream.arrayBuffer();
  if (buffer.byteLength > MAX_RESPONSE_BYTES) {
    return new Response(JSON.stringify({ detail: "upstream response too large" }), { status: 502 });
  }
  return new Response(buffer, { status: upstream.status, headers: responseHeaders });
}
