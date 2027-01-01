import Link from "next/link";

export default function NotFound() {
  return (
    <div className="site-shell theme-mizhike-blue layout-institutional not-found-shell" lang="zh-CN">
      <header className="site-header">
        <div className="site-header-inner">
          <Link className="site-brand" href="/" aria-label="知习行 首页">
            <img
              className="site-brand-logo"
              src="/assets/brand/zhixixing-logo-compact.svg"
              alt="知习行｜广州市知习行信息科技有限公司"
              width={190}
              height={44}
            />
          </Link>
        </div>
      </header>
      <main id="content" className="not-found-main">
        <div>
          <p className="not-found-code">404 · PAGE NOT FOUND</p>
          <h1>页面未找到</h1>
          <p>您访问的页面可能已移动、更名或暂时不可用。您可以返回首页，或浏览产品与解决方案。</p>
          <div className="not-found-actions">
            <Link className="site-btn" href="/">返回首页</Link>
            <Link className="site-btn site-btn-secondary" href="/products">浏览产品</Link>
            <Link className="site-btn site-btn-secondary" href="/contact">联系我们</Link>
          </div>
        </div>
      </main>
    </div>
  );
}
