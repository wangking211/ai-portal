import type { Metadata } from "next";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { fetchMe } from "@/lib/api";
import { headers } from "next/headers";

export const metadata: Metadata = {
  robots: { index: false, follow: false },
};
export const dynamic = "force-dynamic";

const API_BASE = process.env.PORTAL_API_BASE || "http://127.0.0.1:8080";

export default async function AdminPreviewPage({
  searchParams,
}: {
  searchParams: Promise<{ siteId?: string; locale?: string; revision?: string; route?: string }>;
}) {
  const params = await searchParams;
  const siteId = params.siteId || "";
  if (!/^[a-z0-9-]+$/.test(siteId)) {
    return (
      <div className="shell">
        <main>
          <h1>无法预览</h1>
          <p>站点参数无效。</p>
        </main>
      </div>
    );
  }
  const cookie = (await cookies()).toString();
  const me = await fetchMe(cookie || null);
  if (!me) redirect("/auth/login?return_to=/admin");
  const incoming = await headers();
  const host = incoming.get("host") || "127.0.0.1";
  const token = process.env.AI_PORTAL_PROXY_TOKEN || "";
  const query = new URLSearchParams({
    locale: params.locale || "zh-CN",
    route: params.route || "/",
  });
  if (params.revision) query.set("revision", params.revision);
  const response = await fetch(`${API_BASE}/api/admin/sites/${siteId}/preview?${query}`, {
    headers: {
      Cookie: cookie,
      "X-Portal-Site-Host": host,
      ...(token ? { "X-Portal-Internal-Token": token } : {}),
    },
    cache: "no-store",
  });
  if (!response.ok) {
    return (
      <div className="shell">
        <main>
          <h1>无法预览</h1>
          <p>服务端已拒绝未授权或缺失的草稿版本。</p>
        </main>
      </div>
    );
  }
  const payload = await response.json();
  return (
    <div className="shell">
      <header className="top">
        <a className="brand" href="/admin">运营后台</a>
        <nav className="nav"><span>预览 {payload.siteId} r{payload.revision} · {payload.state}</span></nav>
      </header>
      <main>
        <p className="banner">鉴权预览，不进入公开缓存，匿名不可读。</p>
        <Blocks blocks={payload.page.blocks} />
      </main>
    </div>
  );
}
