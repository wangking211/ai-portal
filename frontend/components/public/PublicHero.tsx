import type { Block, MediaAsset } from "@/lib/api";
import { ResponsiveMedia } from "./ResponsiveMedia";
import { PublicLink } from "./PublicLink";

function approvedImage(image: MediaAsset | undefined): MediaAsset | undefined {
  if (!image) return undefined;
  if (image.approvalState && image.approvalState !== "approved") return undefined;
  return image;
}

export function PublicHero({
  block,
  media,
  locale = "zh-CN",
  previewMode = false,
  theme = "",
}: {
  block: Block;
  media?: Record<string, MediaAsset>;
  locale?: string;
  previewMode?: boolean;
  theme?: string;
}) {
  const image = approvedImage(block.assetId ? media?.[block.assetId] : undefined);
  const [primary, secondary] = block.actions || [];
  const officialMotif = !image && theme === "mizhike-blue";
  return (
    <section className={`site-hero${image ? "" : " no-image"}`} data-preview-inert={previewMode ? "true" : undefined}>
      {officialMotif ? (
        <img
          className="site-hero-motif"
          src="/assets/brand/zhixixing-symbol.svg"
          alt=""
          aria-hidden="true"
          width={420}
          height={356}
        />
      ) : null}
      <div className="site-hero-text">
        {block.kicker ? <span className="site-eyebrow">{block.kicker}</span> : null}
        <h1>{block.title}</h1>
        {block.body ? <p>{block.body}</p> : null}
        {primary || secondary ? (
          <div className="site-actions-row">
            {primary ? (
              <PublicLink className="site-btn" href={primary.href} locale={locale} previewMode={previewMode}>
                {primary.label} <span aria-hidden="true">→</span>
              </PublicLink>
            ) : null}
            {secondary ? (
              <PublicLink className="site-btn site-btn-secondary" href={secondary.href} locale={locale} previewMode={previewMode}>
                {secondary.label} <span aria-hidden="true">→</span>
              </PublicLink>
            ) : null}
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
