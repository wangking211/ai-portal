import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { SiteChrome } from "@/components/SiteChrome";
import { WorksGallery } from "@/components/public/WorksGallery";
import { fetchPublicSite, fetchPublicWorks } from "@/lib/api";

export const metadata: Metadata = { title: "作品广场", robots: { index: false, follow: false } };

export default async function WorksPage({
  searchParams,
}: {
  searchParams: Promise<{ locale?: string; category?: string; q?: string }>;
}) {
  const { locale, category, q } = await searchParams;
  const site = await fetchPublicSite(locale);
  if (!site) notFound();
  const result = await fetchPublicWorks({ category, q });
  if (result.status === 404) notFound();
  return (
    <SiteChrome site={{ ...site, locale: site.locale }} currentPath="/works">
      <section className="site-section">
        <div className="site-wrap">
          <p className="works-kicker">公开投影</p>
          <h1>作品广场</h1>
          <p>这里只展示已发布且源授权仍有效的最小公开字段。草稿、原始附件和成绩不会出现。</p>
        </div>
      </section>
      {result.status === 503 ? (
        <section className="site-section">
          <div className="site-wrap">
            <p role="alert">来源暂不可用，公开作品已隐藏。请稍后重试。</p>
          </div>
        </section>
      ) : (
        <WorksGallery
          locale={site.locale}
          items={result.items}
          category={category || ""}
          query={q || ""}
          emptyLabel={q || category ? "没有符合筛选的作品" : "尚无已发布作品"}
        />
      )}
    </SiteChrome>
  );
}
