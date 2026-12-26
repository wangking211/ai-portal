import type { Block, MediaAsset } from "@/lib/api";
import { ResponsiveMedia } from "./ResponsiveMedia";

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
          <ResponsiveMedia image={image} sizes="(max-width: 767px) 100vw, (max-width: 1200px) 50vw, 600px" priority />
        </div>
      ) : null}
    </section>
  );
}
