import type { Block, MediaAsset } from "@/lib/api";
import { ContentCards } from "./ContentCards";

export function ProductGrid({ block, media }: { block: Block; media?: Record<string, MediaAsset> }) {
  return <ContentCards block={block} media={media} />;
}
