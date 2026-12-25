import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicSite, requestHost } from "@/lib/api";

const SEGMENT_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const RESERVED = new Set(["api", "auth", "admin", "workspace", "rp", "preview", "static", "_next"]);

function normalizePath(segments: string[]): string | null {
  if (!segments.length) return "/";
  for (const segment of segments) {
    if (!SEGMENT_RE.test(segment)) return null;
  }
  if (RESERVED.has(segments[0])) return null;
  return `/${segments.join("/")}`;
}

function publicOrigin(site: { canonical?: string }, host: string): string {
  return site.canonical
    ? new URL(site.canonical).origin
    : `${process.env.AI_PORTAL_CANONICAL_SCHEME || "http"}://${host}`;
}

export async function generateMetadata({
  params,
  searchParams,
}: {
  params: Promise<{ route: string[] }>;
  searchParams: Promise<{ locale?: string }>;
}): Promise<Metadata> {
  const { route } = await params;
  const { locale } = await searchParams;
  const path = normalizePath(route);
  if (!path) return { title: "未找到" };
  const site = await fetchPublicSite(locale);
  const host = await requestHost();
  if (!site || !site.pages[path]) return { title: "未找到" };
  const page = site.pages[path];
  const origin = publicOrigin(site, host);
  const canonical = `${origin}${path}`;
  const languages: Record<string, string> = {};
  for (const item of site.availableLocales || [site.locale]) {
    languages[item] = item === site.locale ? canonical : `${canonical}?locale=${encodeURIComponent(item)}`;
  }
  const isProduction = process.env.APP_ENV === "production";
  return {
    title: page.seo.title,
    description: page.seo.description,
    alternates: { canonical, languages },
    openGraph: {
      title: page.seo.title,
      description: page.seo.description,
      url: canonical,
      siteName: site.brand,
      locale: site.locale,
      type: "website",
    },
    robots: isProduction ? { index: true, follow: true } : { index: false, follow: false },
  };
}

export default async function PublicRoute({
  params,
  searchParams,
}: {
  params: Promise<{ route: string[] }>;
  searchParams: Promise<{ locale?: string }>;
}) {
  const { route } = await params;
  const { locale } = await searchParams;
  const path = normalizePath(route);
  if (!path) notFound();
  const site = await fetchPublicSite(locale);
  if (!site || !site.pages[path]) notFound();
  const page = site.pages[path];
  const crumbs = path === "/" ? null : (
    <nav className="site-crumbs" aria-label="面包屑">
      <div className="site-wrap">
        <a href="/">首页</a>
        <span aria-hidden="true"> / </span>
        <span>{page.seo.title.split("｜")[0]}</span>
      </div>
    </nav>
  );
  return (
    <SiteChrome site={site} currentPath={path}>
      {crumbs}
      <Blocks blocks={page.blocks} media={site.media} />
    </SiteChrome>
  );
}
