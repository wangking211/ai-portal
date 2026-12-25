import type { SitePayload } from "@/lib/api";

export function SiteChrome({
  site,
  children,
}: {
  site: SitePayload;
  children: React.ReactNode;
}) {
  return (
    <div className={`shell theme-${site.theme}`} lang={site.locale}>
      <a className="skip" href="#content">跳到内容</a>
      <header className="top">
        <a className="brand" href="/">{site.brand}</a>
        <nav className="nav" aria-label="站点导航">
          {site.navigation.map((item) => (
            <a key={item.path} href={item.path}>{item.label}</a>
          ))}
          <a href="/workspace">工作台</a>
          <a className="btn" href="/contact">咨询</a>
        </nav>
      </header>
      <main id="content">{children}</main>
      <footer className="footer">{site.brand} · {site.icp || "备案信息待配置"} · 发布版本 {site.revision}</footer>
    </div>
  );
}
