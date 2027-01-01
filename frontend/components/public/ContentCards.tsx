import type { Block, BlockItem, MediaAsset } from "@/lib/api";
import { CatalogDirectory } from "./CatalogDirectory";
import { ResponsiveMedia } from "./ResponsiveMedia";
import { PublicLink } from "./PublicLink";
import { CategoryGlyph, hasCategoryGlyph } from "./CategoryGlyph";

function initials(title: string): string {
  const text = title.trim();
  if (!text) return "";
  const cjkChars = Array.from(text).filter((char) => /[\u3400-\u9fff]/.test(char));
  if (cjkChars.length >= 2) return cjkChars.slice(0, 2).join("");
  if (cjkChars.length === 1) return cjkChars[0];
  const words = text.split(/\s+/).filter(Boolean);
  if (words.length > 1) return words.map((word) => word[0]).join("").slice(0, 2).toUpperCase();
  return Array.from(text).slice(0, 2).join("").toUpperCase();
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
  locale,
  previewMode,
}: {
  item: BlockItem;
  variant?: string;
  media?: Record<string, MediaAsset>;
  locale: string;
  previewMode: boolean;
}) {
  const title = item.title || item.name || "";
  const body = item.body || item.summary || "";
  const rawImage = item.assetId ? media?.[item.assetId] : undefined;
  const image = rawImage && (!rawImage.approvalState || rawImage.approvalState === "approved") ? rawImage : undefined;
  const className = cardClass(variant, Boolean(image));
  const tag = item.status || item.category || "";
  const content = image ? (
    <>
      <ResponsiveMedia image={image} sizes="(max-width: 767px) 100vw, (max-width: 1200px) 50vw, 600px" />
      <div className="site-photo-text">
        {tag ? <span className="site-tag">{tag}</span> : null}
        <h3>{title}</h3>
        <p>{body}</p>
        {item.href ? <span className="site-more">了解详情 →</span> : null}
      </div>
    </>
  ) : (
    <>
      {hasCategoryGlyph(item.category) ? (
        <span className="site-glyph" aria-hidden="true">
          <CategoryGlyph category={item.category} />
        </span>
      ) : (
        <span className="site-sig" aria-hidden="true">{initials(title)}</span>
      )}
      {tag ? <span className="site-tag">{tag}</span> : null}
      <h3>{title}</h3>
      <p>{body}</p>
      {item.href ? <span className="site-more">了解详情 →</span> : null}
    </>
  );
  if (item.href) {
    return (
      <PublicLink className={className} href={item.href} locale={locale} previewMode={previewMode} dataCategory={item.category || ""}>
        {content}
      </PublicLink>
    );
  }
  return <article className={className} data-category={item.category || ""}>{content}</article>;
}

export function ContentCards({
  block,
  media,
  locale = "zh-CN",
  previewMode = false,
}: {
  block: Block;
  media?: Record<string, MediaAsset>;
  locale?: string;
  previewMode?: boolean;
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
          <CatalogDirectory items={items} media={media || {}} locale={locale} previewMode={previewMode} />
        </div>
      </section>
    );
  }
  return (
    <section className="site-section">
      <div className="site-wrap">
        <div className="site-section-head">
          <h2>{block.title}</h2>
          {block.type === "product_matrix" && variant === "featured" ? (
            <PublicLink className="site-more" href="/products" locale={locale} previewMode={previewMode}>
              全部产品 →
            </PublicLink>
          ) : null}
        </div>
        <div className={`site-cards variant-${variant}`}>
          {items.map((item, index) => (
            <CardItem
              key={`${item.href || item.title || index}-${index}`}
              item={item}
              variant={variant}
              media={media}
              locale={locale}
              previewMode={previewMode}
            />
          ))}
        </div>
      </div>
    </section>
  );
}
