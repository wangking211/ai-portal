import type { Block, BlockItem, MediaAsset } from "@/lib/api";
import { CatalogDirectory } from "./CatalogDirectory";

function initials(title: string): string {
  const words = title.trim().split(/\s+/).filter(Boolean);
  if (words.length > 1) return words.map((word) => word[0]).join("").slice(0, 2).toUpperCase();
  return Array.from(title.trim()).slice(0, 2).join("").toUpperCase();
}

function cardClass(variant: string | undefined, hasImage: boolean): string {
  const parts = ["site-card"];
  if (hasImage) parts.push("site-photo-card");
  else parts.push("site-product-card");
  if (variant === "editorial") parts.push("is-editorial");
  if (variant === "compact") parts.push("is-compact");
  if (variant === "featured") parts.push("is-featured");
  return parts.join(" ");
}

function CardItem({
  item,
  variant,
  media,
}: {
  item: BlockItem;
  variant?: string;
  media?: Record<string, MediaAsset>;
}) {
  const title = item.title || item.name || "";
  const body = item.body || item.summary || "";
  const image = item.assetId ? media?.[item.assetId] : undefined;
  const className = cardClass(variant, Boolean(image));
  const tag = item.category || item.status || "";
  const content = image ? (
    <>
      <img src={image.url} srcSet={image.srcSet} sizes="(max-width: 900px) 100vw, 50vw" alt={image.alt} width={image.width} height={image.height} loading="lazy" decoding="async" />
      <div className="site-photo-text">
        {tag ? <span className="site-tag">{tag}</span> : null}
        <h3>{title}</h3>
        <p>{body}</p>
        {item.href ? <span className="site-more">了解详情 →</span> : null}
      </div>
    </>
  ) : (
    <>
      <span className="site-sig" aria-hidden="true">{initials(title)}</span>
      {tag ? <span className="site-tag">{tag}</span> : null}
      <h3>{title}</h3>
      <p>{body}</p>
      {item.href ? <span className="site-more">了解详情 →</span> : null}
    </>
  );
  if (item.href) {
    return (
      <a className={className} href={item.href} data-category={item.category || ""}>
        {content}
      </a>
    );
  }
  return <article className={className} data-category={item.category || ""}>{content}</article>;
}

export function ContentCards({
  block,
  media,
}: {
  block: Block;
  media?: Record<string, MediaAsset>;
}) {
  const items = block.items || [];
  const variant = block.variant || "grid";
  if (variant === "directory") {
    return (
      <section className="site-section">
        <div className="site-wrap">
          <div className="site-section-head">
            <h2>{block.title}</h2>
          </div>
          <CatalogDirectory items={items} media={media || {}} />
        </div>
      </section>
    );
  }
  return (
    <section className="site-section">
      <div className="site-wrap">
        <div className="site-section-head">
          <h2>{block.title}</h2>
          {block.type === "product_matrix" && variant === "featured" ? <a className="site-more" href="/products">全部产品 →</a> : null}
        </div>
        <div className={`site-cards variant-${variant}`}>
          {items.map((item, index) => (
            <CardItem key={`${item.href || item.title || index}-${index}`} item={item} variant={variant} media={media} />
          ))}
        </div>
      </div>
    </section>
  );
}
