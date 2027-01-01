import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { PublicConsult } from "@/components/PublicConsult";
import { TypedContent } from "@/components/public/TypedContent";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicPage, fetchPublicSite } from "@/lib/api";
import { localeHref } from "@/lib/localeHref";
import { buildStructuredData, faqsFromBlocks, ogImagePath, ogLocale, serializeJsonLd } from "@/lib/structuredData";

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
  const rootUrl = payload.languages?.[payload.locale] || payload.canonical;
  const ogImage = `${rootUrl.replace(/\/$/, "")}${ogImagePath(path)}`;
  return {
    title: page.seo.title,
    description: page.seo.description,
    alternates: { canonical: payload.canonical, languages: payload.languages },
    openGraph: {
      title: page.seo.title,
      description: page.seo.description,
      url: payload.canonical,
      siteName: payload.site.brand,
      locale: ogLocale(payload.locale),
      type: "website",
      images: [{ url: ogImage, width: 1200, height: 630, alt: page.seo.title }],
    },
    twitter: {
      card: "summary_large_image",
      title: page.seo.title,
      description: page.seo.description,
      images: [ogImage],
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
  const pageTitle = page.seo.title.split("｜")[0];
  const rootUrl = payload.languages?.[payload.locale] || payload.canonical;
  const pageBlocks = page.blocks || [];
  const heroBlock = pageBlocks.find((block) => block.type === "hero");
  const category = heroBlock?.kicker ? heroBlock.kicker.split("·")[0].trim() : undefined;
  const article =
    /^\/insights\/[^/]+$/.test(path) && path !== "/insights"
      ? { headline: heroBlock?.title || pageTitle, description: page.seo.description, section: category }
      : undefined;
  const product = /^\/products\/[^/]+$/.test(path)
    ? { name: heroBlock?.title || pageTitle, description: page.seo.description, category }
    : undefined;
  const structuredData = buildStructuredData({
    brand: payload.site.brand,
    canonical: payload.canonical,
    rootUrl,
    locale: payload.locale,
    path,
    crumbs: [
      { name: "首页", url: rootUrl },
      { name: pageTitle, url: payload.canonical },
    ],
    faqs: faqsFromBlocks(pageBlocks),
    article,
    product,
  });
  // Footer legal links are only rendered when the published site actually contains those routes.
  const siteIndex = await fetchPublicSite(payload.locale);
  const footerLinks = [
    { label: "资料下载", path: "/downloads" },
    { label: "隐私政策", path: "/privacy" },
    { label: "用户协议", path: "/terms" },
  ].filter((item) => Boolean(siteIndex?.pages && item.path in siteIndex.pages));
  const crumbs = path === "/" ? null : (
    <nav className="site-crumbs" aria-label="面包屑">
      <div className="site-wrap">
        <a href={localeHref("/", payload.locale)}>首页</a>
        <span aria-hidden="true"> / </span>
        <span>{pageTitle}</span>
      </div>
    </nav>
  );
  // 官网 V1.0 品牌主题只保留咨询留资表单；既有教育/其他站点继续展示公开咨询匹配模块。
  const showPublicConsult = path === "/contact" && payload.site.theme !== "mizhike-blue";
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: serializeJsonLd(structuredData) }}
      />
      <SiteChrome site={{ ...payload.site, locale: payload.locale }} currentPath={path} footerLinks={footerLinks}>
      {crumbs}
      {showPublicConsult ? <PublicConsult locale={payload.locale} /> : null}
      {payload.typed || page.typed ? (
        <TypedContent typed={(payload.typed || page.typed)!} locale={payload.locale} youthGate={payload.site.youthGate} />
      ) : (
        <Blocks blocks={page.blocks} media={payload.media} youthGate={payload.site.youthGate} locale={payload.locale} theme={payload.site.theme} path={path} />
      )}
      </SiteChrome>
    </>
  );
}
