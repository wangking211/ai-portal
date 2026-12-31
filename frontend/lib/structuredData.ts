/**
 * JSON-LD builders for public marketing pages.
 * Organization + WebSite on the home page; BreadcrumbList on inner pages.
 * Pure functions so the contract can be reviewed without a browser.
 */
export type BreadcrumbItem = { name: string; url: string };

export function buildStructuredData(input: {
  brand: string;
  canonical: string;
  rootUrl: string;
  locale: string;
  path: string;
  crumbs: BreadcrumbItem[];
}): Record<string, unknown>[] {
  const { brand, canonical, rootUrl, locale, path, crumbs } = input;
  const orgId = `${rootUrl}#organization`;
  const organization = {
    "@context": "https://schema.org",
    "@type": "Organization",
    "@id": orgId,
    name: brand,
    url: rootUrl,
    logo: `${rootUrl.replace(/\/$/, "")}/assets/brand/zhixixing-app-icon.svg`,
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
  return graph;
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
