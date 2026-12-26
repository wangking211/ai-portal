import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { SiteChrome } from "@/components/SiteChrome";
import { WorksGallery } from "@/components/public/WorksGallery";
import { fetchOrgWorks, fetchPublicSite } from "@/lib/api";

export const metadata: Metadata = { title: "机构作品展厅", robots: { index: false, follow: false } };

export default async function OrgWorksPage({
  params,
  searchParams,
}: {
  params: Promise<{ slug: string }>;
  searchParams: Promise<{ locale?: string }>;
}) {
  const { slug } = await params;
  const { locale } = await searchParams;
  const site = await fetchPublicSite(locale);
  if (!site) notFound();
  const result = await fetchOrgWorks(slug);
  if (result.status === 404) notFound();
  return (
    <SiteChrome site={{ ...site, locale: site.locale }} currentPath={`/org/${slug}/works`}>
      <section className="site-section">
        <div className="site-wrap">
          <h1>{site.brand} 作品展厅</h1>
          <p>仅展示本站已发布且源授权有效的作品。未经授权的校名或学员数据不会出现。</p>
          {result.status === 503 ? <p role="alert">来源暂不可用，展厅已隐藏。</p> : null}
        </div>
      </section>
      {result.status === 200 ? (
        <WorksGallery locale={site.locale} items={result.items} category="" query="" emptyLabel="展厅暂无已发布作品" />
      ) : null}
    </SiteChrome>
  );
}
