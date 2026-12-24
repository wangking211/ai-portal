import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicSite } from "@/lib/api";

export default async function PublicRoute({ params }: { params: Promise<{ route: string }> }) {
  const { route } = await params;
  const path = `/${route}`;
  const site = await fetchPublicSite();
  if (!site || !site.pages[path]) notFound();
  return (
    <SiteChrome site={site}>
      <Blocks blocks={site.pages[path].blocks} />
    </SiteChrome>
  );
}
