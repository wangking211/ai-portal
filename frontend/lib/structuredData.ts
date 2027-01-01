/**
 * JSON-LD builders for public marketing pages.
 * Organization + WebSite on the home page; BreadcrumbList on inner pages;
 * FAQPage from visible FAQ blocks; Article/Product for detail pages.
 * Pure functions so the contract can be reviewed without a browser.
 */
export type BreadcrumbItem = { name: string; url: string };
export type StructuredFaq = { question: string; answer: string };
export type StructuredArticle = { headline: string; description: string; section?: string };
export type StructuredProduct = { name: string; description: string; category?: string };

type FaqSourceBlock = {
  type?: string;
  title?: string;
  items?: { title?: string; name?: string; body?: string; summary?: string }[];
};

/** Collect visible FAQ entries (feature_list titled 常见问题) from CMS page blocks. */
export function faqsFromBlocks(blocks: FaqSourceBlock[] | undefined): StructuredFaq[] {
  const faqs: StructuredFaq[] = [];
  for (const block of blocks || []) {
    if (block.type !== "feature_list" || !String(block.title || "").includes("常见问题")) continue;
    for (const item of block.items || []) {
      const question = String(item.title || item.name || "").trim();
      const answer = String(item.body || item.summary || "").trim();
      if (question && answer) faqs.push({ question, answer });
    }
  }
  return faqs;
}

export function buildStructuredData(input: {
  brand: string;
  canonical: string;
  rootUrl: string;
  locale: string;
  path: string;
  crumbs: BreadcrumbItem[];
  faqs?: StructuredFaq[];
  article?: StructuredArticle;
  product?: StructuredProduct;
}): Record<string, unknown>[] {
  const { brand, canonical, rootUrl, locale, path, crumbs, faqs = [], article, product } = input;
  const orgId = `${rootUrl}#organization`;
  const root = rootUrl.replace(/\/$/, "");
  const organization = {
    "@context": "https://schema.org",
    "@type": "Organization",
    "@id": orgId,
    name: brand,
    url: rootUrl,
    logo: `${root}/assets/brand/zhixixing-app-icon-512.png`,
  };
  const graph: Record<string, unknown>[] = [organization];
  if (path === "/") {
    graph.push({
      "@context": "https://schema.org",
      "@type": "WebSite",
      name: brand,
      url: rootUrl,
      inLanguage: locale,
      publisher: { "@id": orgId },
    });
  }
  if (path !== "/" && crumbs.length >= 2) {
    graph.push({
      "@context": "https://schema.org",
      "@type": "BreadcrumbList",
      itemListElement: crumbs.map((crumb, index) => ({
        "@type": "ListItem",
        position: index + 1,
        name: crumb.name,
        item: index === crumbs.length - 1 ? canonical : crumb.url,
      })),
    });
  }
  if (faqs.length) {
    graph.push({
      "@context": "https://schema.org",
      "@type": "FAQPage",
      mainEntity: faqs.map((faq) => ({
        "@type": "Question",
        name: faq.question,
        acceptedAnswer: { "@type": "Answer", text: faq.answer },
      })),
    });
  }
  if (article && /^\/insights\/[^/]+$/.test(path)) {
    graph.push({
      "@context": "https://schema.org",
      "@type": "Article",
      headline: article.headline,
      description: article.description,
      articleSection: article.section,
      inLanguage: locale,
      mainEntityOfPage: canonical,
      author: { "@type": "Organization", name: brand, url: rootUrl },
      publisher: { "@id": orgId },
    });
  }
  if (product && /^\/products\/[^/]+$/.test(path)) {
    graph.push({
      "@context": "https://schema.org",
      "@type": "Product",
      name: product.name,
      description: product.description,
      category: product.category,
      brand: { "@type": "Brand", name: brand },
      url: canonical,
    });
  }
  return graph;
}

/** Per-page OG image path (home uses the default PNG; other CMS routes use generated JPEGs). */
export function ogImagePath(path: string): string {
  if (!path || path === "/") return "/assets/brand/og-default.png";
  const slug = path.replace(/^\/+|\/+$/g, "").replaceAll("/", "-");
  if (!/^[a-z0-9-]+$/.test(slug)) return "/assets/brand/og-default.png";
  return `/assets/brand/og/${slug}.jpg`;
}

/** Open Graph expects language_TERRITORY (e.g. zh_CN), not BCP 47 (zh-CN). */
export function ogLocale(locale: string): string {
  return locale === "en-US" ? "en_US" : "zh_CN";
}

/** Serialize JSON-LD safely for inline <script> injection. */
export function serializeJsonLd(value: unknown): string {
  return JSON.stringify(value)
    .replace(/</g, "\\u003c")
    .replace(/>/g, "\\u003e")
    .replace(/&/g, "\\u0026")
    .replace(/\u2028/g, "\\u2028")
    .replace(/\u2029/g, "\\u2029");
}
