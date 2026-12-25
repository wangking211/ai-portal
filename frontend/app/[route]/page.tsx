import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicSite, requestHost } from "@/lib/api";

export async function generateMetadata({
  params,
  searchParams,
}: {
  params: Promise<{ route: string }>;
  searchParams: Promise<{ locale?: string }>;
}): Promise<Metadata> {
  const { route } = await params;
  const { locale } = await searchParams;
  const path = `/${route}`;
  const site = await fetchPublicSite(locale);
  const host = await requestHost();
  if (!site || !site.pages[path]) return { title: "未找到" };
  return {
    title: site.pages[path].seo.title,
    description: site.pages[path].seo.description,
    alternates: {
      canonical: `${site.canonical ? new URL(site.canonical).origin : `${process.env.AI_PORTAL_CANONICAL_SCHEME || "http"}://${host}`}${path === "/" ? "" : path}`,
    },
  };
}

export default async function PublicRoute({
  params,
  searchParams,
}: {
  params: Promise<{ route: string }>;
  searchParams: Promise<{ locale?: string }>;
}) {
  const { route } = await params;
  const { locale } = await searchParams;
  const path = `/${route}`;
  const site = await fetchPublicSite(locale);
  if (!site || !site.pages[path]) notFound();
  return (
    <SiteChrome site={site}>
      <Blocks blocks={site.pages[path].blocks} />
    </SiteChrome>
  );
}
