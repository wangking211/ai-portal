import { NextRequest } from "next/server";

const API_BASE = process.env.PORTAL_API_BASE || "http://127.0.0.1:8080";
const MAX_BODY_BYTES = 256 * 1024;
const MAX_IMPORT_BYTES = 2 * 1024 * 1024;
const MAX_MEDIA_UPLOAD_BYTES = 6 * 1024 * 1024;
const MAX_RESPONSE_BYTES = 1024 * 1024;
const UPSTREAM_TIMEOUT_MS = 8000;
const HOP_BY_HOP = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailers",
  "transfer-encoding",
  "upgrade",
  "set-cookie",
  "content-encoding",
  "content-length",
]);

// Signed typed-preview handle: base64url claims + "." + hex HMAC-SHA256.
export const PREVIEW_HANDLE_PATH = /^\/api\/admin\/content-preview\/[A-Za-z0-9_-]{16,1900}\.[0-9a-f]{64}$/;

const ROUTE_RULES: { methods: Set<string>; pattern: RegExp }[] = [
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/(me|apps|my-services|csrf|public\/site|public\/pages|public\/talent-directory|public\/canonical|public\/works(?:\/[a-z0-9-]+)?|public\/profiles\/[a-z0-9-]+|public\/orgs\/[a-z0-9-]+\/works)$/ },
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/me\/growth(?:\/[a-z0-9-]+)*$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/me\/growth\/(?:goals|plans|grants|plans\/[0-9a-f-]+\/revisions|revisions\/[0-9a-f-]+\/(?:submit|accept|reject)|grants\/[0-9a-f-]+\/revoke|actions\/[0-9a-f-]+\/bindings)$/ },
  { methods: new Set(["PATCH"]), pattern: /^\/api\/me\/growth\/(?:profile|goals\/[0-9a-f-]+|actions\/[0-9a-f-]+)$/ },
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/workspace\/works(?:\/eligible)?$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/workspace\/works(?:\/[0-9a-f-]+\/(submit|withdraw))?$/ },
  { methods: new Set(["PATCH"]), pattern: /^\/api\/workspace\/works\/[0-9a-f-]+$/ },
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/admin\/works$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/admin\/works\/[0-9a-f-]+\/(approve|reject|publish|withdraw)$/ },
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/admin\/content(?:\/[a-z0-9_-]+(?:\/revisions)?)?$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/admin\/content$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/admin\/content\/import\/(validate|draft)$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/admin\/content\/[a-z0-9_-]+\/(submit|approve|reject|withdraw|archive|revisions)$/ },
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/admin\/sites\/[a-z0-9-]+\/content\/[a-z0-9_-]+\/(releases|candidate)$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/admin\/sites\/[a-z0-9-]+\/content\/(bind|publish|rollback|unpublish)$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/admin\/sites\/[a-z0-9-]+\/content\/[a-z0-9_-]+\/preview$/ },
  { methods: new Set(["GET"]), pattern: PREVIEW_HANDLE_PATH },
  { methods: new Set(["GET"]), pattern: /^\/api\/admin\/content\/(options|conflicts|types|schema\/[a-z0-9_]+)$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/admin\/content\/conflicts\/[A-Za-z0-9_:-]{1,200}\/resolve$/ },
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/public\/content\/[a-z0-9-]+(?:\/[a-z0-9-]+)?$/ },
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/test\/(stall|empty|not-modified)$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/public\/consult\/recommendations$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/(public\/leads|public\/leads\/withdraw|org\/switch|apps\/[a-z0-9-]+\/launch)$/ },
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/admin\/(sites|leads|audit|talent-profiles|service-exceptions)(\/.*)?$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/admin\/sites(\/from-template|\/[a-z0-9-]+\/(draft|submit|reject|publish|rollback|config|pages\/batch|imports\/validate|imports\/draft|media|media\/[a-z0-9][a-z0-9-]{0,63}\/approve|domains\/(request|verify|activate|disable)))?$/ },
  { methods: new Set(["GET", "HEAD"]), pattern: /^\/api\/admin\/sites\/[a-z0-9-]+\/(revisions|preview|media|domains)$/ },
  { methods: new Set(["POST"]), pattern: /^\/api\/admin\/leads\/[0-9a-f-]+\/handoff$/ },
  { methods: new Set(["GET", "HEAD", "POST"]), pattern: /^\/auth\/(login|callback|logout)$/ },
];

function allowed(method: string, path: string): boolean {
  if (path.includes("%") || path.includes("..") || path.includes("//") || path.includes("\\")) return false;
  return ROUTE_RULES.some((rule) => rule.methods.has(method) && rule.pattern.test(path));
}

function isTimeoutError(error: unknown): boolean {
  return error instanceof Error && (error.message === "timeout" || error.name === "AbortError" || error.name === "TimeoutError");
}

async function readWithDeadline(reader: ReadableStreamDefaultReader<Uint8Array>, deadline: number) {
  const remaining = deadline - Date.now();
  if (remaining <= 0) {
    await reader.cancel();
    throw new Error("timeout");
  }
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      reader.read(),
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error("timeout")), remaining);
      }),
    ]);
  } catch (error) {
    await reader.cancel().catch(() => undefined);
    throw error;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function readLimited(stream: ReadableStream<Uint8Array> | null, maxBytes: number, deadline: number): Promise<Uint8Array> {
  if (!stream) return new Uint8Array();
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await readWithDeadline(reader, deadline);
      if (done) break;
      size += value.byteLength;
      if (size > maxBytes) {
        await reader.cancel();
        throw new Error("too_large");
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const out = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    out.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return out;
}

export async function proxyToPortal(request: NextRequest, path: string) {
  if (!allowed(request.method, path)) {
    return new Response(JSON.stringify({ detail: "proxy path rejected" }), { status: 404 });
  }
  const mediaUpload = request.method === "POST" && /^\/api\/admin\/sites\/[a-z0-9-]+\/media$/.test(path);
  const importRequest = request.method === "POST" && (
    /^\/api\/admin\/sites\/[a-z0-9-]+\/imports\/(validate|draft)$/.test(path)
    || /^\/api\/admin\/content\/import\/(validate|draft)$/.test(path)
  );
  const maxBodyBytes = mediaUpload ? MAX_MEDIA_UPLOAD_BYTES : importRequest ? MAX_IMPORT_BYTES : MAX_BODY_BYTES;
  const declared = request.headers.get("content-length");
  if (declared && Number(declared) > maxBodyBytes) {
    return new Response(JSON.stringify({ detail: "request body too large" }), { status: 413 });
  }
  const host = request.headers.get("host") || "";
  if (!host) {
    return new Response(JSON.stringify({ detail: "host required" }), { status: 400 });
  }
  const deadline = Date.now() + UPSTREAM_TIMEOUT_MS;
  const headers = new Headers();
  headers.set("X-Portal-Site-Host", host);
  const token = process.env.AI_PORTAL_PROXY_TOKEN || "";
  if (!token && process.env.NODE_ENV === "production") {
    return new Response(JSON.stringify({ detail: "proxy token missing" }), { status: 503 });
  }
  if (token) headers.set("X-Portal-Internal-Token", token);
  const cookie = request.headers.get("cookie");
  if (cookie) headers.set("Cookie", cookie);
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);
  const csrf = request.headers.get("x-csrf-token");
  if (csrf) headers.set("X-CSRF-Token", csrf);
  const idem = request.headers.get("idempotency-key");
  if (idem) headers.set("Idempotency-Key", idem);
  const ifMatch = request.headers.get("if-match");
  if (ifMatch) headers.set("If-Match", ifMatch);
  const origin = request.headers.get("origin");
  if (origin) headers.set("Origin", origin);
  const referer = request.headers.get("referer");
  if (referer) headers.set("Referer", referer);
  const ifNoneMatch = request.headers.get("if-none-match");
  if (ifNoneMatch) headers.set("If-None-Match", ifNoneMatch);
  const trustIngress = process.env.AI_PORTAL_TRUST_INGRESS === "1";
  const forwardedProto = (request.headers.get("x-forwarded-proto") || "").split(",")[0].trim().toLowerCase();
  const proto = trustIngress && (forwardedProto === "http" || forwardedProto === "https")
    ? forwardedProto
    : request.nextUrl.protocol.replace(":", "");
  headers.set("X-Forwarded-Proto", proto);
  const stagingToken = process.env.AI_PORTAL_STAGING_ACCESS_TOKEN || "";
  if (stagingToken) headers.set("X-Portal-Staging-Token", stagingToken);
  const init: RequestInit = {
    method: request.method,
    headers,
    redirect: "manual",
    signal: AbortSignal.timeout(Math.max(1, (importRequest ? Date.now() + 30000 : deadline) - Date.now())),
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    try {
      init.body = await readLimited(request.body, maxBodyBytes, deadline);
    } catch (error) {
      const timeout = isTimeoutError(error);
      return new Response(JSON.stringify({ detail: timeout ? "request timeout" : "request body too large" }), {
        status: timeout ? 504 : 413,
      });
    }
  }
  let upstream: Response;
  try {
    upstream = await fetch(`${API_BASE}${path}${request.nextUrl.search}`, init);
  } catch {
    return new Response(JSON.stringify({ detail: "upstream timeout" }), { status: 504 });
  }
  if (typeof upstream.headers.getSetCookie !== "function") {
    return new Response(JSON.stringify({ detail: "set-cookie forwarding unavailable" }), { status: 502 });
  }
  const responseHeaders = new Headers();
  upstream.headers.forEach((value, key) => {
    if (!HOP_BY_HOP.has(key.toLowerCase())) responseHeaders.append(key, value);
  });
  for (const cookieValue of upstream.headers.getSetCookie()) {
    responseHeaders.append("Set-Cookie", cookieValue);
  }
  if (request.method === "HEAD" || upstream.status === 204 || upstream.status === 304) {
    return new Response(null, { status: upstream.status, headers: responseHeaders });
  }
  try {
    const body = await readLimited(upstream.body, MAX_RESPONSE_BYTES, deadline);
    return new Response(body, { status: upstream.status, headers: responseHeaders });
  } catch (error) {
    const timeout = isTimeoutError(error);
    return new Response(JSON.stringify({ detail: timeout ? "upstream timeout" : "upstream response too large" }), {
      status: timeout ? 504 : 502,
    });
  }
}
