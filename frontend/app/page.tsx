import { notFound } from "next/navigation";
import { Blocks } from "@/components/Blocks";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicSite } from "@/lib/api";

export default async function HomePage() {
  const site = await fetchPublicSite();
  if (!site || !site.pages["/"]) notFound();
  const page = site.pages["/"];
  return (
    <SiteChrome site={site}>
      <Blocks blocks={page.blocks} />
    </SiteChrome>
  );
}
