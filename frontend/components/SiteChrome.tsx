import { localeHref } from "@/lib/localeHref";
import { PublicLink } from "./public/PublicLink";
import { SiteMobileNav } from "./SiteMobileNav";

type ChromeSite = {
  brand: string;
  theme: string;
  locale?: string;
  navigation: { label: string; path: string }[];
  icp?: string;
  copyright?: string;
  workspaceUrl?: string | null;
  mobileNav?: { label: string; path: string }[];
  layout?: string;
  youthGate?: boolean;
};

function isActive(path: string, currentPath: string): boolean {
  if (path === "/") return currentPath === "/";
  return currentPath === path || currentPath.startsWith(`${path.replace(/\/$/, "")}/`);
}

const OFFICIAL_FOOTER_PRODUCTS = [
  { label: "MindOS", path: "/products/mindos" },
  { label: "Reading Intelligence", path: "/products/reading-intelligence" },
  { label: "DeepTutor", path: "/products/deeptutor" },
  { label: "AICourse", path: "/products/aicourse" },
  { label: "Assessment", path: "/products/assessment" },
  { label: "AITalent", path: "/products/aitalent" },
  { label: "Career Platform", path: "/products/career-platform" },
  { label: "Content Intelligence", path: "/products/content-intelligence" },
  { label: "Device Control", path: "/products/device-control" },
  { label: "ROBOT", path: "/products/robot" },
];

export function SiteChrome({
  site,
  currentPath = "/",
  children,
  previewMode = false,
  footerLinks = [],
}: {
  site: ChromeSite;
  currentPath?: string;
  children: React.ReactNode;
  previewMode?: boolean;
  footerLinks?: { label: string; path: string }[];
}) {
  const locale = site.locale || "zh-CN";
  // 知习行官网 V1.0 主题使用已确认的 SVG 资产包（public/assets/brand）；其他站点保留文本占位品牌。
  const officialBrand = site.theme === "mizhike-blue";
  // 指向 /contact 的导航项作为主 CTA（例如官网 V1.0 的“预约演示”），未配置时保留默认“咨询”入口。
  const primaryNav = site.navigation.find((item) => item.path === "/contact");
  const menuNav = site.navigation.filter((item) => item.path !== "/contact");
  const primaryCta = primaryNav || { label: "咨询", path: "/contact" };
  // 官网主题的移动端快捷入口必须来自已发布的官网导航，避免沿用教育站的 /programs、/courses。
  const officialMobileNav = [
    { label: "首页", path: "/" },
    { label: "产品", path: "/products" },
    { label: "解决方案", path: "/solutions" },
    { label: "预约演示", path: "/contact" },
  ].filter((item) => site.navigation.some((navItem) => navItem.path === item.path));
  const mobileNav = officialBrand
    ? officialMobileNav
    : site.mobileNav && site.mobileNav.length
      ? site.mobileNav
      : [
          { label: "首页", path: "/" },
          { label: "培养", path: "/programs" },
          { label: "课程", path: "/courses" },
          { label: "咨询", path: "/contact" },
        ];
  return (
    <div
      className={`site-shell theme-${site.theme} layout-${site.layout || "institutional"}`}
      lang={locale}
      data-preview-mode={previewMode ? "true" : undefined}
    >
      {previewMode ? null : <a className="skip-link" href="#content">跳到内容</a>}
      <header className="site-header">
        <div className="site-header-inner">
          <PublicLink
            className="site-brand"
            href="/"
            locale={locale}
            previewMode={previewMode}
            ariaLabel={`${site.brand} 首页`}
          >
            {officialBrand ? (
              <>
                <img
                  className="site-brand-logo site-brand-logo-wide"
                  src="/assets/brand/zhixixing-logo-compact.svg"
                  alt="知习行｜广州市知习行信息科技有限公司"
                  width={190}
                  height={44}
                />
                <img
                  className="site-brand-logo site-brand-logo-mark"
                  src="/assets/brand/zhixixing-symbol.svg"
                  alt=""
                  aria-hidden="true"
                  width={42}
                  height={36}
                />
                <span className="site-brand-mobile-name" aria-hidden="true">{site.brand}</span>
              </>
            ) : (
              <>
                <span className="site-logo" aria-hidden="true">知</span>
                <span>{site.brand}</span>
              </>
            )}
          </PublicLink>
          <nav className="site-nav" aria-label="站点导航">
            {menuNav.map((item) => (
              <PublicLink
                key={item.path}
                href={item.path}
                locale={locale}
                previewMode={previewMode}
                className={isActive(item.path, currentPath) ? "active" : undefined}
                ariaCurrent={isActive(item.path, currentPath) ? "page" : undefined}
              >
                {item.label}
              </PublicLink>
            ))}
          </nav>
          <div className="site-header-actions">
            {site.workspaceUrl ? (
              <PublicLink className="site-utility" href={site.workspaceUrl} locale={locale} previewMode={previewMode}>
                工作台
              </PublicLink>
            ) : null}
            {officialBrand ? (
              <PublicLink className="site-search-link" href="/search" locale={locale} previewMode={previewMode} ariaLabel="站内搜索">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
                  <circle cx="11" cy="11" r="6.5" />
                  <path d="M16 16l4.5 4.5" />
                </svg>
                <span>搜索</span>
              </PublicLink>
            ) : null}
            <PublicLink className="site-btn site-btn-small" href={primaryCta.path} locale={locale} previewMode={previewMode}>
              {primaryCta.label}
            </PublicLink>
            {previewMode ? null : (
              <SiteMobileNav
                brand={site.brand}
                locale={locale}
                navigation={site.navigation}
                mobileNav={mobileNav}
                currentPath={currentPath}
              />
            )}
          </div>
        </div>
      </header>
      <main id="content" className="site-main" tabIndex={-1}>{children}</main>
      <footer className="site-footer">
        <div className="site-wrap site-footer-grid">
          <div>
            {officialBrand ? (
              <img
                className="site-footer-logo"
                src="/assets/brand/zhixixing-logo-reversed.svg"
                alt="知习行｜广州市知习行信息科技有限公司"
                width={215}
                height={48}
              />
            ) : (
              <strong>{site.brand}</strong>
            )}
            <p>AI · 学习 · 人才</p>
            {site.youthGate ? <p>未成年人相关咨询请由家长或学校联系人提交，公开表单不收集学生敏感信息。</p> : null}
          </div>
          <div className="site-footer-links">
            {site.navigation.map((item) => (
              <PublicLink key={item.path} href={item.path} locale={locale} previewMode={previewMode}>
                {item.label}
              </PublicLink>
            ))}
            {footerLinks.map((item) => (
              <PublicLink key={item.path} href={item.path} locale={locale} previewMode={previewMode}>
                {item.label}
              </PublicLink>
            ))}
            <p>{site.icp || "备案信息待配置"} · {site.copyright || `© ${new Date().getFullYear()} ${site.brand}`}</p>
          </div>
        </div>
        {officialBrand ? (
          <div className="site-wrap site-footer-products" aria-label="产品入口">
            <span className="site-footer-products-title">产品</span>
            <nav className="site-footer-product-links" aria-label="产品入口链接">
              {OFFICIAL_FOOTER_PRODUCTS.map((item) => (
                <PublicLink key={item.path} href={item.path} locale={locale} previewMode={previewMode}>
                  {item.label}
                </PublicLink>
              ))}
            </nav>
          </div>
        ) : null}
      </footer>
    </div>
  );
}
