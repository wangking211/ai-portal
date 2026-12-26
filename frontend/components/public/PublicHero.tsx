import type { Block, MediaAsset } from "@/lib/api";

export function PublicHero({ block, media }: { block: Block; media?: Record<string, MediaAsset> }) {
  const image = block.assetId ? media?.[block.assetId] : undefined;
  const [primary, secondary] = block.actions || [];
  return (
    <section className={`site-hero${image ? "" : " no-image"}`}>
      <div className="site-hero-text">
        {block.kicker ? <span className="site-eyebrow">{block.kicker}</span> : null}
        <h1>{block.title}</h1>
        {block.body ? <p>{block.body}</p> : null}
        {primary || secondary ? (
          <div className="site-actions-row">
            {primary ? <a className="site-btn" href={primary.href}>{primary.label} <span aria-hidden="true">→</span></a> : null}
            {secondary ? <a className="site-btn site-btn-secondary" href={secondary.href}>{secondary.label} <span aria-hidden="true">→</span></a> : null}
          </div>
        ) : null}
      </div>
      {image ? (
        <div className="site-hero-image">
          <img
            src={image.url}
            srcSet={image.srcSet}
            sizes="(max-width: 900px) 100vw, 50vw"
            alt={image.alt}
            width={image.width}
            height={image.height}
            loading="eager"
            fetchPriority="high"
            decoding="async"
          />
        </div>
      ) : null}
    </section>
  );
}
