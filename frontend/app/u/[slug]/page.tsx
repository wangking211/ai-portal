import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { SiteChrome } from "@/components/SiteChrome";
import { WorksGallery } from "@/components/public/WorksGallery";
import { fetchPublicProfile, fetchPublicSite } from "@/lib/api";

export const metadata: Metadata = { title: "公开主页", robots: { index: false, follow: false } };

export default async function PublicProfilePage({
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
  const result = await fetchPublicProfile(slug);
  if (result.status === 404) notFound();
  return (
    <SiteChrome site={{ ...site, locale: site.locale }} currentPath={`/u/${slug}`}>
      <section className="site-section">
        <div className="site-wrap">
          {result.status === 503 || !result.profile ? (
            <p role="alert">个人公开资料来源暂不可用。</p>
          ) : (
            <>
              <h1>{result.profile.display_name}</h1>
              <p>{result.profile.headline}</p>
              <p className="muted">仅展示已获准公开的昵称与作品。私有成长档案不在此页。</p>
              {result.profile.career_works?.length ? (
                <ul>
                  {result.profile.career_works.map((item) => (
                    <li key={`${item.title}-${item.category}`}>
                      <strong>{item.title}</strong>
                      {item.summary ? <p>{item.summary}</p> : null}
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          )}
        </div>
      </section>
      {result.profile ? (
        <WorksGallery locale={site.locale} items={result.profile.works} category="" query="" emptyLabel="暂无已发布代表作品" />
      ) : null}
    </SiteChrome>
  );
}
