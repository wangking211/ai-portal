import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { SiteChrome } from "@/components/SiteChrome";
import { fetchPublicSite, type Block, type PagePayload } from "@/lib/api";
import { localeHref } from "@/lib/localeHref";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "站内搜索｜知习行",
  description: "搜索知习行官网已发布的产品、解决方案、行业应用、新闻洞察与页面内容。",
  robots: { index: false, follow: true },
};

const SECTION_BY_PREFIX: [string, string][] = [
  ["/products", "产品"],
  ["/solutions", "解决方案"],
  ["/industries", "行业应用"],
  ["/cases", "客户案例"],
  ["/insights", "新闻与洞察"],
  ["/about", "关于我们"],
  ["/contact", "联系我们"],
  ["/downloads", "资料下载"],
  ["/privacy", "隐私政策"],
  ["/terms", "用户协议"],
];

function sectionFor(route: string): string {
  const found = SECTION_BY_PREFIX.find(([prefix]) => route === prefix || route.startsWith(`${prefix}/`));
  return found ? found[1] : "页面";
}

function blockText(block: Block): string {
  const parts: string[] = [];
  const push = (value: unknown) => {
    if (typeof value === "string" && value.trim()) parts.push(value.trim());
  };
  push(block.kicker);
  push(block.title);
  push(block.body);
  push(block.label);
  for (const item of block.items || []) {
    push(item.title || item.name);
    push(item.body || item.summary);
    push(item.category);
    push(item.status);
  }
  return parts.join(" ");
}

type SearchResult = { route: string; title: string; description: string; excerpt: string; section: string; score: number };

function searchPages(pages: Record<string, PagePayload>, query: string): SearchResult[] {
  const tokens = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!tokens.length) return [];
  const results: SearchResult[] = [];
  for (const [route, page] of Object.entries(pages)) {
    if (!page || !page.seo) continue;
    const title = String(page.seo.title || "").split("｜")[0];
    const description = String(page.seo.description || "");
    const body = (page.blocks || []).map(blockText).join(" ");
    const titleLower = title.toLowerCase();
    const descLower = description.toLowerCase();
    const bodyLower = body.toLowerCase();
    const haystack = `${titleLower} ${descLower} ${bodyLower}`;
    if (!tokens.every((token) => haystack.includes(token))) continue;
    let score = 0;
    for (const token of tokens) {
      if (titleLower.includes(token)) score += 6;
      if (descLower.includes(token)) score += 3;
      if (bodyLower.includes(token)) score += 1;
      if (route.toLowerCase().includes(token)) score += 2;
    }
    const firstToken = tokens[0];
    const idx = bodyLower.indexOf(firstToken);
    let excerpt = description;
    if (idx >= 0) {
      const start = Math.max(0, idx - 24);
      excerpt = `${start > 0 ? "…" : ""}${body.slice(start, start + 96).trim()}${start + 96 < body.length ? "…" : ""}`;
    }
    results.push({
      route,
      title: title || route,
      description,
      excerpt: excerpt || description,
      section: sectionFor(route),
      score,
    });
  }
  return results.sort((a, b) => b.score - a.score || a.route.localeCompare(b.route)).slice(0, 30);
}

export default async function SearchPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string; locale?: string }>;
}) {
  const params = await searchParams;
  const query = String(params.q || "").trim().slice(0, 80);
  const locale = params.locale === "en-US" ? "en-US" : "zh-CN";
  const site = await fetchPublicSite(locale === "zh-CN" ? undefined : locale);
  if (!site) notFound();
  const results = query ? searchPages(site.pages || {}, query) : [];
  const chromeSite = {
    brand: site.brand,
    theme: site.theme,
    locale: site.locale,
    navigation: site.navigation,
    icp: site.icp,
    copyright: site.copyright,
    workspaceUrl: site.workspaceUrl,
  };
  return (
    <SiteChrome site={chromeSite} currentPath="/search">
      <section className="site-section site-search-page">
        <div className="site-wrap">
          <p className="typed-kicker">站内搜索</p>
          <h1>搜索官网内容</h1>
          <form className="site-search-form" role="search" method="get" action="/search">
            {locale !== "zh-CN" ? <input type="hidden" name="locale" value={locale} /> : null}
            <label htmlFor="site-search-input">搜索产品、解决方案、新闻洞察或页面内容</label>
            <div className="site-search-row">
              <input
                id="site-search-input"
                name="q"
                type="search"
                defaultValue={query}
                maxLength={80}
                placeholder="例如：MindOS、教育机构、知识资产"
              />
              <button className="site-btn" type="submit">搜索</button>
            </div>
          </form>
          {query ? (
            <>
              <p className="site-search-summary" role="status" aria-live="polite">
                找到 {results.length} 条与「{query}」相关的内容
              </p>
              {results.length ? (
                <ul className="site-search-results">
                  {results.map((item) => (
                    <li key={item.route}>
                      <a href={localeHref(item.route, locale)}>
                        <span className="site-search-section">{item.section}</span>
                        <strong>{item.title}</strong>
                        <p>{item.excerpt}</p>
                      </a>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="site-search-empty">
                  <p>未找到相关内容。可以尝试更简短的关键词，或直接联系我们获取帮助。</p>
                  <a className="site-btn site-btn-secondary" href={localeHref("/contact", locale)}>联系我们</a>
                </div>
              )}
            </>
          ) : (
            <div className="site-search-suggest">
              <p>输入关键词搜索官网已发布的产品、解决方案、行业应用、洞察与页面内容。</p>
              <div>
                <a href={localeHref("/products", locale)}>浏览产品</a>
                <a href={localeHref("/solutions", locale)}>解决方案</a>
                <a href={localeHref("/insights", locale)}>新闻洞察</a>
                <a href={localeHref("/downloads", locale)}>资料下载</a>
                <a href={localeHref("/contact", locale)}>联系我们</a>
              </div>
            </div>
          )}
        </div>
      </section>
    </SiteChrome>
  );
}
