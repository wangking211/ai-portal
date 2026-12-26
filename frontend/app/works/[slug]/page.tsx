import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicSite, fetchPublicWork } from "@/lib/api";
import { localeHref } from "@/lib/localeHref";

export const metadata: Metadata = { title: "作品详情", robots: { index: false, follow: false } };

export default async function WorkDetailPage({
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
  const result = await fetchPublicWork(slug);
  if (result.status === 404) notFound();
  if (result.status === 503 || !result.item) {
    return (
      <SiteChrome site={{ ...site, locale: site.locale }} currentPath="/works">
        <section className="site-section">
          <div className="site-wrap">
            <p role="alert">来源暂不可用，该作品暂不公开。</p>
            <a href={localeHref("/works", site.locale)}>返回作品广场</a>
          </div>
        </section>
      </SiteChrome>
    );
  }
  const item = result.item;
  return (
    <SiteChrome site={{ ...site, locale: site.locale }} currentPath="/works">
      <article className="site-section">
        <div className="site-wrap works-detail">
          <p>
            <a href={localeHref("/works", site.locale)}>返回作品广场</a>
          </p>
          <div className="works-detail-grid">
            <div className="works-cover works-cover-large">{item.preview ? item.preview.alt : "暂无安全预览"}</div>
            <div>
              <h1>{item.title}</h1>
              <p>{item.summary}</p>
              <p>评价类型：{item.review_kind === "teacher_review" ? "导师教学评价（非正式测评）" : item.review_kind}</p>
              {item.institution_display_name ? <p>机构：{item.institution_display_name}</p> : null}
              <p>
                作者：
                {item.creators.length
                  ? item.creators.map((person, index) => (
                      <span key={`${person.profile_slug}-${index}`}>
                        {index ? "、" : ""}
                        {person.profile_slug ? (
                          <a href={localeHref(`/u/${person.profile_slug}`, site.locale)}>{person.display_name}</a>
                        ) : (
                          person.display_name || "公开作者"
                        )}
                        {person.role ? `（${person.role}）` : ""}
                      </span>
                    ))
                  : "公开作者"}
              </p>
              <p>评价来源仅展示已授权的教学评价类型，不含私有成绩。</p>
              <p>交易状态：仅展示</p>
              <p>如发现未授权公开，请通过站点咨询入口举报。</p>
              {item.experience_href ? (
                <p>
                  <a href={item.experience_href} rel="noopener noreferrer">
                    外部体验
                  </a>
                </p>
              ) : null}
            </div>
          </div>
        </div>
      </article>
    </SiteChrome>
  );
}
