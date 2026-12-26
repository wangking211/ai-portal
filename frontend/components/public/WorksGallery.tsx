import { localeHref } from "@/lib/localeHref";
import type { ShowcasePublic } from "@/lib/api";

const CATEGORIES = [
  { id: "", label: "全部" },
  { id: "software", label: "软件" },
  { id: "hardware", label: "硬件" },
  { id: "design", label: "设计" },
  { id: "research", label: "研究" },
  { id: "content", label: "内容" },
];

export function WorksGallery({
  locale,
  items,
  category,
  query,
  emptyLabel,
}: {
  locale: string;
  items: ShowcasePublic[];
  category: string;
  query: string;
  emptyLabel: string;
}) {
  return (
    <section className="site-section">
      <div className="site-wrap">
        <details className="works-filter-drawer">
          <summary>筛选作品</summary>
          <form className="works-filters" method="get" action={localeHref("/works", locale)}>
            <label>
              关键词
              <input name="q" defaultValue={query} maxLength={80} />
            </label>
            <label>
              分类
              <select name="category" defaultValue={category}>
                {CATEGORIES.map((item) => (
                  <option key={item.id || "all"} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <button className="site-btn" type="submit">
              筛选
            </button>
            <a className="site-utility" href={localeHref("/works", locale)}>
              清空
            </a>
          </form>
        </details>
        {items.length === 0 ? (
          <p className="works-empty" role="status">
            {emptyLabel}
          </p>
        ) : (
          <ul className="works-grid">
            {items.map((item) => (
              <li key={item.slug}>
                <a className="works-card" href={localeHref(`/works/${item.slug}`, locale)}>
                  <div className="works-cover" aria-hidden={item.preview ? undefined : true}>
                    {item.preview ? <span>{item.preview.alt}</span> : <span>暂无安全预览</span>}
                  </div>
                  <h2>{item.title}</h2>
                  <p>{item.summary}</p>
                  <p className="works-meta">
                    {(item.creators[0] && item.creators[0].display_name) || "公开作者"} · {item.category}
                  </p>
                </a>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
