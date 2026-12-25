import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicSite, requestHost } from "@/lib/api";

function publicOrigin(site: { canonical?: string }, host: string): string {
  return site.canonical
    ? new URL(site.canonical).origin
    : `${process.env.AI_PORTAL_CANONICAL_SCHEME || "http"}://${host}`;
}

function languageAlternates(origin: string, path: string, locales: string[], defaultLocale: string): Record<string, string> {
  const languages: Record<string, string> = {};
  for (const item of locales) {
    const suffix = item === defaultLocale ? "" : `?locale=${encodeURIComponent(item)}`;
    languages[item] = `${origin}${path === "/" ? "/" : path}${suffix}`;
  }
  return languages;
}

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
  const origin = publicOrigin(site, host);
  const canonical = site.canonical || `${origin}/`;
  const isProduction = process.env.APP_ENV === "production";
  return {
    title: page.seo.title,
    description: page.seo.description,
    alternates: {
      canonical,
      languages: languageAlternates(origin, "/", site.availableLocales || [site.locale], site.locale),
    },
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

export default async function HomePage({ searchParams }: { searchParams: Promise<{ locale?: string }> }) {
  const { locale } = await searchParams;
  const site = await fetchPublicSite(locale);
  if (!site || !site.pages["/"]) notFound();
  const page = site.pages["/"];
  return (
    <SiteChrome site={site} currentPath="/">
      <Blocks blocks={page.blocks} media={site.media} />
    </SiteChrome>
  );
}
