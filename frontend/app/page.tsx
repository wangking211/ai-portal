import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { SiteChrome } from "@/components/SiteChrome";
import { TalentDirectory } from "@/components/public/TalentDirectory";
import { fetchPublicPage, fetchTalentDirectory } from "@/lib/api";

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
      locale: payload.locale,
      type: "website",
    },
    robots: isProduction ? { index: true, follow: true } : { index: false, follow: false },
  };
}

export default async function HomePage({ searchParams }: { searchParams: Promise<{ locale?: string }> }) {
  const { locale } = await searchParams;
  const payload = await fetchPublicPage("/", locale);
  if (!payload) notFound();
  const talentItems = payload.siteId === "education" ? await fetchTalentDirectory() : [];
  return (
    <SiteChrome site={{ ...payload.site, locale: payload.locale }} currentPath="/">
      <Blocks blocks={payload.page.blocks} media={payload.media} youthGate={payload.site.youthGate} locale={payload.locale} />
      {payload.siteId === "education" ? <TalentDirectory items={talentItems} /> : null}
    </SiteChrome>
  );
}
