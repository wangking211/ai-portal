import type { Metadata } from "next";
import { cookies } from "next/headers";
import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchMe } from "@/lib/api";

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
  const route = payload.route || "/";
  return (
    <SiteChrome
      site={{
        brand: payload.brand || siteId,
        theme: payload.theme || "corporate-blue",
        locale: payload.locale,
        navigation: payload.navigation || [{ label: "首页", path: "/" }],
        icp: payload.icp,
        copyright: payload.copyright,
        workspaceUrl: null,
        layout: payload.layout,
      }}
      currentPath={route}
      previewMode
    >
      <div className="site-wrap" style={{ paddingTop: 16 }}>
        <p className="banner" data-preview-inert="true">
          鉴权预览 · {payload.siteId} r{payload.revision} · {payload.state} · 草稿不会进入公开缓存或搜索引擎；预览中的 CTA、导航与表单均不可交互。
        </p>
      </div>
      <Blocks blocks={payload.page.blocks} media={payload.media} locale={payload.locale} previewMode />
    </SiteChrome>
  );
}
