type TalentItem = { siteId: string; brand: string; href: string; phase?: string };

export function TalentDirectory({ items }: { items: TalentItem[] }) {
  return (
    <section className="site-section" aria-labelledby="talent-directory-title">
      <div className="site-wrap">
        <div className="site-section-head">
          <h2 id="talent-directory-title">专业人才学院</h2>
        </div>
        {items.length ? (
          <div className="site-cards">
            {items.map((item) => (
              <a key={item.siteId} className="site-card site-product-card" href={item.href}>
                <h3>{item.brand}</h3>
                <p>{item.phase === "pilot" ? "试点学院" : "培养方向"}</p>
                <span className="site-more">进入学院 →</span>
              </a>
            ))}
          </div>
        ) : (
          <p className="muted">已启用的培养门户会在域名验证、证书就绪并发布后出现在这里。</p>
        )}
      </div>
    </section>
  );
}
