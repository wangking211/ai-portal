import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicSite, requestHost } from "@/lib/api";

export async function generateMetadata({
  searchParams,
}: {
  searchParams: Promise<{ locale?: string }>;
}): Promise<Metadata> {
  const { locale } = await searchParams;
  const site = await fetchPublicSite(locale);
  const host = await requestHost();
  if (!site || !site.pages["/"]) return { title: "未找到" };
  const page = site.pages["/"];
  const origin = site.canonical ? new URL(site.canonical).origin : `${process.env.AI_PORTAL_CANONICAL_SCHEME || "http"}://${host}`;
  const canonical = `${origin}/${locale && locale !== "zh-CN" ? `?locale=${locale}` : ""}`.replace(/\/\?/, "/?");
  const languages: Record<string, string> = {};
  for (const item of site.availableLocales || [site.locale]) {
    languages[item] = item === "zh-CN" ? `${origin}/` : `${origin}/?locale=${item}`;
  }
  return {
    title: page.seo.title,
    description: page.seo.description,
    alternates: { canonical: site.canonical || canonical, languages },
  };
}

export default async function HomePage({ searchParams }: { searchParams: Promise<{ locale?: string }> }) {
  const { locale } = await searchParams;
  const site = await fetchPublicSite(locale);
  if (!site || !site.pages["/"]) notFound();
  const page = site.pages["/"];
  return (
    <SiteChrome site={site}>
      <Blocks blocks={page.blocks} />
    </SiteChrome>
  );
}
