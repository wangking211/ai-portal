import type { Block, MediaAsset } from "@/lib/api";

export function FeatureSplit({ block, media }: { block: Block; media?: Record<string, MediaAsset> }) {
  const image = block.assetId ? media?.[block.assetId] : undefined;
  return (
    <section className="site-section">
      <div className="site-wrap">
        <div className={`site-split${image ? "" : " no-image"}`}>
          <div>
            <h2>{block.title}</h2>
            {block.body ? <p>{block.body}</p> : null}
          </div>
          {image ? (
            <img src={image.url} srcSet={image.srcSet} sizes="(max-width: 900px) 100vw, 50vw" alt={image.alt} width={image.width} height={image.height} loading="lazy" decoding="async" />
          ) : null}
        </div>
      </div>
    </section>
  );
}
