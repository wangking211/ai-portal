import type { Block, MediaAsset } from "@/lib/api";
import { ResponsiveMedia } from "./ResponsiveMedia";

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
            <ResponsiveMedia image={image} sizes="(max-width: 767px) 100vw, (max-width: 1200px) 50vw, 600px" />
          ) : null}
        </div>
      </div>
    </section>
  );
}
