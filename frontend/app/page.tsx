import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { SiteChrome } from "@/components/SiteChrome";
import { TalentDirectory } from "@/components/public/TalentDirectory";
import { fetchPublicPage, fetchPublicSite, fetchTalentDirectory } from "@/lib/api";
import { buildStructuredData, faqsFromBlocks, ogImagePath, ogLocale, serializeJsonLd } from "@/lib/structuredData";

export async function generateMetadata({
  searchParams,
}: {
  searchParams: Promise<{ locale?: string }>;
}): Promise<Metadata> {
  const { locale } = await searchParams;
  const payload = await fetchPublicPage("/", locale);
  if (!payload) return { title: "未找到" };
  const page = payload.page;
  const isProduction = payload.robots === "index,follow";
  const rootUrl = payload.languages?.[payload.locale] || payload.canonical;
  const ogImage = `${rootUrl.replace(/\/$/, "")}${ogImagePath("/")}`;
  return {
    title: page.seo.title,
    description: page.seo.description,
    alternates: {
      canonical: payload.canonical,
      languages: payload.languages,
    },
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

export default async function HomePage({ searchParams }: { searchParams: Promise<{ locale?: string }> }) {
  const { locale } = await searchParams;
  const payload = await fetchPublicPage("/", locale);
  if (!payload) notFound();
  const talentItems = payload.siteId === "education" ? await fetchTalentDirectory() : [];
  const rootUrl = payload.languages?.[payload.locale] || payload.canonical;
  const structuredData = buildStructuredData({
    brand: payload.site.brand,
    canonical: payload.canonical,
    rootUrl,
    locale: payload.locale,
    path: "/",
    crumbs: [],
    faqs: faqsFromBlocks(payload.page.blocks),
  });
  const siteIndex = await fetchPublicSite(payload.locale);
  const footerLinks = [
    { label: "资料下载", path: "/downloads" },
    { label: "隐私政策", path: "/privacy" },
    { label: "用户协议", path: "/terms" },
  ].filter((item) => Boolean(siteIndex?.pages && item.path in siteIndex.pages));
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: serializeJsonLd(structuredData) }}
      />
      <SiteChrome site={{ ...payload.site, locale: payload.locale }} currentPath="/" footerLinks={footerLinks}>
        <Blocks blocks={payload.page.blocks} media={payload.media} youthGate={payload.site.youthGate} locale={payload.locale} theme={payload.site.theme} />
        {payload.siteId === "education" ? <TalentDirectory items={talentItems} /> : null}
      </SiteChrome>
    </>
  );
}
