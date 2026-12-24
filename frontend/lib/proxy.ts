import { NextRequest } from "next/server";

const API_BASE = process.env.PORTAL_API_BASE || "http://127.0.0.1:8080";

export async function proxyToPortal(request: NextRequest, path: string) {
  const host = request.headers.get("host") || "127.0.0.1";
  const url = `${API_BASE}${path}${request.nextUrl.search}`;
  const headers = new Headers();
  headers.set("X-Portal-Site-Host", host.split(":")[0]);
  const token = process.env.AI_PORTAL_DIRECTORY_TOKEN || process.env.PORTAL_INTERNAL_TOKEN || "";
  if (token) headers.set("X-Portal-Internal-Token", token);
  const cookie = request.headers.get("cookie");
  if (cookie) headers.set("Cookie", cookie);
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);
  const csrf = request.headers.get("x-csrf-token");
  if (csrf) headers.set("X-CSRF-Token", csrf);
  const idem = request.headers.get("idempotency-key");
  if (idem) headers.set("Idempotency-Key", idem);
  const init: RequestInit = { method: request.method, headers, redirect: "manual" };
  if (request.method !== "GET" && request.method !== "HEAD") {
    init.body = await request.arrayBuffer();
  }
  const upstream = await fetch(url, init);
  const responseHeaders = new Headers();
  upstream.headers.forEach((value, key) => {
    if (key.toLowerCase() === "transfer-encoding") return;
    responseHeaders.append(key, value);
  });
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}
