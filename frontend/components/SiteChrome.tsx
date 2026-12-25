type ChromeSite = {
  brand: string;
  theme: string;
  locale?: string;
  navigation: { label: string; path: string }[];
  icp?: string;
  copyright?: string;
  workspaceUrl?: string | null;
};

export function SiteChrome({
  site,
  currentPath = "/",
  children,
}: {
  site: ChromeSite;
  currentPath?: string;
  children: React.ReactNode;
}) {
  const locale = site.locale || "zh-CN";
  return (
    <div className={`site-shell theme-${site.theme}`} lang={locale}>
      <a className="skip-link" href="#content">跳到内容</a>
      <header className="site-header">
        <div className="site-header-inner">
          <a className="site-brand" href="/" aria-label={`${site.brand} 首页`}>
            <span className="site-logo" aria-hidden="true">知</span>
            <span>{site.brand}</span>
          </a>
          <nav className="site-nav" aria-label="站点导航">
            {site.navigation.map((item) => (
              <a
                key={item.path}
                href={item.path}
                className={item.path === currentPath ? "active" : undefined}
                aria-current={item.path === currentPath ? "page" : undefined}
              >
                {item.label}
              </a>
            ))}
          </nav>
          <div className="site-header-actions">
            {site.workspaceUrl ? <a className="site-utility" href={site.workspaceUrl}>工作台</a> : null}
            <a className="site-btn site-btn-small" href="/contact">咨询</a>
          </div>
        </div>
      </header>
      <main id="content" className="site-main">{children}</main>
      <footer className="site-footer">
        <div className="site-wrap site-footer-grid">
          <div>
            <strong>{site.brand}</strong>
            <p>AI · 学习 · 人才</p>
          </div>
          <div className="site-footer-links">
            {site.navigation.map((item) => (
              <a key={item.path} href={item.path}>{item.label}</a>
            ))}
            <p>{site.icp || "备案信息待配置"} · {site.copyright || `© ${new Date().getFullYear()} ${site.brand}`}</p>
          </div>
        </div>
      </footer>
    </div>
  );
}
