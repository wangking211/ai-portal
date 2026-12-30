import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { PublicConsult } from "@/components/PublicConsult";
import { TypedContent } from "@/components/public/TypedContent";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicPage } from "@/lib/api";
import { localeHref } from "@/lib/localeHref";

const SEGMENT_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const RESERVED = new Set(["api", "auth", "admin", "workspace", "rp", "preview", "static", "_next", "works", "u", "org", "market"]);

function normalizePath(segments: string[]): string | null {
  if (!segments.length) return "/";
  for (const segment of segments) {
    if (!SEGMENT_RE.test(segment)) return null;
  }
  if (RESERVED.has(segments[0])) return null;
  return `/${segments.join("/")}`;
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
  const payload = await fetchPublicPage(path, locale);
  if (!payload) return { title: "未找到" };
  const page = payload.page;
  const isProduction = payload.robots === "index,follow";
  return {
    title: page.seo.title,
    description: page.seo.description,
    alternates: { canonical: payload.canonical, languages: payload.languages },
    openGraph: {
      title: page.seo.title,
      description: page.seo.description,
      url: payload.canonical,
      siteName: payload.site.brand,
      locale: payload.locale,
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
  const payload = await fetchPublicPage(path, locale);
  if (!payload) notFound();
  const page = payload.page;
  const crumbs = path === "/" ? null : (
    <nav className="site-crumbs" aria-label="面包屑">
      <div className="site-wrap">
        <a href={localeHref("/", payload.locale)}>首页</a>
        <span aria-hidden="true"> / </span>
        <span>{page.seo.title.split("｜")[0]}</span>
      </div>
    </nav>
  );
  return (
    <SiteChrome site={{ ...payload.site, locale: payload.locale }} currentPath={path}>
      {crumbs}
      {path === "/contact" ? <PublicConsult locale={payload.locale} /> : null}
      {payload.typed || page.typed ? (
        <TypedContent typed={(payload.typed || page.typed)!} locale={payload.locale} youthGate={payload.site.youthGate} />
      ) : (
        <Blocks blocks={page.blocks} media={payload.media} youthGate={payload.site.youthGate} locale={payload.locale} />
      )}
    </SiteChrome>
  );
}
